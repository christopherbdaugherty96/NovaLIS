from __future__ import annotations

import base64
import json
from pathlib import Path

from src.connectors.google_workspace.models import GoogleStoredCredential
from src.durability.maintenance import authoritative_mutation
from src.utils.persistent_state import runtime_path, shared_path_lock, write_json_atomic
from src.utils.windows_dpapi import SecretProtector
from src.utils.windows_dpapi import WindowsDpapiProtector as _SharedWindowsDpapiProtector


class GoogleCredentialVaultError(RuntimeError):
    pass


class WindowsDpapiProtector(_SharedWindowsDpapiProtector):
    """Preserve the Google vault's protector API and error contract."""

    _DESCRIPTION = "Nova Google Workspace credentials"
    _error_type = GoogleCredentialVaultError
    _subject = "Google credentials"
    _unsupported_message = "Secure Google credential storage requires Windows DPAPI on this build."


class EncryptedGoogleCredentialVault:
    """Single-account encrypted vault using Nova's atomic runtime-state path."""

    SCHEMA_VERSION = "1.0"

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        protector: SecretProtector | None = None,
    ) -> None:
        self._path = Path(path) if path else runtime_path(
            __file__,
            "data",
            "nova_state",
            "connections",
            "google_workspace_credentials.json",
        )
        self._protector = protector or WindowsDpapiProtector()
        self._lock = shared_path_lock(self._path)

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> GoogleStoredCredential | None:
        with self._lock:
            if not self._path.exists():
                return None
            try:
                wrapper = json.loads(self._path.read_text(encoding="utf-8"))
                if wrapper.get("schema_version") != self.SCHEMA_VERSION:
                    raise GoogleCredentialVaultError(
                        "Unsupported Google credential vault schema."
                    )
                if wrapper.get("protection") != self._protector.protection_name:
                    raise GoogleCredentialVaultError(
                        "Google credential vault protection does not match this runtime."
                    )
                ciphertext = base64.b64decode(
                    str(wrapper.get("ciphertext") or ""),
                    validate=True,
                )
                plaintext = self._protector.unprotect(ciphertext)
                payload = json.loads(plaintext.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Credential payload must be an object.")
                return GoogleStoredCredential.from_secret_payload(payload)
            except GoogleCredentialVaultError:
                raise
            except Exception as error:
                raise GoogleCredentialVaultError(
                    "Google credential vault could not be read safely."
                ) from error

    @authoritative_mutation
    def save(self, credential: GoogleStoredCredential) -> None:
        plaintext = json.dumps(
            credential.to_secret_payload(),
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("utf-8")
        ciphertext = self._protector.protect(plaintext)
        wrapper = {
            "schema_version": self.SCHEMA_VERSION,
            "provider": "google_workspace",
            "protection": self._protector.protection_name,
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        with self._lock:
            write_json_atomic(self._path, wrapper)

    @authoritative_mutation
    def delete(self) -> None:
        with self._lock:
            if self._path.exists():
                self._path.unlink()
