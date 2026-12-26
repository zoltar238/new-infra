"""Exercise pyinfra's Git operations against a temporary local repository."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyinfra import host
from pyinfra.operations import git, python

from odoo import addons

if host.name != "@local":
    raise ValueError("Local fixture only")


def check_git():
    repo = git.repo
    with TemporaryDirectory() as root:
        src = Path(root) / "repo"
        dest = Path(root) / "dest"

        def local_repo(**kwargs):
            kwargs["_sudo"] = False
            return repo(**kwargs)

        subprocess.run(["git", "init", "-q", src], check=True)
        with (
            patch("odoo.host") as target,
            patch("odoo.Vault") as vault,
            patch("odoo.git.repo", local_repo),
        ):
            target.data.fleet = {
                "bitwarden": {
                    "organization_id": "org",
                    "project_id": "project",
                    "api_url": "api",
                    "identity_url": "identity",
                },
                "github_secret": "github",
            }
            vault.return_value.get.return_value = "fake-token"
            for value in ("one", "two"):
                (src / "addon").write_text(value)
                subprocess.run(["git", "add", "addon"], cwd=src, check=True)
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "user.name=test",
                        "-c",
                        "user.email=test@example.org",
                        "commit",
                        "-qm",
                        value,
                    ],
                    cwd=src,
                    check=True,
                )
                addons([(str(dest), str(src))])
                assert (dest / "addon").read_text() == value
                assert "Authorization" not in (dest / ".git/config").read_text()
                assert not list(Path(root).glob("odoo-git-*"))


python.call(name="Test Git clone and pull", function=check_git)
