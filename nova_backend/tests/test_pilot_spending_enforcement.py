import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from importlib import import_module
from pathlib import Path

import pytest
from src.usage.provider_usage_store import PilotBudgetError, ProviderUsageStore


def _open_pilot(path):
    store = ProviderUsageStore(path)
    store.initialize_pilot(
        ceiling_nanos=100, model="synthetic", context_token_bound=10,
        output_token_bound=10, input_nanos_per_token=4, output_nanos_per_token=6,
    )
    return store


def _reserve(path: Path, attempt: str):
    store = ProviderUsageStore(path)
    try:
        store.reserve_pilot_attempt(attempt, model="synthetic", max_output_tokens=10)
    except PilotBudgetError:
        return False
    return True


def test_cross_process_reservations_cannot_both_use_last_budget(tmp_path):
    path = tmp_path / "usage.json"
    _open_pilot(path)
    with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
        assert sum(pool.map(_reserve, [path, path], ["first", "second"])) == 1


def test_restart_rollover_and_idempotent_settlement(tmp_path, monkeypatch):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    assert _reserve(path, "first")
    monkeypatch.setattr(import_module("src.usage.provider_usage_store"), "_utc_day", lambda: "2030-01-02")
    store.snapshot()
    assert not _reserve(path, "blocked")
    assert store.settle_pilot_attempt("first", input_tokens=1, output_tokens=1) == 10
    assert ProviderUsageStore(path).settle_pilot_attempt("first", input_tokens=1, output_tokens=1) == 10
    with pytest.raises(PilotBudgetError, match="Conflicting"):
        store.settle_pilot_attempt("first", input_tokens=0, output_tokens=0)
    assert not _reserve(path, "first")


@pytest.mark.parametrize("loss", ["deleted", "corrupt", "rolled_back", "interrupted"])
def test_active_accounting_never_resets_on_failure(tmp_path, monkeypatch, loss):
    path = tmp_path / "usage.json"
    _open_pilot(path)
    old_state = path.read_bytes()
    if loss == "interrupted":
        module = import_module("src.usage.provider_usage_store")

        real_write = module._durable_json

        def interrupted(target, state):
            if target == path:
                raise OSError("synthetic interrupted write")
            return real_write(target, state)

        with monkeypatch.context() as patch:
            patch.setattr(module, "_durable_json", interrupted)
            assert not _reserve(path, "first")
    else:
        assert _reserve(path, "first")
        if loss == "deleted":
            path.unlink()
        elif loss == "corrupt":
            path.write_text("{broken", encoding="utf-8")
        else:
            path.write_bytes(old_state)
    with pytest.raises(PilotBudgetError):
        ProviderUsageStore(path).reserve_pilot_attempt("after", model="synthetic", max_output_tokens=1)


def test_bound_violation_persistently_blocks_later_admission(tmp_path):
    path = tmp_path / "usage.json"
    store = _open_pilot(path)
    assert _reserve(path, "first")
    with pytest.raises(PilotBudgetError, match="exceeded"):
        store.settle_pilot_attempt("first", input_tokens=11, output_tokens=10)
    with pytest.raises(PilotBudgetError, match="blocked"):
        ProviderUsageStore(path).reserve_pilot_attempt("second", model="synthetic", max_output_tokens=1)
