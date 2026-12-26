import json
import os
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from odoo import addons
from provision import runner as run
from provision.fleet import build_fleet, render
from wireguard import configs, wg


class Provision(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads(Path(__file__).with_name("inventory.json").read_text())
        self.f = build_fleet(self.raw)

    def test_inventory_groups(self):
        self.raw["nodes"]["idle"] = {"role": "worker", "private_ipv4": "10.0.1.40"}
        self.raw["services"]["second"] = dict(self.raw["services"]["demo"], domain=None)
        with (
            patch("provision.fleet.read_inventory", return_value=self.raw),
            patch("paramiko.ProxyCommand") as proxy,
            patch.dict(os.environ, NACHO_DIRECT="0"),
        ):
            groups = runpy.run_path(
                str(Path(__file__).resolve().parents[1] / "inventory.py")
            )
        self.assertEqual(len(groups["swarm_workers"]), 3)
        self.assertEqual(len(groups["odoo"]), 2)
        self.assertEqual(proxy.call_count, 5)
        address, vpn = groups["vpn"][0]
        self.assertEqual(address, "192.0.2.10")
        self.assertNotIn("ssh_paramiko_connect_kwargs", vpn)
        self.assertEqual(set(vpn["services"]), {"vpn"})
        self.assertIsNone(vpn["wireguard"]["version"])
        self.assertEqual(set(groups["odoo"][0][1]["services"]), {"demo", "second"})
        self.assertEqual(groups["swarm_managers"][0][1]["name"], self.f["leader"])

    def test_invalid_assignments(self):
        for name, targets in [
            ("demo", ["missing"]),
            ("demo", ["manager1"]),
            ("demo", ["odoo1", "odoo2"]),
            ("vpn", ["odoo1"]),
            ("traefik", ["manager1"]),
            ("traefik", ["manager1", "odoo2"]),
        ]:
            with (
                self.subTest(name=name, targets=targets),
                patch.dict(self.raw["services"][name], nodes=targets),
                self.assertRaises(ValueError),
            ):
                build_fleet(self.raw)

    def test_domain(self):
        self.assertEqual(self.f["odoo_base_domain"], "example.org")
        self.raw["globals"]["odoo_base_domain"] = "example.net"
        with self.assertRaises(ValueError):
            build_fleet(self.raw)

    def test_projects(self):
        template = Environment(
            loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
            trim_blocks=True,
            undefined=StrictUndefined,
        ).get_template("odoo.yaml.j2")
        for item in self.f["projects"]:
            content = template.render(
                item=item,
                traefik_swarm_network=self.f["traefik"]["network"],
            )
            result = subprocess.run(
                ["docker", "stack", "config", "-c", "-"],
                input=content,
                text=True,
                stdout=subprocess.PIPE,
                check=True,
            )
            stack = yaml.safe_load(result.stdout)
            app = stack["services"]["odoo"]
            self.assertEqual(
                bool(item["domain"]),
                "traefik.enable" in app["deploy"].get("labels", {}),
            )
            self.assertIn(
                "node.hostname == " + item["node"],
                app["deploy"]["placement"]["constraints"],
            )
            self.assertEqual(
                stack["secrets"]["db_password"]["name"],
                item["project_name"] + "_db_password",
            )
            self.assertIn(
                "workers = " + str(item["workers"]), render("odoo.conf.j2", item=item)
            )

    def test_vpn(self):
        keys = {self.f["wireguard"]["priv_key_secret_id"]: wg("genkey")}

        class Fake:
            def get(self, name, *, default=None):
                return keys.get(name, default)

        self.f["wireguard"]["peer_keys_secret_id"] = "peers"
        server, peers = configs(self.f, Fake())
        keys["peers"] = json.dumps(peers)
        self.assertEqual((server, peers), configs(self.f, Fake()))
        self.assertEqual(peers["tester"]["allowed_ips"], "192.168.24.2/32")
        self.assertEqual(
            peers["tester"]["pub_key"], wg("pubkey", peers["tester"]["priv_key"])
        )

    def test_git(self):
        subprocess.run(
            [
                str(Path(sys.executable).with_name("pyinfra")),
                "@local",
                "tests/git_repo.py",
                "-y",
            ],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            capture_output=True,
            check=True,
        )

    def test_git_hidden_credentials(self):
        from base64 import b64encode

        from pyinfra.api.command import StringCommand
        from pyinfra.connectors.util import make_unix_command

        with (
            patch("odoo.host") as target,
            patch("odoo.Vault") as vault,
            patch("odoo.git.repo") as repo,
        ):
            target.data.fleet = self.f
            vault.return_value.get.return_value = "fake-token"
            addons([("/opt/demo", "https://github.com/example/demo")])
            vault.return_value.get.assert_called_once_with(self.f["github_secret"])
            env = repo.call_args.kwargs["_env"]
            header = b64encode(b"x-access-token:fake-token").decode()
            command = make_unix_command(StringCommand("git pull"), _env=env, _sudo=True)
            self.assertNotIn(header, str(command))
            self.assertIn("*MASKED*", str(command))
            check = make_unix_command(
                StringCommand(
                    "git config --get-urlmatch http.extraHeader https://github.com/example/demo"
                ),
                _env=env,
            )
            actual = subprocess.check_output(
                ["sh", "-c", check.get_raw_value()], text=True
            )
            self.assertEqual(actual.strip(), f"Authorization: Basic {header}")

    def test_full_run_parallel(self):
        from threading import Barrier

        both_started = Barrier(2, timeout=5)
        calls = []

        def record(file, target, apply, **env):
            calls.append((file, target))
            if (file, target) in [
                ("wireguard.py", "vpn"),
                ("private_network.py", "swarm"),
            ]:
                both_started.wait()

        with patch("provision.runner.run", record):
            run.execute(self.f, "all", False)
        self.assertEqual(
            [file for file, target in calls if target == "vpn"],
            ["site.py", "private_network.py", "wireguard.py", "haproxy.py"],
        )
        self.assertEqual(
            [file for file, target in calls if target != "vpn"],
            [
                "site.py",
                "private_network.py",
                "docker.py",
                "swarm.py",
                "swarm.py",
                "traefik.py",
                "odoo.py",
            ],
        )

    def test_odoo_run(self):
        with patch("provision.runner.run") as stage:
            run.execute(self.f, "odoo", False)
            stage.assert_called_once_with("odoo.py", "swarm", False)

    def test_only_first_manager_deploys(self):
        for manager, address in self.f["managers"].items():
            with (
                self.subTest(manager=manager),
                patch("pyinfra.host") as target,
                patch("pyinfra.operations.files.template") as template,
                patch("pyinfra.operations.server.shell") as shell,
            ):
                target.name = address
                target.groups = ["swarm_managers"]
                target.data.fleet = self.f
                runpy.run_path(str(Path(__file__).resolve().parents[1] / "odoo.py"))
                self.assertEqual(template.call_count, len(self.f["projects"]))
                for call, item in zip(template.call_args_list, self.f["projects"]):
                    self.assertEqual(
                        call.kwargs["dest"], f"/opt/{item['project_name']}/compose.yaml"
                    )
                    self.assertTrue(call.kwargs["create_remote_dir"])
                    self.assertEqual(call.kwargs["mode"], "600")
                expected = []
                for item in self.f["projects"]:
                    project = item["project_name"]
                    if manager == self.f["leader"]:
                        expected.append(f"Check pending deployment {project}")
                        expected.append(f"Validate stack {project}")
                        secret = f"{project}_db_password"
                        expected.extend(
                            [
                                f"Check Docker secret {secret}",
                                f"Check for existing database before creating {secret}",
                                f"Create Docker secret {secret}",
                                f"Deploy stack {project}",
                            ]
                        )
                self.assertEqual(
                    [c.kwargs["name"] for c in shell.call_args_list], expected
                )

    def test_stack_secret_conditions(self):
        operations = [MagicMock() for _ in range(6 * len(self.f["projects"]))]
        with (
            patch("pyinfra.host") as target,
            patch("pyinfra.operations.files.template"),
            patch("pyinfra.operations.server.shell", side_effect=operations) as shell,
        ):
            target.name = self.f["managers"][self.f["leader"]]
            target.groups = ["swarm_managers"]
            target.data.fleet = self.f
            runpy.run_path(str(Path(__file__).resolve().parents[1] / "odoo.py"))
        validation, secrets, db_check = operations[1:4]
        check, guard, create, deploy = [
            c.kwargs["_if"] for c in shell.call_args_list[2:6]
        ]
        validation.did_change.return_value = secrets.did_change.return_value = False
        self.assertFalse(check())
        self.assertFalse(guard())
        self.assertFalse(deploy())
        validation.did_change.return_value = secrets.did_change.return_value = True
        secrets.stdout_lines = ["demo_db_password"]
        self.assertTrue(check())
        self.assertFalse(guard())
        db_check.did_change.return_value = False
        self.assertFalse(create())
        self.assertTrue(deploy())
        secrets.stdout_lines = ["demo_db_password_backup"]
        self.assertTrue(guard())
        db_check.did_change.return_value = True
        self.assertTrue(create())
