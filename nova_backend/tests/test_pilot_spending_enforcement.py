import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

import pytest
from src.usage.provider_usage_store import PilotBudgetError, ProviderUsageStore


def _store(path: Path):
    return ProviderUsageStore(path, pilot_container=path.parent / "container")


def _open_pilot(path: Path):
    store = _store(path)
    store.initialize_pilot(
        ceiling_nanos=100, model="synthetic", context_token_bound=10,
        output_token_bound=10, input_nanos_per_token=4, output_nanos_per_token=6,
    )
    return store


def _reserve(store: ProviderUsageStore, attempt: str, *, output: int = 10):
    store.reserve_pilot_attempt(attempt, model="synthetic", max_output_tokens=output)


def _try_reserve(store: ProviderUsageStore, attempt: str):
    try:
        _reserve(store, attempt)
    except PilotBudgetError:
        return False
    return True


def _reserve_after_restart(path: Path):
    return _try_reserve(_store(path), "restart")


def test_other_process_cannot_resume_and_concurrent_admission_respects_ceiling(tmp_path):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        assert not pool.submit(_reserve_after_restart, path).result(timeout=20)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda attempt: _try_reserve(store, attempt), ["first", "second"])) == 1


def test_restart_rollover_and_idempotent_settlement(tmp_path, monkeypatch):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    _reserve(store, "first")
    monkeypatch.setattr(import_module("src.usage.provider_usage_store"), "_utc_day", lambda: "2030-01-02")
    store.snapshot()
    restarted = _store(path)
    with pytest.raises(PilotBudgetError, match="authorization"):
        _reserve(restarted, "restart", output=1)
    restarted.reauthorize_pilot()
    with pytest.raises(PilotBudgetError, match="ceiling"):
        _reserve(restarted, "restart", output=1)
    with pytest.raises(PilotBudgetError, match="authorization"):
        _reserve(store, "stale", output=1)
    # A late provider completion can settle after the original authorization is revoked.
    assert store.settle_pilot_attempt("first", input_tokens=1, output_tokens=1) == 10
    assert restarted.settle_pilot_attempt("first", input_tokens=1, output_tokens=1) == 10
    with pytest.raises(PilotBudgetError, match="Conflicting"):
        restarted.settle_pilot_attempt("first", input_tokens=0, output_tokens=0)
    with pytest.raises(PilotBudgetError, match="already been used"):
        _reserve(restarted, "first", output=1)
    with pytest.raises(PilotBudgetError, match="ceiling"):
        _reserve(restarted, "expensive")
    _reserve(restarted, "fits", output=1)


@pytest.mark.parametrize("loss", ["deleted", "corrupt", "rolled_back_pair", "interrupted", "witness_deleted"])
def test_active_accounting_never_resets_on_failure(tmp_path, monkeypatch, loss):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    checkpoint = path.with_suffix(".pilot-checkpoint.json")
    evidence = tmp_path / "container/control/provider-pilot/accounting.json"
    old_state, old_checkpoint = path.read_bytes(), checkpoint.read_bytes()
    if loss == "interrupted":
        module = import_module("src.usage.provider_usage_store")
        real_write = module._durable_json

        def interrupted(target, state):
            if target == path:
                raise OSError("synthetic interrupted write")
            return real_write(target, state)

        with monkeypatch.context() as patch:
            patch.setattr(module, "_durable_json", interrupted)
            assert not _try_reserve(store, "first")
    else:
        _reserve(store, "first")
        if loss == "deleted":
            path.unlink()
            checkpoint.unlink()
        elif loss == "corrupt":
            path.write_text("{broken", encoding="utf-8")
        elif loss == "rolled_back_pair":
            path.write_bytes(old_state)
            checkpoint.write_bytes(old_checkpoint)
        else:
            evidence.unlink()
            path.unlink()
            checkpoint.unlink()
    assert not _try_reserve(store, "after")
    restarted = _store(path)
    with pytest.raises(PilotBudgetError):
        restarted.reauthorize_pilot()
    with pytest.raises(PilotBudgetError):
        _open_pilot(path)
    if loss != "witness_deleted":
        assert json.loads(evidence.read_text())["pilot"]["attempts"]["first"]["reserved"] == 100


