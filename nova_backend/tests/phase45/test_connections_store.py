from __future__ import annotations

"""Tests for ConnectionsStore."""

import json
import os
from pathlib import Path

import pytest
from src.connections.connections_store import (
    PROVIDER_REGISTRY,
    ConnectionsStore,
    CredentialStorageUnavailable,
    _mask_key,
)

from tests.phase45._synthetic_credential_protector import SyntheticCredentialProtector

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_store(tmp_path: Path) -> ConnectionsStore:
    return ConnectionsStore(
        path=tmp_path / "provider_keys.json",
        protector=None if os.name == "nt" else SyntheticCredentialProtector(),
    )


# ---------------------------------------------------------------------------
# Registry sanity
# ---------------------------------------------------------------------------

class TestRegistry:
    def test_all_required_fields_present(self):
        for pid, meta in PROVIDER_REGISTRY.items():
            for field in ("label", "description", "env_var", "kind", "placeholder"):
                assert field in meta, f"Provider {pid!r} missing field {field!r}"

    def test_known_providers_exist(self):
        for pid in ("openai", "brave", "news", "weather", "calendar", "bridge"):
            assert pid in PROVIDER_REGISTRY

    def test_kinds_are_valid(self):
        valid = {"api_key", "file_path", "token"}
        for pid, meta in PROVIDER_REGISTRY.items():
            assert meta["kind"] in valid, f"{pid} has invalid kind {meta['kind']!r}"

    def test_calendar_provider_points_to_calendar_snapshot_capability(self):
        assert PROVIDER_REGISTRY["calendar"]["caps"] == ["57"]


# ---------------------------------------------------------------------------
# Key masking helper
# ---------------------------------------------------------------------------

class TestMaskKey:
    def test_short_key_returns_stars(self):
        assert _mask_key("abc") == "***"

    def test_long_key_shows_hint(self):
        result = _mask_key("sk-abcdefghij")
        assert result.startswith("sk-a")
        assert "..." in result

    def test_empty_key_returns_stars(self):
        assert _mask_key("") == "***"


# ---------------------------------------------------------------------------
# Snapshot / defaults
# ---------------------------------------------------------------------------

