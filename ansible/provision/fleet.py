"""Read and validate the pyinfra_inventory output without requiring ansible-inventory."""

import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path
from shlex import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
JINJA = Environment(
    loader=FileSystemLoader(
        [ROOT / "provision/templates"]
        + [
            ROOT / "roles" / role / "templates"
            for role in (
                "private_network",
                "private_gateway",
                "wg_clients",
                "wg_conf",
                "odoo",
            )
        ]
    ),
    undefined=StrictUndefined,
    keep_trailing_newline=True,
    trim_blocks=True,
)
JINJA.filters.update(to_json=json.dumps, quote=quote)


def render(template, **ctx):
    return (
        JINJA.get_template(template)
        .render(**ctx)
        .replace("# Managed by Ansible", "# Managed by pyinfra")
    )


def read_inventory():
    if os.getenv("NACHO_INVENTORY"):
        inv = json.loads(Path(os.environ["NACHO_INVENTORY"]).read_text())
    else:
        inv = json.loads(
            subprocess.check_output(
                ["tofu", "output", "-json", "pyinfra_inventory"],
                cwd=ROOT.parent / "tofu",
            )
        )
    return inv


def require(pattern, value):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid inventory value: {value!r}")


def build_fleet(inv):
    """Validate the OpenTofu output and derive the data shared by deployment phases."""
    if not {"nodes", "services", "globals"} <= inv.keys():
        raise ValueError(
            "Outdated pyinfra_inventory. Refresh the OpenTofu output or JSON snapshot."
        )
    nodes, services = inv["nodes"], inv["services"]
    f = inv["globals"].copy()
    subnet = ipaddress.IPv4Network(f["subnet"])
    if f["gateway"] != str(subnet[1]):
        raise ValueError("Inconsistent subnet gateway")

    managers, workers = {}, {}
    private_ips = set()
    for name, node in sorted(nodes.items()):
        require(r"[A-Za-z0-9][A-Za-z0-9_-]*", name)
        ip = ipaddress.IPv4Address(node["private_ipv4"])
        if ip not in subnet or ip in private_ips:
            raise ValueError(f"Invalid or duplicate private IP for {name}")
        private_ips.add(ip)
        if node["role"] == "manager":
            managers[name] = str(ip)
        elif node["role"] == "worker":
            workers[name] = str(ip)
        elif node["role"] != "standalone":
            raise ValueError(f"Unknown role for {name}")

    gateways = [name for name, node in nodes.items() if node.get("nat_gateway")]
    if len(gateways) != 1 or not managers:
        raise ValueError("Expected one NAT gateway and at least one manager")
    gateway = gateways[0]
    if nodes[gateway]["role"] != "standalone":
        raise ValueError("The NAT gateway must be standalone")
    vpn = str(ipaddress.IPv4Address(nodes[gateway].get("public_ipv4")))
    if ipaddress.IPv4Address(vpn) in subnet:
        raise ValueError("Expected a public VPN address")

    projects, proxies, vpns = [], [], []
    for name, service in services.items():
        require(r"[a-z0-9][a-z0-9_-]*", name)
        targets = service["nodes"]
        replicas = service.get("replicas", 1)
        if (
            not targets
            or len(set(targets)) != len(targets)
            or not set(targets) <= nodes.keys()
        ):
            raise ValueError(f"Invalid nodes for {name}")
        kinds = [
            key
            for key in ("wireguard", "traefik", "odoo")
            if service.get(key) is not None
        ]
        if len(kinds) != 1:
            raise ValueError(f"Expected one application for {name}")
        kind = kinds[0]
        if kind != "traefik" and (len(targets) != 1 or replicas != 1):
            raise ValueError(f"{name} requires one node and one replica")
        if kind == "wireguard":
            if targets != [gateway]:
                raise ValueError("WireGuard must run on the NAT gateway")
            if service.get("version") is not None:
                require(r"[A-Za-z0-9.+:~-]+", service["version"])
            vpns.append({**service["wireguard"], "version": service.get("version")})
        elif kind == "traefik":
            if (
                not set(targets) <= managers.keys()
                or type(replicas) is not int
                or not 1 <= replicas <= len(targets)
            ):
                raise ValueError("Expected one eligible manager per Traefik replica")
            require(r"[A-Za-z0-9_.-]+", service.get("version"))
            proxies.append(
                {
                    "nodes": targets,
                    "replicas": replicas,
                    "version": service["version"],
                    **service["traefik"],
                }
            )
        else:
            app = service["odoo"]
            projects.append(
                {
                    **service,
                    "project_name": name,
                    "node": targets[0],
                    "domain": service.get("domain") or "",
                    "workers": app.get("workers", 2),
                    "repos": [
                        {"name": repo, "url": url}
                        for repo, url in app.get("repos", {}).items()
                    ],
                }
            )

    if len(proxies) != 1 or len(vpns) != 1:
        raise ValueError("Expected one Traefik and one WireGuard service")
    f.update(
        vpn=vpn,
        vpn_name=gateway,
        managers=managers,
        workers=workers,
        addresses={gateway: vpn, **managers, **workers},
        leader=next(iter(managers)),
        projects=projects,
        wireguard=vpns[0],
        traefik=proxies[0],
    )
    require(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", f["private_interface"])
    require(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", f["traefik"]["network"])
    for u in f["users"]:
        require(r"[a-z_][a-z0-9_-]*", u["name"])
        if u["name"] in ("root", "ansible") or not u["sshKey"].strip():
            raise ValueError("Invalid SSH user")
    port = f["wireguard"]["port"]
    if not f["ansible_key"].strip() or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid SSH key or VPN port")
    domains = set()
    for item in f["projects"]:
        if item["node"] not in f["workers"]:
            raise ValueError("Unknown Odoo worker")
        domain = item.get("domain") or ""
        if domain:
            label, _, suffix = domain.partition(".")
            require(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            if suffix != f["odoo_base_domain"] or domain in domains:
                raise ValueError(f"Duplicate domain or outside wildcard: {domain}")
            domains.add(domain)
        require(r"[A-Za-z0-9_.-]+", item["version"])
        if item.get("max_memory") is not None:
            require(r"[0-9]+[mMgG]", item["max_memory"])
        if (
            not isinstance(item["workers"], int)
            or item["workers"] < 0
            or (
                item.get("max_cpus") is not None
                and (
                    not isinstance(item["max_cpus"], (float, int))
                    or item["max_cpus"] <= 0
                )
            )
        ):
            raise ValueError("Invalid Odoo resource limits")
        for repo in item["repos"]:
            require(r"[A-Za-z0-9][A-Za-z0-9_.-]*", repo["name"])
            require(r"https://github[.]com/[\w.-]+/[\w.-]+", repo["url"])
            if repo["name"] == "config":
                raise ValueError("Reserved repository name")
    return f
