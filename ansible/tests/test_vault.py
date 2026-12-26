import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from provision.vault import Vault


def response(data):
    return SimpleNamespace(success=True, data=data)


class VaultSave(unittest.TestCase):
    def setUp(self):
        self.vault = Vault.__new__(Vault)
        self.vault.org = uuid4()
        self.vault.project = uuid4()
        self.api = self.vault.api = Mock()
        self.secret = SimpleNamespace(
            id=uuid4(),
            organization_id=self.vault.org,
            project_id=self.vault.project,
            key="existing",
            note="note",
            value="{}",
        )
        self.secret_id = str(self.secret.id)
        self.api.get.return_value = response(self.secret)
        self.api.list.return_value = response(SimpleNamespace(data=[]))
        self.api.create.return_value = response(self.secret)
        self.api.update.return_value = response(self.secret)

    def test_update_by_id(self):
        value = {"alice": {"allowed_ips": "192.168.24.2/32"}}
        self.assertEqual(self.vault.save(self.secret_id, value), self.secret_id)
        self.api.get.assert_called_once_with(self.secret_id)
        self.api.update.assert_called_once_with(
            str(self.vault.org),
            self.secret_id,
            "existing",
            json.dumps(value),
            "note",
            [self.vault.project],
        )
        self.api.list.assert_not_called()
        self.api.create.assert_not_called()

    def test_unchanged(self):
        self.assertEqual(self.vault.save(self.secret_id, {}), self.secret_id)
        self.api.update.assert_not_called()

    def test_missing(self):
        self.api.get.side_effect = Exception("HTTP 404 Not Found")
        self.assertEqual(self.vault.save(str(uuid4()), {}, key="peers"), self.secret_id)
        self.api.create.assert_called_once_with(
            self.vault.org, "peers", "{}", "", [self.vault.project]
        )

    def test_duplicate(self):
        self.api.list.return_value = response(
            SimpleNamespace(
                data=[SimpleNamespace(key="peers", project_ids=[self.vault.project])]
            )
        )
        with self.assertRaises(ValueError):
            self.vault.save(None, {}, key="peers")
        self.api.create.assert_not_called()

    def test_api_error(self):
        for message in ["HTTP 403", "timeout", "HTTP 500"]:
            self.api.get.side_effect = Exception(message)
            with self.assertRaisesRegex(Exception, message):
                self.vault.save(self.secret_id, {}, key="peers")
        self.api.create.assert_not_called()
