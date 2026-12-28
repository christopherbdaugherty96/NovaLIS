from types import SimpleNamespace

import pytest
from src.executors import os_diagnostics_executor as diagnostics


@pytest.mark.parametrize("failure", ["disk", "zero_capacity", "memory", "cpu"])
def test_failed_read_stops_before_optional_services(monkeypatch, failure):
    def disk_usage(_):
        if failure == "disk":
            raise OSError("synthetic")
        return SimpleNamespace(total=0 if failure == "zero_capacity" else 100, used=10, free=90)

    system = SimpleNamespace(
        virtual_memory=lambda: None if failure == "memory" else SimpleNamespace(
            total=100, used=20, available=80, percent=20
        ),
        swap_memory=lambda: SimpleNamespace(total=0, used=0, percent=0),
        cpu_percent=lambda interval: None if failure == "cpu" else 0,
        boot_time=lambda: 1,
        pids=lambda: [],
        net_if_stats=lambda: {},
        Error=RuntimeError,
    )
    monkeypatch.setattr(diagnostics, "psutil", system)
    monkeypatch.setattr(diagnostics, "shutil", SimpleNamespace(disk_usage=disk_usage))
    executor = diagnostics.OSDiagnosticsExecutor()
    monkeypatch.setattr(executor, "_capability_truth_entries", lambda: pytest.fail("optional probe"))
    result = executor.execute(SimpleNamespace(request_id="synthetic"))
    assert not result.success
    assert "unavailable" in result.message.lower()
