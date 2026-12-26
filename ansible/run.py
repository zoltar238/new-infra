from provision.runner import run_phase
from pyinfra.operations import python

from pyinfra import host

python.call(
    name="Deploy the full fleet",
    function=run_phase,
    inv=host.data.source_inventory,
    play="all",
    _run_once=True,
)
