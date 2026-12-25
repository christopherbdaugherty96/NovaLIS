import sys
from pathlib import Path

from src.governor.disclosure_policy import InitiationClass

PROJECT_ROOT = Path(__file__).resolve().parents[3]
START_DAEMON_PATH = PROJECT_ROOT / "scripts" / "start_daemon.py"
STOP_DAEMON_PATH = PROJECT_ROOT / "scripts" / "stop_daemon.py"
START_BAT_PATH = PROJECT_ROOT / "start_nova.bat"
STOP_BAT_PATH = PROJECT_ROOT / "stop_nova.bat"
START_SH_PATH = PROJECT_ROOT / "start_nova.sh"


def test_startup_script_waits_for_phase_status_readiness():
    """The startup pipeline must health-check /phase-status before
    declaring Nova ready.  The logic now lives in start_daemon.py
    (called by start_nova.bat)."""
    source = START_DAEMON_PATH.read_text(encoding="utf-8")

    # Health endpoint is hit before declaring success
    assert "/phase-status" in source
    # Checks whether Nova is already running
    assert "_is_running" in source
    assert "Already running" in source
    # A failed readiness probe must preserve pre-existing listeners.
    assert "_port_available_for_startup" in source
    assert "_current_nova_listener_pid" in source


def test_start_bat_delegates_to_daemon():
    """start_nova.bat should delegate to start_daemon.py."""
    source = START_BAT_PATH.read_text(encoding="utf-8")
    assert "start_daemon" in source
    assert "--app-window" in source


def test_start_daemon_supports_app_window_mode():
    """Legacy app-window requests must use the governed OS-default handoff."""
    source = START_DAEMON_PATH.read_text(encoding="utf-8")
    assert "--app-window" in source
    assert "NOVA_BROWSER_MODE" in source
    assert "_open_dashboard" in source
    assert "open_governed_url_handoff" in source
    assert "--app=" not in source
    assert "_windows_app_browser_candidates" not in source


def test_start_daemon_uses_bounded_readiness_probe():
    source = START_DAEMON_PATH.read_text(encoding="utf-8")
    running_block = source.split("def _is_running", 1)[1].split("def _port_listener", 1)[0]
    assert "probe_phase_status" in running_block
    assert "urlopen" not in running_block


def test_start_daemon_uses_exact_backend_admission_without_path_discovery():
    source = START_DAEMON_PATH.read_text(encoding="utf-8")
    assert "spawn_admitted_backend" in source
    assert 'shutil.which("nova-start")' not in source
    assert "subprocess.Popen(" not in source
    assert "--automatic-startup" in source


def test_automatic_startup_flag_is_not_reported_as_user_initiated(monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("automatic_start_daemon", START_DAEMON_PATH)
    assert spec is not None and spec.loader is not None
    daemon = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daemon)
    captured = {}
    monkeypatch.setattr(daemon, "start_nova", lambda **kwargs: captured.update(kwargs) or 0)
    monkeypatch.setattr(
        sys, "argv", [str(START_DAEMON_PATH), "--no-browser", "--automatic-startup"]
    )

    assert daemon.main() == 0
    assert captured["initiation"] is InitiationClass.AUTOMATIC


def test_shell_launcher_uses_bounded_readiness_probe_without_curl():
    source = START_SH_PATH.read_text(encoding="utf-8")
    readiness_block = source.split("check_ready()", 1)[1].split("open_dashboard()", 1)[0]
    assert "local_readiness_probe.py" in readiness_block
    assert "curl" not in readiness_block
    assert "urllib.request" not in readiness_block
    assert "127.0.0.1|::1" in source


def test_stop_bat_delegates_to_stop_daemon():
    """stop_nova.bat should use the Python stop daemon for robust cleanup."""
    source = STOP_BAT_PATH.read_text(encoding="utf-8")
    assert "stop_daemon" in source


def test_stop_daemon_only_stops_nova_listener():
    """Stop script should clean stale PID files and avoid unknown port owners."""
    source = STOP_DAEMON_PATH.read_text(encoding="utf-8")
    assert "_is_nova_backend_command" in source
    assert "_command_line_for_pid" in source
    assert "src.brain_server:app" in source
    assert "non-Nova process" in source
    assert "PID_FILE.unlink" in source


def _isolated_stop_daemon(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("test_stop_daemon", STOP_DAEMON_PATH)
    assert spec is not None and spec.loader is not None
    daemon = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daemon)
    daemon.PID_FILE = tmp_path / "nova_backend.pid"
    daemon.PID_FILE.write_text("123", encoding="utf-8")
    command = f"python -m uvicorn src.brain_server:app --app-dir {daemon.BACKEND_DIR}"
    monkeypatch.setattr(daemon, "_command_line_for_pid", lambda pid: command)
    monkeypatch.setattr(daemon, "_port_listener", lambda: None)
    return daemon


def test_stop_matches_only_admitted_loopback_commands(tmp_path, monkeypatch):
    daemon = _isolated_stop_daemon(tmp_path, monkeypatch)
    args = ["-m", "uvicorn", "src.brain_server:app", "--host", "127.0.0.1",
            "--port", str(daemon.PORT), "--app-dir", str(daemon.BACKEND_DIR)]
    assert daemon._matches_admitted_args(args)
    args[4] = "::1"
    assert daemon._matches_admitted_args(args)
    assert not daemon._matches_admitted_args(args + ["--reload"])
    assert not daemon._matches_admitted_args(args[:-1] + [str(tmp_path)])
    for host in ("0.0.0.0", "::", "localhost", "127.0.0.2"):
        args[4] = host
        assert not daemon._matches_admitted_args(args)


def test_failed_stop_retains_pid(tmp_path, monkeypatch):
    daemon = _isolated_stop_daemon(tmp_path, monkeypatch)
    monkeypatch.setattr(daemon, "_stop_pid", lambda pid: False)
    assert daemon.stop_nova() == 1
    assert daemon.PID_FILE.read_text() == "123"


def test_successful_stop_requires_process_exit(tmp_path, monkeypatch):
    import psutil

    daemon = _isolated_stop_daemon(tmp_path, monkeypatch)
    monkeypatch.setattr(daemon, "_stop_pid", lambda pid: True)
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    assert daemon.stop_nova() == 1
    assert daemon.PID_FILE.exists()
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: False)
    assert daemon.stop_nova() == 0
    assert not daemon.PID_FILE.exists()


def test_foreign_listener_is_never_stopped(tmp_path, monkeypatch):
    daemon = _isolated_stop_daemon(tmp_path, monkeypatch)
    daemon.PID_FILE.unlink()
    monkeypatch.setattr(daemon, "_port_listener", lambda: (444, "unrelated server"))
    calls = []
    monkeypatch.setattr(daemon, "_stop_pid", lambda pid: calls.append(pid))
    assert daemon.stop_nova() == 1
    assert calls == []
