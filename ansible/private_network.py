"""Configure NAT on the gateway and Netplan on the private Ubuntu nodes."""

from shlex import quote

from provision.common import fact, forwarding
from pyinfra.facts.files import File
from pyinfra.operations import apt, files, server, systemd

from pyinfra import host

if "vpn" in host.groups:
    apt.packages(
        name="Install NAT tools",
        packages=["iptables"],
        update=True,
        cache_time=3600,
        _sudo=True,
    )
    forwarding()
    interface = fact("ip -4 route show default | awk 'NR==1 {print $5}'")
    if not interface:
        raise ValueError("No IPv4 gateway interface")

    script = "/usr/local/sbin/private-network-nat"
    nat = {
        "src": "templates/private-network-nat.sh.j2",
        "private_gateway_subnet": quote(host.data.fleet["subnet"]),
        "private_gateway_public_interface": quote(interface),
        "mode": "700",
        "user": "root",
        "group": "root",
        "_sudo": True,
    }
    files.template(name="Stage NAT rules", dest=f"{script}.new", **nat)
    server.shell(
        name="Validate NAT script",
        commands=f"set -eu\nsh -n {script}.new",
        _sudo=True,
    )
    files.template(name="Install NAT rules", dest=script, **nat)
    files.put(
        name="Install NAT service",
        src="templates/private-network-nat.service",
        dest="/etc/systemd/system/private-network-nat.service",
        user="root",
        group="root",
        mode="644",
        _sudo=True,
    )
    systemd.service(
        name="Start NAT at boot",
        service="private-network-nat.service",
        daemon_reload=True,
        enabled=True,
        running=True,
        _sudo=True,
    )
    server.shell(
        name="Reconcile NAT rules",
        commands=f"set -eu\n{script}",
        _sudo=True,
    )

elif "swarm" in host.groups:
    fleet = host.data.fleet
    interface = fleet["private_interface"]
    server.shell(
        name="Require existing Netplan interface",
        commands=f"set -eu\nnetplan get network.ethernets.{interface} | grep -q '[^[:space:]]'",
        _sudo=True,
    )
    path = "/etc/netplan/90-private-network.yaml"
    stage = "/var/lib/nacho/etc_netplan_90-private-network.yaml"
    pending = f"{stage}.pending"
    netplan = {
        "src": "templates/private-network.yaml.j2",
        "private_network_interface": interface,
        "private_network_dns": fleet["dns"],
        "private_network_gateway": fleet["gateway"],
        "user": "root",
        "group": "root",
        "mode": "600",
        "_sudo": True,
    }
    files.directory(path="/var/lib/nacho", mode="700", _sudo=True)
    files.template(name="Stage private network configuration", dest=stage, **netplan)
    server.shell(
        name="Validate Netplan with the existing network configuration",
        commands=f"""set -eu\nroot=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
mkdir -p "$root/etc"
cp -a /etc/netplan "$root/etc/"
install -m600 {stage} "$root{path}"
netplan generate --root-dir "$root" """,
        _sudo=True,
    )
    config = files.template(
        name="Install private network configuration", dest=path, **netplan
    )
    files.file(
        name="Mark Netplan changes pending",
        path=pending,
        _if=config.did_change,
        _sudo=True,
    )
    # Delay the route change so the SSH command can finish first.
    server.shell(
        name="Schedule Netplan apply",
        commands="systemd-run --collect --on-active=2s /usr/sbin/netplan apply",
        _if=lambda: bool(host.get_fact(File, path=pending, _sudo=True)),
        _sudo=True,
    )
    files.file(
        name="Clear Netplan pending marker", path=pending, present=False, _sudo=True
    )
