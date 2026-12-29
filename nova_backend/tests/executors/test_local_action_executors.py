from __future__ import annotations

from pathlib import Path

from src.actions.action_request import ActionRequest
from src.executors.brightness_executor import BrightnessExecutor
from src.executors.media_executor import MediaExecutor
from src.executors.open_folder_executor import OpenFolderExecutor
from src.executors.volume_executor import VolumeExecutor
from src.system_control.system_control_executor import (
    OpenPathLaunchResult,
    OpenPathLaunchState,
)


def test_volume_executor_refuses_windows_mute(monkeypatch):
    executor = VolumeExecutor()
    monkeypatch.setattr("src.system_control.system_control_executor.platform.system", lambda: "Windows")
    calls = []
    monkeypatch.setattr(executor.system_control, "set_volume", lambda **kw: calls.append(kw))
    for action in ("mute", "unmute"):
        result = executor.execute(ActionRequest(capability_id=19, params={"action": action}))
        assert not result.success
        assert result.authority_class == "reversible_local"
        assert result.external_effect is False
        assert "not available" in result.message
    assert calls == []


def test_volume_executor_windows_partial_failure(monkeypatch):
    executor = VolumeExecutor()
    monkeypatch.setattr("src.system_control.system_control_executor.platform.system", lambda: "Windows")
    calls = []

    def send(key, presses):
        calls.append((key, presses))
        return key == 0xAE

    monkeypatch.setattr(executor.system_control, "_send_windows_volume_key", send)
    result = executor.execute(ActionRequest(capability_id=19, params={"action": "set", "level": 40}))
    assert not result.success
    assert "may have changed" in result.message
    assert calls == [(0xAE, 60), (0xAF, 20)]


def test_brightness_executor_returns_canonical_unverified_metadata(monkeypatch):
    executor = BrightnessExecutor()
    monkeypatch.setattr(
        executor.system_control,
        "set_brightness",
        lambda action, level=None: True,
    )

    result = executor.execute(
        ActionRequest(capability_id=21, params={"action": "up"})
    )

    assert result.success is True
    assert result.authority_class == "reversible_local"
    assert result.external_effect is False
    assert result.reversible is True
    assert result.structured_data["outcome_state"] == "accepted_unverified"
    assert result.structured_data["request_accepted"] is True
    assert result.structured_data["effect_verified"] is False
    assert "turned" not in result.message.lower()


def test_windows_media_executor_refuses_before_dispatch(monkeypatch):
    executor = MediaExecutor()
    calls = []
    monkeypatch.setattr("src.system_control.system_control_executor.platform.system", lambda: "Windows")
    monkeypatch.setattr(executor.system_control, "control_media", lambda action: calls.append(action) or True)
    for action in ("play", "pause", "resume"):
        result = executor.execute(ActionRequest(capability_id=20, params={"action": action}))
        assert not result.success
        assert result.authority_class == "reversible_local"
        assert result.external_effect is False
        assert result.reversible is True
    invalid = executor.execute(ActionRequest(capability_id=20, params={"action": "toggle"}))
    assert not invalid.success and "Invalid media command" in invalid.message
    assert calls == []


def test_open_folder_executor_returns_canonical_local_metadata(monkeypatch, tmp_path: Path):
    executor = OpenFolderExecutor()
    target = tmp_path / "notes"
    target.mkdir()

    monkeypatch.setattr(
        executor.system_control,
        "open_path_result",
        lambda path: OpenPathLaunchResult(OpenPathLaunchState.ACCEPTED, "test_accept"),
    )
    result = executor.execute(ActionRequest(capability_id=22, params={"path": str(target)}))

    assert result.success is True
    assert result.authority_class == "reversible_local"
    assert result.external_effect is False
    assert result.reversible is True
