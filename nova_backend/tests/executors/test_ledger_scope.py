import json
from datetime import datetime, timezone

import pytest
from src.executors.os_diagnostics_executor import OSDiagnosticsExecutor
from src.ledger import writer


@pytest.mark.parametrize("size, suffix, state", [
    (1001, "", "partial"),
    (1, "broken", "invalid"),
    (1, "{}", "invalid"),
    (1, "", "not_verified"),
])
def test_counts_require_complete_readable_history(tmp_path, monkeypatch, size, suffix, state):
    path = tmp_path / "synthetic.jsonl"
    monkeypatch.setattr(writer, "LEDGER_PATH", path)
    row = json.dumps({"timestamp_utc": datetime.now(timezone.utc).isoformat(), "event_type": "TEST"})
    path.write_text((row + "\n") * size + suffix, encoding="utf8")
    status, count, _ = OSDiagnosticsExecutor._ledger_status_details()
    assert status == state
    assert count == (1 if state == "not_verified" else None)
