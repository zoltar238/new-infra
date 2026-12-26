import json
import os
from io import StringIO
from pathlib import Path

from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd

from pyinfra import host, state

ROLE = Path(__file__).resolve().parent / "roles/traefik"
ROOT = "/etc/traefik-swarm"
CREDENTIALS = f"{ROOT}/cloudflare.ini"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def acme_email():
    email = os.getenv("TRAEFIK_ACME_EMAIL", "").strip()
    if email:
        return email
    saved = host.get_fact(FileContents, path=f"{ROOT}/acme.json", _sudo=True)
    if saved:
        email = json.loads("\n".join(saved)).get("email", "").strip()
    if not email:
        raise ValueError(
            "No ACME email saved on the manager. Export TRAEFIK_ACME_EMAIL "
            "with the certificate contact address before running pyinfra."
        )
    return email


def deploy():
    token = os.getenv("TRAEFIK_CLOUDFLARE_API_TOKEN", "")
    if token and state.config.DIFF:
        raise ValueError("Disable --diff to avoid logging Cloudflare credentials")

    # Base domain for wildcard certificate
    base = host.data.odoo_base_domain
    email = acme_email()
    service = host.data.traefik
    replicas = service["replicas"]
    network = service["network"]

    nodes = host.get_fact(
        Command,
        command="docker node ls --filter role=manager --format '{{.Hostname}} {{.Status}} {{.Availability}}'",
        _sudo=True,
    )
    ready = {
        row.split()[0]
        for row in (nodes or "").splitlines()
        if row.lower().split()[1:] == ["ready", "active"]
    }
    available = ready.intersection(service["nodes"])
    if len(available) < replicas:
        raise ValueError(
            f"Traefik requires {replicas} managers, only {len(available)} assigned managers are ready and active"
        )
    if not token and not host.get_fact(File, path=CREDENTIALS, _sudo=True):
        raise ValueError(
            "Set TRAEFIK_CLOUDFLARE_API_TOKEN on the first wildcard deployment"
        )

    networks = host.get_fact(
        Command,
        command="docker network ls --format '{{.Name}} {{.Driver}} {{.Scope}}'",
        _sudo=True,
    )
    matches = [
        line for line in (networks or "").splitlines() if line.startswith(network + " ")
    ]
    if matches and matches != [f"{network} overlay swarm"]:
        raise ValueError(f"Expected a single Swarm overlay network named {network}")

    apt.packages(
        name="Install Certbot and Cloudflare DNS plugin",
        packages=["certbot", "python3-certbot-dns-cloudflare"],
        update=True,
        cache_time=3600,
        _sudo=True,
    )
    if token:
        files.put(
            name=f"Install {CREDENTIALS}",
            src=StringIO(f"dns_cloudflare_api_token = {token}\n"),
            dest=CREDENTIALS,
            mode="600",
            user="root",
            group="root",
            _sudo=True,
            add_deploy_dir=False,
        )
    if not matches:
        server.shell(
            name="Create proxy overlay network",
            commands=f"docker network create --driver overlay --scope swarm {network}",
            _sudo=True,
        )

    # Generate compose.yaml
    files.template(
        name="Install Traefik Compose file",
        src="templates/traefik-compose.yaml.j2",
        dest=f"{ROOT}/compose.yaml",
        traefik_image="traefik:v" + service["version"].removeprefix("v"),
        excluded_managers=sorted(host.data.managers.keys() - set(service["nodes"])),
        traefik_swarm_network=network,
        traefik_replicas=replicas,
        user="root",
        group="root",
        mode="600",
        _sudo=True,
    )
    acme = json.dumps({"email": email, "base_domain": base}, indent=4, sort_keys=True)
    files.put(
        name=f"Install {ROOT}/acme.json",
        src=StringIO(acme),
        dest=f"{ROOT}/acme.json",
        mode="600",
        user="root",
        group="root",
        _sudo=True,
        add_deploy_dir=False,
    )
    files.put(
        name=f"Install {ROOT}/apply.py",
        src=str(ROLE / "files/apply.py"),
        dest=f"{ROOT}/apply.py",
        mode="700",
        user="root",
        group="root",
        _sudo=True,
        add_deploy_dir=False,
    )
    for unit in ("traefik-swarm.service", "traefik-swarm.timer"):
        files.put(
            name=f"Install /etc/systemd/system/{unit}",
            src=str(ROLE / "files" / unit),
            dest=f"/etc/systemd/system/{unit}",
            mode="644",
            user="root",
            group="root",
            _sudo=True,
            add_deploy_dir=False,
        )

    server.shell(
        name="Deploy Traefik and synchronize certificates",
        commands=f"/usr/bin/python3 {ROOT}/apply.py",
        _sudo=True,
    )
    systemd.service(
        name="Enable daily certificate renewal checks",
        service="traefik-swarm.timer",
        daemon_reload=True,
        enabled=True,
        running=True,
        _sudo=True,
    )


fleet = host.data.get("fleet")
if not fleet or host.name == fleet["managers"][fleet["leader"]]:
    deploy()
