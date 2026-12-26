"""Resolve secrets only in execution callbacks. Never store them in the inventory."""

import json
import os
import re
from uuid import UUID

import bitwarden_sdk as bw


def checked(response):
    if not response.success or response.data is None:
        raise RuntimeError("Bitwarden Secrets Manager request failed")
    return response.data


class Vault:
    def __init__(
        self, *, organization_id: str, project_id: str, api_url: str, identity_url: str
    ):
        self.org = UUID(organization_id)
        self.project = UUID(project_id)
        client = bw.BitwardenClient(
            bw.ClientSettings(
                api_url=api_url,
                identity_url=identity_url,
                device_type=bw.DeviceType.SDK,
                user_agent="nacho-pyinfra",
            )
        )
        token = os.getenv("BWS_ACCESS_TOKEN") or os.environ["BW_ACCESS_TOKEN"]
        if not client.auth().login_access_token(token).success:
            raise RuntimeError("Bitwarden authentication failed")
        self.api = client.secrets()

    def _lookup(self, secret_id):
        if not secret_id:
            return None
        secret_id = str(UUID(str(secret_id)))
        try:
            response = self.api.get(secret_id)
        except Exception as exc:
            # The SDK raises a generic Exception containing the API error.
            if re.search(
                r"(?i)\b(?:http(?: status)?|status(?: code)?|response error)[: (]+404\b|^404\b",
                str(exc),
            ):
                return None
            raise
        current = checked(response)
        if current.organization_id != self.org or current.project_id != self.project:
            raise ValueError(
                "Secret does not belong to the configured Bitwarden project"
            )
        return current

    def get(self, secret_id, *, default=None):
        current = self._lookup(secret_id)
        if current is not None:
            return current.value
        if default is not None:
            return default
        raise LookupError(f"Bitwarden secret {secret_id} not found")

    def save(self, secret_id, value, *, key=None):
        """Look up by UUID. Bitwarden requires a name only for creation."""
        if not isinstance(value, str):
            value = json.dumps(value, sort_keys=True)
        current = self._lookup(secret_id)
        if current is None:
            if not key:
                raise ValueError("A name is required to create a Bitwarden secret")
            # A stale inventory must not create another copy on every retry.
            for item in checked(self.api.list(str(self.org))).data:
                if self.project in item.project_ids and item.key == key:
                    raise ValueError(
                        f"Secret {key} already exists. Check its ID in OpenTofu."
                    )
            created = checked(self.api.create(self.org, key, value, "", [self.project]))
            return str(created.id)
        if current.value != value:
            checked(
                self.api.update(
                    str(self.org),
                    str(current.id),
                    current.key,
                    value,
                    current.note,
                    [self.project],
                )
            )
        return str(current.id)
