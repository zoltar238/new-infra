from io import StringIO
from shlex import quote

from pyinfra.api.command import StringCommand
from pyinfra.facts.server import Command
from pyinfra.operations import files, server

from pyinfra import host


def fact(command):
    return host.get_fact(Command, command=command, _sudo=True) or ""


def put(path, text, mode="644", owner="root"):
    return files.put(
        name=f"Install {path}",
        src=StringIO(text),
        dest=path,
        mode=mode,
        user=owner,
        group=owner,
        _sudo=True,
    )


def execute(command, data=None, *, step="Remote command"):
    """Runtime only. Transport sensitive values on stdin, not in command strings."""
    ok, output = host.run_shell_command(
        command=StringCommand("sudo -n /bin/bash -euo pipefail -c " + quote(command)),
        _stdin=data,
        print_input=False,
        print_output=False,
    )
    if not ok:
        raise RuntimeError(f"{step} failed on {host.name}")
    return output.stdout


def forwarding():
    put("/etc/sysctl.d/99-private-gateway.conf", "net.ipv4.ip_forward = 1\n")
    server.shell(
        name="Enable routing",
        commands='set -eu\ntest "$(sysctl -n net.ipv4.ip_forward)" = 1 || sysctl -w net.ipv4.ip_forward=1',
        _sudo=True,
    )
