"""Exercise the full entry point locally without starting any SSH processes."""

import os
import runpy
from unittest.mock import patch

from provision import runner
from provision.fleet import ROOT, build_fleet, read_inventory
from pyinfra.operations import python

from pyinfra import host

if host.name != "@local":
    raise ValueError("Local fixture only")

os.environ["NACHO_INVENTORY"] = str(ROOT / "tests/inventory.json")
inv = read_inventory()
fleet = build_fleet(inv)
fleet["vpn"] = host.name
fleet["addresses"] = {"vpn1": host.name}
seen = []


def record(inv, play):
    assert inv == read_inventory()
    seen.append(play)


def check_order():
    assert seen == ["all"]


with (
    patch.dict(host.host_data, {"fleet": fleet, "source_inventory": inv}),
    patch.object(runner, "run_phase", record),
):
    runpy.run_path(str(ROOT / "run.py"))

python.call(name="Check phase order", function=check_order)
