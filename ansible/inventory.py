import os
from shlex import quote

from paramiko import ProxyCommand
from provision.fleet import build_fleet, read_inventory

inv = read_inventory()
fleet = build_fleet(inv)


def to_pyinfra_host(name):
    address = fleet["addresses"][name]
    services = {
        key: service
        for key, service in inv["services"].items()
        if name in service["nodes"]
    }
    data = {
        **fleet,
        "fleet": fleet,
        "source_inventory": inv,
        "name": name,
        "role": inv["nodes"][name]["role"],
        "private_ipv4": inv["nodes"][name]["private_ipv4"],
        "services": services,
        "all_services": inv["services"],
        "projects": [p for p in fleet["projects"] if p["project_name"] in services],
        "ssh_user": "ansible",
        "initial_user": "root",
        "ssh_strict_host_key_checking": "yes",
    }
    key = os.getenv("NACHO_SSH_KEY")
    if key:
        data["ssh_key"] = key
    if name != fleet["vpn_name"] and os.getenv("NACHO_DIRECT") != "1":
        identity = f"-i {quote(key)} " if key else ""
        cmd = (
            f"ssh -o BatchMode=yes -o StrictHostKeyChecking=yes {identity}"
            f"-W {address}:22 ansible@{fleet['vpn']}"
        )
        data["ssh_paramiko_connect_kwargs"] = {"sock": ProxyCommand(cmd)}
    return address, data


_hosts = {name: to_pyinfra_host(name) for name in fleet["addresses"]}
vpn = [_hosts[fleet["vpn_name"]]]
swarm_managers = [_hosts[name] for name in fleet["managers"]]
swarm_workers = [_hosts[name] for name in fleet["workers"]]
swarm = swarm_managers + swarm_workers
odoo = [worker for worker in swarm_workers if worker[1]["projects"]]
