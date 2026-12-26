import unittest
from unittest.mock import patch

import wireguard as wg


class WireGuardConfig(unittest.TestCase):
    def setUp(self):
        def mock(name):
            return self.enterContext(patch.object(wg, name))

        self.host = mock("host")
        self.host.data.fleet = {
            "wireguard": {"port": 49911, "peer_keys_secret_id": "peer-id"},
            "bitwarden": {
                "organization_id": "org",
                "project_id": "project",
                "api_url": "api",
                "identity_url": "identity",
            },
        }
        self.vault = mock("Vault").return_value
        self.vault.save.return_value = "peer-id"
        mock("configs").return_value = ({"wg_conf_peers": []}, {"alice": "profile"})
        self.files = mock("files")
        self.template = self.files.template
        self.service = mock("systemd").service
        self.check = mock("execute")
        self.shell = mock("server").shell
        mock("python").call.side_effect = lambda name, function: function()

    def commands(self):
        return [
            call.kwargs["commands"].removeprefix("set -eu\n")
            for call in self.shell.call_args_list
        ]

    def test_unchanged(self):
        self.template.return_value.did_change.return_value = False
        wg.configure()
        self.assertNotIn("systemctl stop wg-quick@wg0", self.commands())
        wg.Vault.assert_called_once_with(
            organization_id="org",
            project_id="project",
            api_url="api",
            identity_url="identity",
        )
        self.service.assert_called_once()
        self.vault.save.assert_called_once_with(
            "peer-id", {"alice": "profile"}, key="wg_peer_keys"
        )

    def test_new_id_requires_inventory_update(self):
        self.vault.save.return_value = "new-id"
        with self.assertRaisesRegex(RuntimeError, "new-id"):
            wg.configure()
        self.template.assert_not_called()
        self.service.assert_not_called()

    def test_changed(self):
        wg.configure()
        args = self.template.call_args.kwargs
        self.assertTrue(args["src"].endswith("templates/wg-server.conf.j2"))
        self.assertEqual(args["mode"], "600")
        self.assertTrue(args["_sudo"])
        self.assertIn("systemctl stop wg-quick@wg0", self.commands())
        self.assertIn(f"mv -fT {args['dest']} {wg.CONFIG}", self.commands())
        self.service.assert_called_once()

    def test_validation_failure(self):
        self.check.side_effect = RuntimeError("invalid")
        with self.assertRaisesRegex(RuntimeError, "invalid"):
            wg.configure()
        self.assertNotIn("systemctl stop wg-quick@wg0", self.commands())
        args = self.template.call_args.kwargs
        create, remove = self.files.directory.call_args_list
        self.assertEqual(create.kwargs["mode"], "700")
        self.assertEqual(create.kwargs["path"], args["_temp_dir"])
        self.assertEqual(remove.kwargs["path"], args["_temp_dir"])
        self.assertFalse(remove.kwargs["present"])
        self.assertEqual(self.files.file.call_args.kwargs["path"], args["dest"])
        self.assertFalse(self.files.file.call_args.kwargs["present"])
        self.vault.save.assert_called_once()

    def test_rename_failure(self):
        def fail(commands, **kwargs):
            if commands.startswith("set -eu\nmv "):
                raise RuntimeError("rename")

        self.shell.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "rename"):
            wg.configure()
        self.assertIn("systemctl start wg-quick@wg0", self.commands())
        self.vault.save.assert_called_once()
