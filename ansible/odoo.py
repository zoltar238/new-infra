"""Prepare Odoo workers, validate Compose on managers and deploy all stacks from the first manager."""

from base64 import b64encode
from shlex import quote

from provision.vault import Vault
from pyinfra.api import HiddenValue
from pyinfra.operations import apt, files, git, python, server

from pyinfra import host


def addons(repositories):
    fleet = host.data.fleet
    vault = Vault(**fleet["bitwarden"])
    token = vault.get(fleet["github_secret"])
    if not token.strip() or len(token.splitlines()) != 1:
        raise ValueError("Expected a GitHub access token")
    auth = b64encode(f"x-access-token:{token.strip()}".encode()).decode()
    env = {
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
        "GIT_CONFIG_VALUE_0": HiddenValue(f"Authorization: Basic {auth}"),
        "GIT_CONFIG_KEY_1": "pull.ff",
        "GIT_CONFIG_VALUE_1": "only",
    }
    for path, url in repositories:
        git.repo(
            name=f"Sync Odoo addons in {path}",
            src=url,
            dest=path,
            _env=env,
            _sudo=True,
        )


groups = getattr(host, "groups", None)
if groups and "odoo" in groups:
    apt.packages(
        name="Install Git",
        packages=["git", "ca-certificates"],
        update=True,
        cache_time=3600,
        _sudo=True,
    )
    repositories = []
    for item in host.data.projects:
        base = "/opt/odoo_" + item["project_name"]
        templates = [
            ("templates/odoo.conf.j2", "config/odoo.conf", "644"),
            (
                "templates/postgresql.conf.j2",
                "config/postgresql.conf",
                "644",
            ),
            ("templates/.env.j2", ".env", "600"),
        ]
        for src, dest, mode in templates:
            files.template(
                name=f"Install {base}/{dest}",
                src=src,
                dest=f"{base}/{dest}",
                item=item,
                user="root",
                group="root",
                create_remote_dir=True,
                mode=mode,
                _sudo=True,
                jinja_env_kwargs={"trim_blocks": True},
            )
        for repo in item["repos"]:
            repositories.append((base + "/" + repo["name"], repo["url"]))
    if repositories:
        python.call(
            name="Clone or fast-forward private addons",
            function=addons,
            repositories=repositories,
        )

elif groups and "swarm_managers" in groups:
    fleet = host.data.fleet

    for item in fleet["projects"]:
        project = item["project_name"]
        path = f"/opt/{project}/compose.yaml"
        hash_path = f"/opt/{project}/.deployed.sha256"

        # Modify compose.yaml, verify the new compose file is correct
        files.template(
            name=f"Install {path}",
            src="templates/odoo.yaml.j2",
            dest=path,
            item=item,
            traefik_swarm_network=fleet["traefik"]["network"],
            user="root",
            group="root",
            mode="600",
            create_remote_dir=True,
            jinja_env_kwargs={"trim_blocks": True},
            _sudo=True,
        )

        if host.name == fleet["managers"][fleet["leader"]]:
            secret = f"{project}_db_password"

            pending = server.shell(
                name=f"Check pending deployment {project}",
                commands=f"""
                    current=$(sha256sum {quote(path)}) || exit 1
                    previous=$(cat {quote(hash_path)} 2>/dev/null || true)

                    if [ "$current" != "$previous" ]; then
                        echo pending
                    else
                        echo deployed
                    fi
                """,
                _sudo=True,
            )

            validation = server.shell(
                name=f"Validate stack {project}",
                commands=f"docker stack config -c {quote(path)} >/dev/null",
                _if=lambda pending=pending: "pending" in pending.stdout_lines,
                _sudo=True,
            )

            secrets = server.shell(
                name=f"Check Docker secret {secret}",
                commands=(
                    "docker secret ls "
                    f"--filter name={quote(secret)} "
                    "--format '{{.Name}}'"
                ),
                _if=validation.did_change,
                _sudo=True,
            )

            db_check = server.shell(
                name=f"Check for existing database before creating {secret}",
                commands=f"""
                    services=$(docker service ls --format '{{{{.Name}}}}') || exit 1

                    if printf '%s\\n' "$services" | grep -Fxq {quote(project + "_db")}; then
                        echo 'Existing DB without a matching Docker secret. Migrate its credentials first.' >&2
                        exit 1
                    fi
                """,
                _if=lambda secrets=secrets, secret=secret: (
                    secrets.did_change() and secret not in secrets.stdout_lines
                ),
                _sudo=True,
            )

            server.shell(
                name=f"Create Docker secret {secret}",
                commands=(
                    "set -o pipefail; "
                    "head -c 32 /dev/urandom | "
                    "base64 | tr -d '\\n' | "
                    f"docker secret create {quote(secret)} -"
                ),
                _shell_executable="bash",
                _if=db_check.did_change,
                _sudo=True,
            )

            server.shell(
                name=f"Deploy stack {project}",
                commands=(
                    "docker stack deploy "
                    "--resolve-image changed "
                    f"--compose-file {quote(path)} "
                    f"{quote(project)} "
                    f"&& sha256sum {quote(path)} > {quote(hash_path)}"
                ),
                _if=validation.did_change,
                _sudo=True,
            )
