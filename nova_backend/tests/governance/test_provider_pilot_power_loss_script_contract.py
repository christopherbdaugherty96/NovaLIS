"""The offline recovery controller must reach settlement after a completed mock response."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

import pytest

PROOF_PATH = Path(__file__).resolve().parents[3] / "scripts" / "verify_provider_pilot_power_loss.py"
proof_spec = spec_from_file_location("nova_provider_pilot_power_loss_proof", PROOF_PATH)
assert proof_spec is not None and proof_spec.loader is not None
proof = module_from_spec(proof_spec)
proof_spec.loader.exec_module(proof)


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
