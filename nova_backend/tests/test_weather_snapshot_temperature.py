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
