from __future__ import annotations

"""ConnectionsStore — persists provider keys across restarts.

Saved secrets use Windows current-user DPAPI. Calendar paths are ordinary
configuration. Saved credentials enter the process environment only after a
verified store read or successful atomic write.

Design invariants:
- Key values are NEVER returned to the frontend (only masked hints).
- Health-check results are stored alongside so the UI can show last-known state.
- All mutations go through the store so there is one authoritative write path.
"""

import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.durability.maintenance import authoritative_mutation, mutation_scope
from src.utils.persistent_state import runtime_path, shared_path_lock, write_json_atomic
from src.utils.windows_dpapi import SecretProtector, WindowsDpapiProtector

# ---------------------------------------------------------------------------
# Provider registry — canonical list of what Nova can connect to
# ---------------------------------------------------------------------------

PROVIDER_REGISTRY: dict[str, dict[str, Any]] = {
    "openai": {
        "label": "OpenAI",
        "description": "Credential for governed OpenAI features.",
        "env_var": "OPENAI_API_KEY",
        "kind": "api_key",          # "api_key" | "file_path" | "token"
        "placeholder": "sk-...",
        "privacy_note": "Key sent to OpenAI servers for every API call.",
        "caps": ["63"],
    },
    "brave": {
        "label": "Brave Search",
        "description": "Governed web search. Required for real-time web lookups.",
        "env_var": "BRAVE_API_KEY",
        "kind": "api_key",
        "placeholder": "BSA...",
        "privacy_note": "Queries sent to Brave Search API.",
        "caps": ["16"],
    },
    "news": {
        "label": "News (NewsAPI)",
        "description": "Live headline fetching and news digest.",
        "env_var": "NEWS_API_KEY",
        "kind": "api_key",
        "placeholder": "Your NewsAPI.org key",
        "privacy_note": "Key sent to newsapi.org.",
        "caps": ["48", "49", "50"],
    },
    "weather": {
        "label": "Weather (Visual Crossing)",
        "description": "Current conditions, forecasts, and daily brief weather.",
        "env_var": "WEATHER_API_KEY",
        "kind": "api_key",
        "placeholder": "Your Visual Crossing key",
        "privacy_note": "Location and key sent to Visual Crossing.",
        "caps": ["55"],
    },
    "calendar": {
        "label": "Calendar (ICS file)",
        "description": "Local calendar access. Point to an .ics file from your calendar app.",
        "env_var": "NOVA_CALENDAR_ICS_PATH",
        "kind": "file_path",
        "placeholder": "C:\\Users\\You\\calendar.ics",
        "privacy_note": "Stays on this device — no data leaves locally.",
        "caps": ["57"],
    },
    "bridge": {
        "label": "Remote Bridge Token",
        "description": "Allows authenticated external access to Nova (OpenClaw remote).",
        "env_var": "NOVA_OPENCLAW_BRIDGE_TOKEN",
        "kind": "token",
        "placeholder": "Your secret bridge token",
        "privacy_note": "Token shared with any remote caller that connects.",
        "caps": [],
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mask_key(key: str) -> str:
    """Return a safe hint: first 4 chars + *** + last 2 chars."""
    if not key or len(key) < 8:
        return "***"
    return key[:4] + "..." + key[-2:]


class CredentialStorageUnavailable(RuntimeError):
    """The existing store could not be safely read or protected."""

    def __init__(self):
        super().__init__("Secure provider credential storage is unavailable.")


class ConnectionsStore:
    """Persists provider keys and health-check results."""

    @staticmethod
    def _is_connected(provider_id: str, raw_key: str, entry: dict[str, Any]) -> bool:
        if provider_id == "calendar":
            from src.skills.calendar import CalendarSkill

            return CalendarSkill.source_is_readable(CalendarSkill._calendar_path())
        return bool(raw_key and entry.get("health_ok") is True)
    SCHEMA_VERSION = "2.0"

    def __init__(
        self, path: str | Path | None = None, *, protector: SecretProtector | None = None,
        inject_environment: bool = True,
    ) -> None:
        default_path = runtime_path(__file__, "data", "nova_state", "connections", "provider_keys.json")
        self._path = Path(path) if path else default_path
        self._lock = shared_path_lock(self._path)
        self._protector = protector if protector is not None else WindowsDpapiProtector()
        if not inject_environment and path is None:
            raise ValueError("An isolated credential store requires an explicit path.")
        self._inject_environment = inject_environment
        self._injected: dict[str, str] = {}
        self._startup()

    def _startup(self) -> None:
        try:
            with mutation_scope(), self._lock:
                try:
                    raw = self._read_document()
                except FileNotFoundError:
                    self._write_state(self._default_state())
                    return
                if raw.get("schema_version") == "1.0":
                    state = self._decode(raw, legacy=True)
                    self._write_state(state)
                else:
                    state = self._decode(raw)
                for pid, entry in state["providers"].items():
                    key = entry.get("key")
                    if key and self._inject_environment:
                        env_var = PROVIDER_REGISTRY[pid]["env_var"]
                        if env_var not in os.environ:
                            os.environ[env_var] = key
                            self._injected[env_var] = key
        except (OSError, CredentialStorageUnavailable):
            # Leave unreadable legacy or protected bytes in place. Do not inject keys.
            return

    # ------------------------------------------------------------------
    # Public reads
    # ------------------------------------------------------------------

    def snapshot(self) -> list[dict[str, Any]]:
        """Return safe status for every registered provider (no key values)."""
        with self._lock:
            state = self._read_state()
        providers = state.get("providers") or {}
        result = []
        for pid, meta in PROVIDER_REGISTRY.items():
            entry = providers.get(pid) or {}
            raw_key = entry.get("key") or ""
            environment_configured = bool(str(os.getenv(meta["env_var"]) or "").strip())
            # A persisted key is not a verified connection until a health check
            # succeeds. ``None`` is the intentional unverified state after a
            # save or on first load; it must not be presented as connected.
            is_connected = self._is_connected(pid, raw_key, entry)
            result.append({
                "id": pid,
                "label": meta["label"],
                "description": meta["description"],
                "kind": meta["kind"],
                "placeholder": meta["placeholder"],
                "privacy_note": meta["privacy_note"],
                "caps": meta["caps"],
                "has_key": bool(raw_key),
                "configured": bool(raw_key or environment_configured),
                "environment_configured": environment_configured,
                "configuration_source": (
                    "stored" if raw_key else "environment" if environment_configured else "none"
                ),
                "key_hint": _mask_key(raw_key) if raw_key else "",
                "connected": is_connected,
                "health_ok": entry.get("health_ok"),          # True/False/None
                "health_detail": entry.get("health_detail") or "",
                "last_checked": entry.get("last_checked") or "",
                "updated_at": entry.get("updated_at") or "",
            })
        return result

    # ------------------------------------------------------------------
    # Public writes
    # ------------------------------------------------------------------

    @authoritative_mutation
    def save_key(self, provider_id: str, key: str) -> dict[str, Any]:
        """Persist key, update os.environ. Does NOT run health check."""
        snapshot, _generation = self._save_key_with_generation(provider_id, key)
        return snapshot

    @authoritative_mutation
    def save_key_with_generation(
        self, provider_id: str, key: str
    ) -> tuple[dict[str, Any], int]:
        """Persist a key and return the opaque generation that health may update."""
        return self._save_key_with_generation(provider_id, key)

    def _save_key_with_generation(
        self, provider_id: str, key: str
    ) -> tuple[dict[str, Any], int]:
        meta = PROVIDER_REGISTRY.get(provider_id)
        if not meta:
            raise KeyError(f"Unknown provider: {provider_id}")

        key = str(key).strip()
        with self._lock:
            state = self._read_state()
            providers = state.setdefault("providers", {})
            entry = providers.setdefault(provider_id, {})
            generation = int(entry.get("configuration_generation") or 0) + 1
            entry["key"] = key
            entry["configuration_generation"] = generation
            entry["updated_at"] = _now()
            # Reset health so UI doesn't show stale state before next check
            entry["health_ok"] = None
            entry["health_detail"] = ""
            entry["last_checked"] = ""
            state["updated_at"] = _now()
            self._write_state(state)

            env_var = meta["env_var"]
            if key:
                if self._inject_environment:
                    os.environ[env_var] = key
                    self._injected[env_var] = key
            else:
                if self._inject_environment:
                    os.environ.pop(env_var, None)
                self._injected.pop(env_var, None)

        return self._provider_snapshot(provider_id, state), generation

    @authoritative_mutation
    def record_health(
        self,
        provider_id: str,
        *,
        ok: bool,
        detail: str = "",
    ) -> dict[str, Any]:
        """Write health check result without touching the key."""
        with self._lock:
            state = self._read_state()
            providers = state.setdefault("providers", {})
            entry = providers.setdefault(provider_id, {})
            entry["health_ok"] = ok
            entry["health_detail"] = str(detail).strip()[:200]
            entry["last_checked"] = _now()
            state["updated_at"] = _now()
            self._write_state(state)
        return self._provider_snapshot(provider_id, state)

    @authoritative_mutation
    def record_health_unavailable(
        self,
        provider_id: str,
        *,
        detail: str,
    ) -> dict[str, Any]:
        """Invalidate stale health without representing policy denial as key failure."""
        with self._lock:
            state = self._read_state()
            providers = state.setdefault("providers", {})
            entry = providers.setdefault(provider_id, {})
            entry["health_ok"] = None
            entry["health_detail"] = str(detail).strip()[:200]
            entry["last_checked"] = ""
            state["updated_at"] = _now()
            self._write_state(state)
        return self._provider_snapshot(provider_id, state)

    @authoritative_mutation
    def record_health_if_current(
        self,
        provider_id: str,
        *,
        expected_generation: int,
        ok: bool | None,
        detail: str,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically ignore a health result for a replaced configuration."""
        with self._lock:
            state = self._read_state()
            providers = state.setdefault("providers", {})
            entry = providers.setdefault(provider_id, {})
            current_generation = int(entry.get("configuration_generation") or 0)
            if current_generation != int(expected_generation):
                return False, self._provider_snapshot(provider_id, state)
            entry["health_ok"] = ok
            entry["health_detail"] = str(detail).strip()[:200]
            entry["last_checked"] = _now() if ok is not None else ""
            state["updated_at"] = _now()
            self._write_state(state)
        return True, self._provider_snapshot(provider_id, state)

    @authoritative_mutation
    def clear_key(self, provider_id: str) -> dict[str, Any]:
        """Remove stored key and clear env var."""
        meta = PROVIDER_REGISTRY.get(provider_id)
        if not meta:
            raise KeyError(f"Unknown provider: {provider_id}")

        with self._lock:
            state = self._read_state()
            providers = state.setdefault("providers", {})
            entry = providers.get(provider_id) or {}
            entry["configuration_generation"] = (
                int(entry.get("configuration_generation") or 0) + 1
            )
            entry["key"] = ""
            entry["health_ok"] = None
            entry["health_detail"] = ""
            entry["last_checked"] = ""
            entry["updated_at"] = _now()
            providers[provider_id] = entry
            state["updated_at"] = _now()
            self._write_state(state)

            if self._inject_environment:
                os.environ.pop(meta["env_var"], None)
            self._injected.pop(meta["env_var"], None)
        return self._provider_snapshot(provider_id, state)

    @authoritative_mutation
    def clear_all(self) -> list[dict[str, Any]]:
        """Remove all stored keys and clear all env vars."""
        with self._lock:
            state = self._read_state()
            providers = state.get("providers") or {}
            for pid in list(providers.keys()):
                providers[pid]["configuration_generation"] = (
                    int(providers[pid].get("configuration_generation") or 0) + 1
                )
                providers[pid]["key"] = ""
                providers[pid]["health_ok"] = None
                providers[pid]["health_detail"] = ""
                providers[pid]["last_checked"] = ""
                providers[pid]["updated_at"] = _now()
            state["providers"] = providers
            state["updated_at"] = _now()
            self._write_state(state)

            if self._inject_environment:
                for meta in PROVIDER_REGISTRY.values():
                    os.environ.pop(meta["env_var"], None)
            self._injected.clear()

        return self.snapshot()

    def get_key(self, provider_id: str) -> str:
        """Return raw key value (backend use only — never sent to frontend)."""
        with self._lock:
            state = self._read_state()
        return (state.get("providers") or {}).get(provider_id, {}).get("key") or ""

    def get_key_with_generation(self, provider_id: str) -> tuple[str, int]:
        """Return the key and opaque configuration generation under one lock."""
        with self._lock:
            state = self._read_state()
        entry = (state.get("providers") or {}).get(provider_id, {})
        return entry.get("key") or "", int(entry.get("configuration_generation") or 0)

    @property
    def injects_environment(self) -> bool:
        return self._inject_environment

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "providers": {},
            "updated_at": _now(),
        }

    def _read_document(self) -> dict[str, Any]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("providers"), dict):
                raise ValueError("invalid credential store")
            return raw
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            raise CredentialStorageUnavailable() from exc

    def _decode(self, raw: dict[str, Any], *, legacy: bool = False) -> dict[str, Any]:
        if raw.get("schema_version") != ("1.0" if legacy else self.SCHEMA_VERSION):
            raise CredentialStorageUnavailable()
        entries = {}
        try:
            for pid, entry in raw["providers"].items():
                if not isinstance(entry, dict):
                    raise ValueError("invalid provider entry")
                protected = dict(entry)
                if PROVIDER_REGISTRY[pid]["kind"] == "file_path":
                    if "protected_key" in protected:
                        raise ValueError("encrypted calendar path")
                elif legacy:
                    if "protected_key" in protected:
                        raise ValueError("mixed credential formats")
                else:
                    if "key" in protected:
                        raise ValueError("plaintext secret in protected store")
                    if "protected_key" in protected:
                        protected["key"] = self._unprotect(pid, protected.pop("protected_key"))
                if "key" in protected and not isinstance(protected["key"], str):
                    raise ValueError("invalid credential value")
                entries[pid] = protected
        except Exception:
            raise CredentialStorageUnavailable() from None
        return {**raw, "providers": entries}

    def _unprotect(self, pid: str, ciphertext: str) -> str:
        plaintext = self._protector.unprotect(base64.b64decode(ciphertext, validate=True))
        provider, key = json.loads(plaintext)
        if provider != pid or not isinstance(key, str) or not key:
            raise ValueError("protected credential identity mismatch")
        return key

    def _read_state(self) -> dict[str, Any]:
        try:
            return self._decode(self._read_document())
        except (FileNotFoundError, CredentialStorageUnavailable):
            for env_var, key in self._injected.items():
                if self._inject_environment and os.environ.get(env_var) == key:
                    os.environ.pop(env_var, None)
            self._injected.clear()
            raise CredentialStorageUnavailable() from None

    def _write_state(self, state: dict[str, Any]) -> None:
        try:
            entries = {}
            secrets = [
                row["key"] for pid, row in state["providers"].items()
                if PROVIDER_REGISTRY[pid]["kind"] != "file_path" and row.get("key")
            ]
            for pid, entry in state["providers"].items():
                protected = dict(entry)
                if any(secret in str(protected.get("health_detail", "")) for secret in secrets):
                    entry["health_detail"] = protected["health_detail"] = ""
                if PROVIDER_REGISTRY[pid]["kind"] != "file_path":
                    key = protected.pop("key", "")
                    if key:
                        ciphertext = self._protector.protect(json.dumps([pid, key]).encode("utf-8"))
                        encoded = base64.b64encode(ciphertext).decode("ascii")
                        if self._unprotect(pid, encoded) != key:
                            raise ValueError("credential protection round trip failed")
                        protected["protected_key"] = encoded
                entries[pid] = protected
            write_json_atomic(self._path, {**state, "schema_version": self.SCHEMA_VERSION, "providers": entries})
        except Exception:
            raise CredentialStorageUnavailable() from None

    def _provider_snapshot(self, provider_id: str, state: dict[str, Any]) -> dict[str, Any]:
        """Build a single-provider status dict from already-read state."""
        meta = PROVIDER_REGISTRY[provider_id]
        entry = (state.get("providers") or {}).get(provider_id) or {}
        raw_key = entry.get("key") or ""
        environment_configured = bool(str(os.getenv(meta["env_var"]) or "").strip())
        return {
            "id": provider_id,
            "label": meta["label"],
            "has_key": bool(raw_key),
            "configured": bool(raw_key or environment_configured),
            "environment_configured": environment_configured,
            "configuration_source": (
                "stored" if raw_key else "environment" if environment_configured else "none"
            ),
            "key_hint": _mask_key(raw_key) if raw_key else "",
            "connected": self._is_connected(provider_id, raw_key, entry),
            "health_ok": entry.get("health_ok"),
            "health_detail": entry.get("health_detail") or "",
            "last_checked": entry.get("last_checked") or "",
            "updated_at": entry.get("updated_at") or "",
        }


# Module-level singleton
connections_store = ConnectionsStore()