class TestSnapshot:
    def test_snapshot_returns_all_providers(self, tmp_path):
        store = _make_store(tmp_path)
        snap = store.snapshot()
        ids = {p["id"] for p in snap}
        for pid in PROVIDER_REGISTRY:
            assert pid in ids

    def test_default_has_key_false(self, tmp_path):
        store = _make_store(tmp_path)
        for p in store.snapshot():
            assert p["has_key"] is False

    def test_default_connected_false(self, tmp_path, monkeypatch):
        monkeypatch.delenv("NOVA_CALENDAR_ICS_PATH", raising=False)
        store = _make_store(tmp_path)
        for p in store.snapshot():
            assert p["connected"] is False

    def test_no_key_values_in_snapshot(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-secretsecret")
        for p in store.snapshot():
            assert "sk-secretsecret" not in str(p)

    def test_environment_configuration_is_reported_without_exposing_secret(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BRAVE_API_KEY", "environment-secret-value")
        store = _make_store(tmp_path)

        brave = {p["id"]: p for p in store.snapshot()}["brave"]

        assert brave["has_key"] is False
        assert brave["configured"] is True
        assert brave["environment_configured"] is True
        assert brave["configuration_source"] == "environment"
        assert "environment-secret-value" not in str(brave)
        assert brave["connected"] is False


# ---------------------------------------------------------------------------
# save_key
# ---------------------------------------------------------------------------

class TestSaveKey:
    def test_save_sets_has_key(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-testkey12345")
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["has_key"] is True

    def test_save_updates_env_var(self, tmp_path):
        store = _make_store(tmp_path)
        # Clean env first
        os.environ.pop("OPENAI_API_KEY", None)
        store.save_key("openai", "sk-testkey12345")
        assert os.environ.get("OPENAI_API_KEY") == "sk-testkey12345"
        # Cleanup
        os.environ.pop("OPENAI_API_KEY", None)

    def test_save_resets_health(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-testkey12345")
        store.record_health("openai", ok=True, detail="OK")
        store.save_key("openai", "sk-newkey99999")
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["health_ok"] is None
        assert snap["openai"]["configuration_source"] == "stored"
        assert snap["openai"]["connected"] is False

    def test_unknown_provider_raises(self, tmp_path):
        store = _make_store(tmp_path)
        with pytest.raises(KeyError):
            store.save_key("nonexistent_provider", "key")

    def test_persisted_to_disk(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("brave", "BSA-testkey999")
        raw = json.loads((tmp_path / "provider_keys.json").read_text())
        assert "key" not in raw["providers"]["brave"]
        assert raw["providers"]["brave"]["protected_key"]
        assert "BSA-testkey999" not in json.dumps(raw)
        assert store.get_key("brave") == "BSA-testkey999"


# ---------------------------------------------------------------------------
# record_health
# ---------------------------------------------------------------------------

class TestRecordHealth:
    def test_health_ok_true(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-testkey12345")
        store.record_health("openai", ok=True, detail="All good")
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["health_ok"] is True
        assert snap["openai"]["health_detail"] == "All good"

    def test_health_ok_false(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-badkey")
        store.record_health("openai", ok=False, detail="401 invalid")
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["health_ok"] is False

    def test_connected_true_only_when_key_and_health_ok(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-testkey12345")
        store.record_health("openai", ok=True)
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["connected"] is True

    def test_connected_false_when_health_fails(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-testkey12345")
        store.record_health("openai", ok=False)
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["openai"]["connected"] is False

    def test_unavailable_invalidates_stale_success_without_key_failure(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "synthetic-secret-key")
        store.record_health("openai", ok=True, detail="Connected")

        unavailable = store.record_health_unavailable(
            "openai", detail="Connection verification unavailable under policy."
        )

        assert unavailable["health_ok"] is None
        assert unavailable["connected"] is False
        assert unavailable["last_checked"] == ""
        assert "unavailable" in unavailable["health_detail"].lower()

    def test_health_result_requires_exact_configuration_generation(self, tmp_path):
        store = _make_store(tmp_path)
        _first, stale_generation = store.save_key_with_generation(
            "openai", "same-synthetic-key"
        )
        _second, current_generation = store.save_key_with_generation(
            "openai", "same-synthetic-key"
        )

        applied, snapshot = store.record_health_if_current(
            "openai",
            expected_generation=stale_generation,
            ok=True,
            detail="Stale success",
        )

        assert current_generation > stale_generation
        assert applied is False
        assert snapshot["health_ok"] is None
        assert snapshot["connected"] is False

        applied, snapshot = store.record_health_if_current(
            "openai",
            expected_generation=current_generation,
            ok=True,
            detail="Current success",
        )
        assert applied is True
        assert snapshot["health_ok"] is True

    def test_provider_state_matrix_distinguishes_unverified_healthy_and_failed(self, tmp_path, monkeypatch):
        monkeypatch.delenv("WEATHER_API_KEY", raising=False)
        store = _make_store(tmp_path)
        saved = store.save_key("weather", "vcweather-test-key")
        assert saved["configuration_source"] == "stored"
        assert saved["health_ok"] is None
        assert saved["connected"] is False

        unverified = {p["id"]: p for p in store.snapshot()}["weather"]
        assert unverified["configured"] is True
        assert unverified["has_key"] is True
        assert unverified["environment_configured"] is True
        assert unverified["configuration_source"] == "stored"
        assert unverified["health_ok"] is None
        assert unverified["connected"] is False

        store.record_health("weather", ok=True)
        healthy = {p["id"]: p for p in store.snapshot()}["weather"]
        assert healthy["health_ok"] is True
        assert healthy["connected"] is True

        store.record_health("weather", ok=False)
        failed = {p["id"]: p for p in store.snapshot()}["weather"]
        assert failed["health_ok"] is False
        assert failed["connected"] is False


# ---------------------------------------------------------------------------
# clear_key
# ---------------------------------------------------------------------------

class TestClearKey:
    def test_clear_removes_key(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("brave", "BSA-key123456")
        store.clear_key("brave")
        snap = {p["id"]: p for p in store.snapshot()}
        assert snap["brave"]["has_key"] is False

    def test_clear_removes_env_var(self, tmp_path):
        store = _make_store(tmp_path)
        os.environ["BRAVE_API_KEY"] = "BSA-key123456"
        store.save_key("brave", "BSA-key123456")
        store.clear_key("brave")
        assert os.environ.get("BRAVE_API_KEY") is None

    def test_clear_unknown_provider_raises(self, tmp_path):
        store = _make_store(tmp_path)
        with pytest.raises(KeyError):
            store.clear_key("unknown_provider")


# ---------------------------------------------------------------------------
# clear_all
# ---------------------------------------------------------------------------

class TestClearAll:
    def test_clear_all_removes_every_key(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("openai", "sk-key1234567")
        store.save_key("news", "newskey123456")
        store.clear_all()
        for p in store.snapshot():
            assert p["has_key"] is False

    def test_clear_all_clears_env_vars(self, tmp_path):
        store = _make_store(tmp_path)
        os.environ["OPENAI_API_KEY"] = "sk-key1234567"
        os.environ["NEWS_API_KEY"] = "newskey123456"
        store.save_key("openai", "sk-key1234567")
        store.save_key("news", "newskey123456")
        store.clear_all()
        assert os.environ.get("OPENAI_API_KEY") is None
        assert os.environ.get("NEWS_API_KEY") is None


# ---------------------------------------------------------------------------
# get_key (internal use — returns raw value)
# ---------------------------------------------------------------------------

class TestGetKey:
    def test_returns_raw_key(self, tmp_path):
        store = _make_store(tmp_path)
        store.save_key("weather", "vcweather123456")
        assert store.get_key("weather") == "vcweather123456"

    def test_returns_empty_when_not_set(self, tmp_path):
        store = _make_store(tmp_path)
        assert store.get_key("weather") == ""


# ---------------------------------------------------------------------------
# Persistence — reload from disk
# ---------------------------------------------------------------------------

class TestPersistence:
    def test_second_instance_reads_stored_keys(self, tmp_path):
        s1 = _make_store(tmp_path)
        s1.save_key("news", "newskey123456789")
        s2 = _make_store(tmp_path)
        assert s2.get_key("news") == "newskey123456789"

def test_migration_is_atomic_and_retry_preserves_calendar_and_environment(tmp_path, monkeypatch):
    path = tmp_path / "provider_keys.json"
    path.write_text(json.dumps({
        "schema_version": "1.0",
        "providers": {
            "openai": {"key": "synthetic-legacy-secret", "configuration_generation": 7},
            "bridge": {"key": "synthetic-bridge-secret"},
            "calendar": {"key": "synthetic.ics"},
        },
    }), encoding="utf-8")
    legacy = path.read_bytes()
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-environment-secret")
    monkeypatch.delenv("NOVA_OPENCLAW_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_CALENDAR_ICS_PATH", raising=False)

    def interrupted(target, document):
        assert target == path
        staged = json.dumps(document)
        assert "synthetic-legacy-secret" not in staged
        assert "synthetic-bridge-secret" not in staged
        raise OSError("synthetic interrupted replacement")

    with monkeypatch.context() as attempt:
        attempt.setattr("src.connections.connections_store.write_json_atomic", interrupted)
        store = _make_store(tmp_path)
        with pytest.raises(CredentialStorageUnavailable):
            store.get_key("openai")
    assert path.read_bytes() == legacy
    assert "NOVA_OPENCLAW_BRIDGE_TOKEN" not in os.environ

    store = _make_store(tmp_path)
    assert store.get_key_with_generation("openai") == ("synthetic-legacy-secret", 7)
    assert os.environ["OPENAI_API_KEY"] == "synthetic-environment-secret"
    assert store.get_key("bridge") == "synthetic-bridge-secret"
    persisted = json.loads(path.read_text(encoding="utf-8"))
    assert persisted["providers"]["calendar"]["key"] == "synthetic.ics"
    assert all("key" not in persisted["providers"][pid] for pid in ("openai", "bridge"))


@pytest.mark.parametrize("corruption", ["wrong_identity", "invalid_ciphertext", "mixed_plaintext"])
def test_unreadable_protected_state_never_falls_back(tmp_path, monkeypatch, corruption):
    path = tmp_path / "provider_keys.json"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = ConnectionsStore(path, protector=SyntheticCredentialProtector())
    store.save_key("openai", "synthetic-current-secret")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if corruption == "invalid_ciphertext":
        raw["providers"]["openai"]["protected_key"] = "invalid!"
    if corruption == "mixed_plaintext":
        raw["providers"]["openai"]["key"] = "synthetic-stale-secret"
    path.write_text(json.dumps(raw), encoding="utf-8")
    before = path.read_bytes()
    monkeypatch.delenv("OPENAI_API_KEY")
    protector = SyntheticCredentialProtector(b"wrong-user" if corruption == "wrong_identity" else b"synthetic-owner")
    restarted = ConnectionsStore(path, protector=protector)
    with pytest.raises(CredentialStorageUnavailable):
        restarted.get_key("openai")
    with pytest.raises(CredentialStorageUnavailable):
        restarted.save_key("openai", "synthetic-replacement")
    assert path.read_bytes() == before
    assert "OPENAI_API_KEY" not in os.environ


def test_old_plaintext_reader_cannot_resurrect_saved_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = _make_store(tmp_path)
    store.save_key("openai", "synthetic-old-secret")
    store.save_key("openai", "synthetic-new-secret")
    path = tmp_path / "provider_keys.json"

    def legacy_reader():
        return json.loads(path.read_text(encoding="utf-8"))["providers"]["openai"].get("key", "")

    assert legacy_reader() == ""
    assert _make_store(tmp_path).get_key("openai") == "synthetic-new-secret"
    store.clear_key("openai")
    assert legacy_reader() == ""
    assert _make_store(tmp_path).get_key("openai") == ""
    assert "protected_key" not in json.loads(path.read_text(encoding="utf-8"))["providers"]["openai"]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows current-user DPAPI")
def test_windows_fresh_process_reads_native_protected_secret(tmp_path, monkeypatch):
    import subprocess
    import sys

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = _make_store(tmp_path)
    store.save_key("openai", "synthetic-windows-restart")
    path = tmp_path / "provider_keys.json"
    assert b"synthetic-windows-restart" not in path.read_bytes()
    runtime = tmp_path / "child-runtime"
    child_env = dict(os.environ, NOVA_RUNTIME_DIR=str(runtime))
    child_env.pop("OPENAI_API_KEY")
    child_env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    code = (
        "import os,sys; from src.connections.connections_store import ConnectionsStore; "
        "s=ConnectionsStore(sys.argv[1]); "
        "assert s.get_key('openai') == os.environ['OPENAI_API_KEY'] == 'synthetic-windows-restart'"
    )
    subprocess.run([sys.executable, "-c", code, str(path)], env=child_env, check=True, timeout=30)

    document = json.loads(path.read_text(encoding="utf-8"))
    document["providers"]["openai"]["protected_key"] = "aW52YWxpZC1kcGFwaS1jaXBoZXJ0ZXh0"
    path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.delenv("OPENAI_API_KEY")
    restarted = _make_store(tmp_path)
    with pytest.raises(CredentialStorageUnavailable):
        restarted.get_key("openai")
    assert "OPENAI_API_KEY" not in os.environ


@pytest.mark.skipif(os.name == "nt", reason="Requires platform without native DPAPI")
def test_unsupported_platform_rejects_secret_save_but_preserves_calendar(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_CALENDAR_ICS_PATH", raising=False)
    store = ConnectionsStore(tmp_path / "provider_keys.json")
    store.save_key("calendar", "synthetic.ics")
    with pytest.raises(CredentialStorageUnavailable):
        store.save_key("openai", "synthetic-unsupported-secret")
    assert store.get_key("calendar") == "synthetic.ics"
    assert store.get_key("openai") == ""
    assert "OPENAI_API_KEY" not in os.environ