def test_bound_violation_persistently_blocks_later_admission(tmp_path):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    _reserve(store, "first")
    with pytest.raises(PilotBudgetError, match="exceeded"):
        store.settle_pilot_attempt("first", input_tokens=11, output_tokens=10)
    with pytest.raises(PilotBudgetError, match="blocked"):
        _store(path).reauthorize_pilot()


@pytest.mark.parametrize("damage", ["rollback", "missing", "corrupt", "witness_missing", "checkpoint_corrupt"])
def test_detection_revokes_other_instance_but_late_settlement_survives(tmp_path, damage):
    path = tmp_path / "usage.json"
    checkpoint = path.with_suffix(".pilot-checkpoint.json")
    evidence = tmp_path / "container/control/provider-pilot/accounting.json"
    store = _open_pilot(path)
    old = {p: p.read_bytes() for p in (path, checkpoint)}
    _reserve(store, "in-flight", output=1)
    current = {p: p.read_bytes() for p in (path, checkpoint, evidence)}
    if damage == "rollback":
        for target, content in old.items():
            target.write_bytes(content)
    elif damage == "missing":
        path.unlink()
    elif damage == "corrupt":
        path.write_text("{invalid")
    elif damage == "witness_missing":
        evidence.unlink()
    else:
        checkpoint.write_text("{invalid")

    # Observe through the existing budget preflight, from a separate store
    # instance with no grant of its own to clear.
    with pytest.raises(PilotBudgetError, match="reconciliation"):
        _store(path).configure_budget()
    for target, content in current.items():
        target.write_bytes(content)
    with pytest.raises(PilotBudgetError, match="authorization"):
        _reserve(store, "blocked", output=1)
    assert store.settle_pilot_attempt("in-flight", input_tokens=1, output_tokens=1) == 10
    with pytest.raises(PilotBudgetError, match="authorization"):
        _reserve(store, "blocked", output=1)
    store.reauthorize_pilot()
    with pytest.raises(PilotBudgetError, match="already been used"):
        _reserve(store, "in-flight", output=1)
    _reserve(store, "permitted", output=1)


def test_two_slots_survive_restart_rollover_rollback_and_renewal(tmp_path, monkeypatch):
    path = tmp_path / "usage.json"
    checkpoint = path.with_suffix(".pilot-checkpoint.json")
    store = _open_pilot(path)
    _reserve(store, "settled", output=1)
    assert store.settle_pilot_attempt("settled", input_tokens=0, output_tokens=0) == 0
    old = (path.read_bytes(), checkpoint.read_bytes())
    _reserve(store, "uncertain", output=1)
    assert _store(path).snapshot()
    latest = (path.read_bytes(), checkpoint.read_bytes())
    path.write_bytes(old[0])
    checkpoint.write_bytes(old[1])
    with pytest.raises(PilotBudgetError, match="reconciliation"):
        _reserve(store, "rolled back", output=1)
    path.write_bytes(latest[0])
    checkpoint.write_bytes(latest[1])

    monkeypatch.setattr(import_module("src.usage.provider_usage_store"), "_utc_day", lambda: "2030-01-02")
    restarted = _store(path)
    restarted.reauthorize_pilot()
    restarted.snapshot()
    with pytest.raises(PilotBudgetError, match="two-attempt limit"):
        _reserve(restarted, "third", output=1)
    assert restarted.settle_pilot_attempt("uncertain", input_tokens=0, output_tokens=0) == 0
    with pytest.raises(PilotBudgetError, match="two-attempt limit"):
        _reserve(restarted, "third", output=1)
    assert len(json.loads(path.read_text())["pilot"]["attempts"]) == 2
