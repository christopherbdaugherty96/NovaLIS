from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from src.executors.info_snapshot_executor import WeatherSnapshotExecutor
from src.governor import governor_mediator as mediator


@pytest.mark.parametrize("scope", ["today", "tomorrow"])
@pytest.mark.parametrize("temp", [None, "invalid", True, "nan", "inf", 0])
def test_weather_snapshot_requires_real_temperature(monkeypatch, scope, temp):
    monkeypatch.setenv("WEATHER_API_KEY", "synthetic")
    monkeypatch.setattr(mediator, "_load_enabled_capability_ids", lambda: {55})
    invocation = mediator.GovernorMediator.parse_governed_invocation(f"weather {scope} in Cloudvale")
    assert invocation.capability_id == 55
    assert invocation.params["location"].lower() == "cloudvale"
    reading = {} if temp is None else {"temp": temp}
    payload = {"resolvedAddress": "Cloudvale", "currentConditions": reading}
    if scope == "tomorrow":
        payload["currentConditions"] = {"temp": 77}
        payload["days"] = [reading] if reading else []
    network = Mock()
    network.request.return_value = {"status_code": 200, "data": payload}
    request = SimpleNamespace(params=invocation.params, request_id="synthetic")
    result = WeatherSnapshotExecutor(network=network).execute(request)
    network.request.assert_called_once()
    widget = result.data["widget"]["data"]
    if type(temp) is int:
        assert result.success and widget["status"] == "ok" and widget["temperature"] == 0
    else:
        assert not result.success and widget["status"] == "unavailable"
        assert "temperature" not in widget


def _snapshot(monkeypatch, scope, current, day):
    monkeypatch.setenv("WEATHER_API_KEY", "synthetic")
    monkeypatch.setattr(mediator, "_load_enabled_capability_ids", lambda: {55})
    invocation = mediator.GovernorMediator.parse_governed_invocation(f"weather {scope} in Cloudvale")
    assert invocation.capability_id == 55
    network = Mock()
    network.request.return_value = {
        "status_code": 200,
        "data": {"resolvedAddress": "Cloudvale", "currentConditions": current, "days": [day]},
    }
    result = WeatherSnapshotExecutor(network=network).execute(
        SimpleNamespace(params=invocation.params, request_id="synthetic")
    )
    network.request.assert_called_once()
    return result, result.data["widget"]["data"]


@pytest.mark.parametrize("bad", [None, True, False, "invalid", "nan", "-inf"])
def test_invalid_forecast_bound(monkeypatch, bad):
    day = {"tempmax": bad, "tempmin": 0}
    result, widget = _snapshot(monkeypatch, "today", {"temp": 32}, day)
    assert result.success and "n/a/0F" in widget["forecast"]


@pytest.mark.parametrize(
    "day, expected",
    [
        ({"tempmax": 10, "tempmin": 0}, 5),
        ({"tempmax": 10}, 10),
        ({"tempmin": 0}, 0),
        ({}, None),
        ({"tempmax": False}, None),
        ({"tempmin": True, "tempmax": 10}, None),
        ({"tempmax": "invalid"}, None),
        ({"tempmin": "nan"}, None),
        ({"tempmax": "inf"}, None),
    ],
)
def test_tomorrow_bounds(monkeypatch, day, expected):
    result, widget = _snapshot(monkeypatch, "tomorrow", {"temp": 77}, day)
    if expected is None:
        assert not result.success and widget["status"] == "unavailable"
        assert "temperature" not in widget
    else:
        assert result.success and widget["temperature"] == expected
        assert "Tomorrow's forecast" in widget["summary"]
        assert "77 degrees" not in result.message


@pytest.mark.parametrize("current", [None, "invalid", [1], True])
def test_malformed_current(monkeypatch, current):
    result, widget = _snapshot(monkeypatch, "today", current, {"temp": 22})
    assert not result.success and widget["status"] == "unavailable"


def test_weather_service_fingerprint(monkeypatch):
    from src.audit import runtime_auditor as audit

    target = audit.PROJECT_ROOT / "nova_backend/src/services/weather_service.py"
    ids = audit._enabled_registry_ids(audit._load_registry())
    before = audit._runtime_fingerprint(ids)
    original = audit._stable_hash_bytes
    monkeypatch.setattr(
        audit, "_stable_hash_bytes", lambda path: original(path) + (b"mutation" if path == target else b"")
    )
    after = audit._runtime_fingerprint(ids)
    assert before["runtime_surface_hash"] != after["runtime_surface_hash"]
    assert before["runtime_fingerprint_hash"] != after["runtime_fingerprint_hash"]
    assert before["enabled_capability_ids_hash"] == after["enabled_capability_ids_hash"]
