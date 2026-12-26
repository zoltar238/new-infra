from pyinfra.facts.server import Which
from pyinfra.operations import apt, server, systemd

from pyinfra import host

if "swarm" in host.groups:
    if not host.get_fact(Which, command="docker"):
        apt.packages(
            name="Install Docker prerequisites",
            packages=["ca-certificates", "curl", "gnupg"],
            update=True,
            _sudo=True,
        )

        server.shell(
            name="Add Docker official GPG key and repository",
            commands=[
                "install -m 0755 -d /etc/apt/keyrings",
                "curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc",
                "chmod a+r /etc/apt/keyrings/docker.asc",
                (
                    'echo "deb [arch=$(dpkg --print-architecture) '
                    "signed-by=/etc/apt/keyrings/docker.asc] "
                    "https://download.docker.com/linux/ubuntu "
                    '$(. /etc/os-release && echo "$VERSION_CODENAME") stable" '
                    "| tee /etc/apt/sources.list.d/docker.list > /dev/null"
                ),
            ],
            _sudo=True,
        )

        apt.packages(
            name="Install Docker Engine and plugins",
            packages=[
                "docker-ce",
                "docker-ce-cli",
                "containerd.io",
                "docker-buildx-plugin",
                "docker-compose-plugin",
            ],
            update=True,
            _sudo=True,
        )

    apt.packages(
        name="Install Docker SDK for Python",
        packages=["python3-docker"],
        update=True,
        cache_time=3600,
        _sudo=True,
    )

    systemd.service(
        name="Ensure Docker service is running and enabled",
        service="docker",
        running=True,
        enabled=True,
        _sudo=True,
    )

    server.user(
        name="Allow the provisioning account to use Docker",
        user=host.data.get("ssh_user", "ansible"),
        groups=["docker"],
        append=True,
        _sudo=True,
    )
