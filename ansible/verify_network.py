"""Run over a fresh SSH connection after Netplan has applied."""

from provision.common import fact
from pyinfra import host

if "swarm" in host.groups:
    f = host.data.fleet
    routes = fact("ip -4 route show default")
    if not any(
        line.startswith(f"default via {f['gateway']} dev {f['private_interface']} ")
        for line in routes.splitlines()
    ):
        raise RuntimeError("Private default route not active after Netplan apply")
