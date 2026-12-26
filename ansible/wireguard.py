"""Configure WireGuard and Bitwarden client profiles on the VPN gateway."""

import ipaddress
import json
import subprocess
from uuid import uuid4

from pyinfra import host, state
from pyinfra.operations import apt, files, python, server, systemd

from provision.common import execute, forwarding
from provision.vault import Vault

CONFIG = "/etc/wireguard/wg0.conf"
SERVICE = "wg-quick@wg0"


def wg(action, key=None):
    return subprocess.run(
        ["wg", action], input=key, text=True, capture_output=True, check=True
    ).stdout.strip()


def configs(fleet, vault):
    net = ipaddress.IPv4Network(fleet["wireguard"]["subnet"])
    users = fleet["users"]

    private = vault.get(fleet["wireguard"]["priv_key_secret_id"]).strip()
    peer_keys = json.loads(
        vault.get(fleet["wireguard"].get("peer_keys_secret_id"), default="{}")
    )

    for index, user in enumerate(users, 2):
        peer = peer_keys.setdefault(user["name"], {})

        if not peer.get("priv_key"):
            peer["priv_key"] = wg("genkey")

        peer["pub_key"] = wg("pubkey", peer["priv_key"])

        if not peer.get("psk"):
            peer["psk"] = wg("genpsk")

        if not peer.get("allowed_ips"):
            peer["allowed_ips"] = f"{net[index]}/32"

    variables = {
        "wg_conf_address": f"{net[1]}/{net.prefixlen}",
        "wg_conf_port": fleet["wireguard"]["port"],
        "wg_conf_interface": "wg0",
        "wg_conf_priv_key": private,
        "wg_conf_ipv4_subnet": str(net),
        "wg_conf_peers": peer_keys,
    }
    return variables, peer_keys


def configure():
    # Resolve secrets only when pyinfra executes this callback.
    fleet = host.data.fleet
    vault = Vault(**fleet["bitwarden"])
    variables, peer_keys = configs(fleet, vault)

    def save_peers():
        secret_id = fleet["wireguard"].get("peer_keys_secret_id")
        saved_id = vault.save(secret_id, peer_keys, key="wg_peer_keys")
        if saved_id != secret_id:
            raise RuntimeError(
                f"Created wg_peer_keys. Set wireguard.peer_keys_secret_id to {saved_id} "
                "in OpenTofu and refresh the inventory before deploying WireGuard."
            )

    # Persist generated keys before activating a configuration that uses them.
    python.call(name="Save peer keys to Bitwarden", function=save_peers)

    # Seed the candidate with the live file so template detects actual changes.
    # Keep the connector's unprivileged SFTP upload in a private directory.
    token = uuid4().hex[:12]
    upload = f".pyinfra-wg-{token}"
    candidate = f"/etc/wireguard/wg{token}.conf"
    files.directory(name="Protect WireGuard upload", path=upload, mode="700")
    try:
        server.shell(
            name="Stage current WireGuard peer_keys",
            commands=f"set -eu\nif test -e {CONFIG}; then cp -p {CONFIG} {candidate}; fi",
            _sudo=True,
        )
        config = files.template(
            name="Render WireGuard server configuration",
            src="templates/wg-server.conf.j2",
            dest=candidate,
            user="root",
            group="root",
            mode="600",
            jinja_env_kwargs={"trim_blocks": True},
            _temp_dir=upload,
            _sudo=True,
            **variables,
        )
        if config.did_change():
            execute(
                f"wg-quick strip {candidate} >/dev/null",
                step="Validate WireGuard configuration",
            )
            # Stop with the old PostDown rules before installing new PostUp rules.
            server.shell(
                name="Stop WireGuard before updating wg0.conf",
                commands=f"set -eu\nsystemctl stop {SERVICE}",
                _sudo=True,
            )
            try:
                server.shell(
                    name="Activate wg0.conf",
                    commands=f"set -eu\nmv -fT {candidate} {CONFIG}",
                    _sudo=True,
                )
            except Exception:
                server.shell(
                    name="Restore previous WireGuard service",
                    commands=f"set -eu\nsystemctl start {SERVICE}",
                    _sudo=True,
                )
                raise
        systemd.service(
            name="Enable and start WireGuard",
            service=SERVICE,
            running=True,
            enabled=True,
            _sudo=True,
        )
    finally:
        files.directory(
            name="Remove private upload directory", path=upload, present=False
        )
        files.file(
            name="Remove staged configuration",
            path=candidate,
            present=False,
            _sudo=True,
        )

    server.shell(
        name="Export WireGuard public key",
        commands="set -eu\numask 077; wg show wg0 public-key > /etc/wireguard/publickey",
        _sudo=True,
    )
    server.shell(
        name="Set public key permissions",
        commands="set -eu\nchmod 644 /etc/wireguard/publickey",
        _sudo=True,
    )
    server.shell(
        name="Allow WireGuard UDP traffic if UFW is installed",
        commands=f"set -eu\nif command -v ufw >/dev/null; then ufw allow {fleet['wireguard']['port']}/udp; fi",
        _sudo=True,
    )


if "vpn" in getattr(host, "groups", ()):
    if state.config.DIFF:
        raise ValueError("Disable --diff before configuring WireGuard")
    version = host.data.fleet["wireguard"]["version"]
    tools = f"wireguard-tools={version}" if version else "wireguard-tools"
    apt.packages(
        name="Install WireGuard",
        packages=["wireguard", tools, "iptables", "nftables", "iproute2"],
        update=True,
        cache_time=3600,
        _sudo=True,
    )
    forwarding()

    files.directory(
        name="Secure the WireGuard directory",
        path="/etc/wireguard",
        user="root",
        group="root",
        mode="700",
        _sudo=True,
    )
    python.call(name="Configure WireGuard and save peer keys", function=configure)
