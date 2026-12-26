"""Plan the plays offline using synthetic Ubuntu facts."""

import os
import runpy
import sys
from unittest.mock import patch

from pyinfra import host
from pyinfra.api.host import Host
from pyinfra.api.inventory import Inventory
from pyinfra.facts.server import Command, Which

from provision.fleet import ROOT, build_fleet, read_inventory

if host.name != "@local" or "--dry" not in sys.argv:
    raise ValueError("This fixture is local only")
os.environ["NACHO_INVENTORY"] = str(ROOT / "tests/inventory.json")
os.environ["TRAEFIK_ACME_EMAIL"] = "test@example.org"
os.environ["TRAEFIK_CLOUDFLARE_API_TOKEN"] = "test"
inv = read_inventory()
fleet = build_fleet(inv)
original = Host.get_fact


def simulate(self, fact, *args, **kwargs):
    if fact.__module__.endswith(".systemd"):
        return {}
    if fact is Which:
        return None if kwargs.get("command") == "docker" else "/usr/bin/tool"
    if fact is Command:
        command = kwargs.get("command", "")
        for match, value in [
            ('echo "$ID"', "ubuntu"),
            ("ip -4 route show default |", "eth0"),
            ("ip -4 route", "default via 10.0.1.1 dev enp7s0 metric 200"),
            ("docker info", "inactive|false||"),
            ("docker node ls", "manager1 Ready Active\nmanager2 Ready Active"),
            ("docker network ls", ""),
        ]:
            if match in command:
                return value
    kwargs["_sudo"] = False
    return original(self, fact, *args, **kwargs)


def play(filename):
    path = ROOT / (filename + ".py")
    runpy.run_path(str(path))


data = {
    "fleet": fleet,
    **fleet,
    "name": "odoo1",
}
with patch.object(Host, "get_fact", simulate), patch.dict(host.host_data, data):
    play("site")
    host.groups.append("vpn")
    play("wireguard")
    play("haproxy")
    play("private_network")
    host.groups.remove("vpn")
    host.groups.extend(["swarm", "odoo"])
    play("private_network")
    play("verify_network")
    play("docker")
    play("odoo")
    host.groups.remove("odoo")
    host.groups.append("swarm_managers")
    with patch.object(Inventory, "get_group", return_value=[host]):
        play("swarm")
    with patch.dict(fleet["managers"], {fleet["leader"]: host.name}):
        play("traefik")
        play("odoo")
