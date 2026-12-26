"""Invoke the existing pyinfra entry points in playbook order. Default to dry-run."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from provision.fleet import ROOT, build_fleet, read_inventory


def run(file, target, apply, **options):
    print(f"== {file} on {target}", flush=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT), **options}
    # A VPN-only subprocess never needs to open tunnels to private hosts.
    if target == "vpn":
        env["NACHO_DIRECT"] = "1"
    cmd = [
        str(Path(sys.executable).with_name("pyinfra")),
        "inventory.py",
        file,
        "--limit",
        target,
        "--yes" if apply else "--dry",
    ]
    subprocess.run(cmd, cwd=ROOT, env=env, check=True)


def execute(f, play, apply, **env):
    leader = f["managers"][f["leader"]]

    def stage(file, target):
        run(file, target, apply, **env)

    def configure_gateway():
        stage("wireguard.py", "vpn")
        stage("haproxy.py", "vpn")

    def configure_private_nodes():
        stage("private_network.py", "swarm")
        if apply:
            for attempt in range(12):
                time.sleep(5)
                try:
                    stage("verify_network.py", "swarm")
                    break
                except subprocess.CalledProcessError:
                    if attempt == 11:
                        raise

    if play in ("site", "all"):
        stage("site.py", "vpn")
        stage("site.py", "swarm")
    if play == "wireguard":
        stage("wireguard.py", "vpn")
    if play == "haproxy":
        stage("haproxy.py", "vpn")
    if play in ("private-network", "all"):
        stage("private_network.py", "vpn")
        if play == "all":
            # Keep APT operations on each machine sequential.
            with ThreadPoolExecutor(max_workers=1) as pool:
                gateway = pool.submit(configure_gateway)
                configure_private_nodes()
                gateway.result()
        else:
            configure_private_nodes()
    if play in ("docker", "swarm", "all"):
        stage("docker.py", "swarm")
    if play in ("swarm", "all"):
        # Refresh facts after initialising the first manager before any join.
        stage("swarm.py", leader)
        stage("swarm.py", "swarm")
    if play in ("proxy", "traefik", "all"):
        stage("traefik.py", leader)
    if play in ("odoo", "all") and f["projects"]:
        stage("odoo.py", "swarm")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "play",
        nargs="?",
        default="all",
        choices=[
            "inventory",
            "site",
            "wireguard",
            "haproxy",
            "private-network",
            "docker",
            "swarm",
            "proxy",
            "traefik",
            "odoo",
            "all",
        ],
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry", action="store_true")
    args = parser.parse_args()
    inv = read_inventory()
    f = build_fleet(inv)
    if args.play == "inventory":
        print(
            json.dumps(
                {
                    k: f[k]
                    for k in ("addresses", "leader", "odoo_base_domain", "projects")
                },
                indent=2,
            )
        )
        return
    run_phase(inv, args.play, args.apply)


def run_phase(inv, play, apply=True):
    # Reuse the original inventory even when a phase reconnects over SSH.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as snapshot:
        json.dump(inv, snapshot)
        snapshot.flush()
        execute(build_fleet(inv), play, apply, NACHO_INVENTORY=snapshot.name)
