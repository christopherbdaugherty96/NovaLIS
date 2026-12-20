"""The offline recovery controller must reach settlement after a completed mock response."""

from types import SimpleNamespace

import pytest

from scripts import verify_provider_pilot_power_loss as proof


class SelectedPhaseReached(Exception):
    pass


@pytest.mark.parametrize("phase", ["before:evidence", "after:state"])
def test_mocked_provider_reaches_settlement_write_without_a_crash(
    tmp_path, monkeypatch, capsys, phase,
):
    original_write = proof.usage_module._durable_json

    def stop_at_phase(_seconds):
        raise SelectedPhaseReached

    monkeypatch.setattr(proof, "time", SimpleNamespace(sleep=stop_at_phase))
    try:
        with pytest.raises(SelectedPhaseReached):
            proof.worker(tmp_path / phase.replace(":", "-"), "settle", phase)
    finally:
        proof.usage_module._durable_json = original_write

    output = capsys.readouterr().out
    assert '"mock_send"' in output
    assert f'"phase": "{phase}"' in output
