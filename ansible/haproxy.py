"""Configure HAProxy on the VPN gateway."""

from pyinfra.facts.files import File
from pyinfra.operations import apt, files, server, systemd

from pyinfra import host

if "vpn" in host.groups:
    fleet = host.data.fleet
    apt.packages(
        name="Install HAProxy",
        packages=["haproxy"],
        cache_time=3600,
        update=True,
        _sudo=True,
    )

    stage = "/var/lib/nacho/etc_haproxy_haproxy.cfg"
    pending = f"{stage}.pending"
    template = {
        "src": "templates/haproxy.cfg.j2",
        "public_ip": fleet["vpn"],
        "managers": fleet["managers"],
        "jinja_env_kwargs": {"trim_blocks": True},
        "user": "root",
        "group": "root",
        "_sudo": True,
    }
    files.directory(path="/var/lib/nacho", mode="700", _sudo=True)
    files.template(
        name="Stage HAProxy configuration", dest=stage, mode="600", **template
    )
    server.shell(
        name="Validate HAProxy configuration",
        commands=f"haproxy -c -f {stage}",
        _sudo=True,
    )
    config = files.template(
        name="Install validated HAProxy configuration",
        dest="/etc/haproxy/haproxy.cfg",
        mode="644",
        **template,
    )

    # Keep a failed reload pending even if the next run sees identical files.
    files.file(
        name="Mark HAProxy reload pending",
        path=pending,
        _if=config.did_change,
        _sudo=True,
    )
    systemd.service(
        name="Enable and start HAProxy",
        service="haproxy",
        enabled=True,
        running=True,
        _sudo=True,
    )
    systemd.service(
        name="Reload HAProxy configuration",
        service="haproxy",
        reloaded=True,
        _if=lambda: bool(host.get_fact(File, path=pending, _sudo=True)),
        _sudo=True,
    )
    files.file(
        name="Clear HAProxy reload marker", path=pending, present=False, _sudo=True
    )
