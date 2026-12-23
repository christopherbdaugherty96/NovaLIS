from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[3]
START_DAEMON_PATH = PROJECT_ROOT / "scripts" / "start_daemon.py"


def _load_start_daemon():
    spec = importlib.util.spec_from_file_location("f05b_start_daemon", START_DAEMON_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dashboard_uses_governed_os_handoff_without_candidate_probe(monkeypatch):
    daemon = _load_start_daemon()
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        daemon,
        "open_governed_url_handoff",
        lambda **kwargs: calls.append(kwargs) or True,
    )
    monkeypatch.setattr(
        daemon.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("dashboard handoff must not spawn a browser executable")
        ),
    )

    assert daemon._open_dashboard(open_as_app=True) is True
    assert len(calls) == 1
    assert re.fullmatch(rf"{re.escape(daemon.BASE_URL)}/\?launch=[0-9a-f]{{32}}", str(calls[0]["uri"]))
    assert calls[0]["kind"] is daemon.URLHandoffKind.STARTUP_DASHBOARD
    assert str(calls[0]["request_id"]).startswith("startup-dashboard-")

    source = START_DAEMON_PATH.read_text(encoding="utf-8")
    assert "_windows_app_browser_candidates" not in source
    assert "webbrowser.open" not in source
    assert "--app=" not in source


def test_each_dashboard_handoff_uses_a_fresh_local_navigation(monkeypatch):
    daemon = _load_start_daemon()
    calls: list[str] = []
    monkeypatch.setattr(
        daemon,
        "open_governed_url_handoff",
        lambda **kwargs: calls.append(str(kwargs["uri"])) or True,
    )

    assert daemon._open_dashboard() is True
    assert daemon._open_dashboard() is True
    assert len(calls) == 2 and calls[0] != calls[1]
    assert all(uri.startswith(f"{daemon.BASE_URL}/?launch=") for uri in calls)


def test_dashboard_admission_failure_is_truthful_and_attempts_nothing(monkeypatch):
    daemon = _load_start_daemon()
    monkeypatch.setattr(
        daemon,
        "open_governed_url_handoff",
        lambda **_kwargs: (_ for _ in ()).throw(
            daemon.URLHandoffAdmissionError("evidence unavailable")
        ),
    )
    monkeypatch.setattr(
        daemon.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("denied dashboard handoff must not spawn a process")
        ),
    )

    assert daemon._open_dashboard(open_as_app=True) is False


def test_dashboard_attempted_handoff_reports_unverified_outcome(monkeypatch, capsys):
    daemon = _load_start_daemon()
    monkeypatch.setattr(
        daemon,
        "open_governed_url_handoff",
        lambda **_kwargs: (_ for _ in ()).throw(
            daemon.URLHandoffAdmissionError(
                "outcome evidence unavailable",
                handoff_attempted=True,
            )
        ),
    )

    assert daemon._open_dashboard() is False

    captured = capsys.readouterr()
    assert "was attempted" in captured.err
    assert "outcome could not be verified" in captured.err
    assert "was not admitted" not in captured.err


def test_startup_contract_opens_dashboard_only_after_readiness():
    source = START_DAEMON_PATH.read_text(encoding="utf-8")
    start_block = source.split("def start_nova", 1)[1].split("def main", 1)[0]
    ready_branch = start_block.split("if _is_running():", 1)[1]
    assert "_open_dashboard" in ready_branch
    spawned_branch = start_block.split("launch = spawn_admitted_backend", 1)[1]
    assert spawned_branch.index("if _is_running():") < spawned_branch.index("_open_dashboard")



def test_failed_readiness_probe_preserves_existing_nova(monkeypatch, capsys):
    daemon = _load_start_daemon()
    monkeypatch.setattr(daemon, "probe_phase_status", lambda **_kwargs: False)
    monkeypatch.setattr(
        daemon, "_port_listener",
        lambda: (123, f"python -m uvicorn src.brain_server:app --app-dir {daemon.BACKEND_DIR}"),
    )

    def unexpected(*_args, **_kwargs):
        raise AssertionError("Launcher must preserve the existing listener")

    monkeypatch.setattr(psutil, "Process", unexpected)
    monkeypatch.setattr(daemon, "spawn_admitted_backend", unexpected)
    monkeypatch.setattr(daemon, "_ensure_ollama", unexpected)

    assert daemon.start_nova(open_browser=False) == 1
    assert "readiness could not be confirmed" in capsys.readouterr().err


def test_ready_nova_reuses_existing_dashboard(monkeypatch):
    daemon = _load_start_daemon()
    handoffs = []
    monkeypatch.setattr(daemon, "probe_phase_status", lambda **_kwargs: True)
    monkeypatch.setattr(daemon, "_open_dashboard", lambda **kwargs: handoffs.append(kwargs) or True)

    assert daemon.start_nova(app_window=True) == 0
    assert handoffs == [{"open_as_app": True}]


def test_free_port_reaches_admitted_startup(monkeypatch, tmp_path):
    daemon = _load_start_daemon()
    monkeypatch.setattr(daemon, "probe_phase_status", lambda **_kwargs: False)
    monkeypatch.setattr(daemon, "_port_listener", lambda: None)
    monkeypatch.setattr(daemon, "_ensure_ollama", lambda: None)
    monkeypatch.setattr(daemon, "PID_DIR", tmp_path)
    attempts = []

    def refuse_launch(**kwargs):
        attempts.append(kwargs)
        raise daemon.BackendStartupAdmissionError("test refusal")

    monkeypatch.setattr(daemon, "spawn_admitted_backend", refuse_launch)

    assert daemon.start_nova(open_browser=False) == 1
    assert len(attempts) == 1
    assert attempts[0]["port"] == daemon.PORT


def test_ready_backend_does_not_mask_rejected_handoff(monkeypatch):
    daemon = _load_start_daemon()
    monkeypatch.setattr(daemon, "_is_running", lambda: True)
    monkeypatch.setattr(daemon, "_open_dashboard", lambda **kwargs: False)
    assert daemon.start_nova() == 2
    assert daemon.start_nova(open_browser=False) == 0


def test_blocked_launcher_log_stops_before_any_launch(tmp_path, monkeypatch, capsys):
    daemon = _load_start_daemon()
    monkeypatch.setattr(daemon, "_is_running", lambda: False)
    monkeypatch.setattr(daemon, "_port_listener", lambda: None)
    monkeypatch.setattr(daemon, "PID_DIR", tmp_path)
    (tmp_path / "nova.log").mkdir()

    def unexpected(*args, **kwargs):
        raise AssertionError("No process should be started")

    monkeypatch.setattr(daemon, "_ensure_ollama", unexpected)
    monkeypatch.setattr(daemon, "spawn_admitted_backend", unexpected)
    assert daemon.start_nova() == 1
    assert "Cannot open launcher log" in capsys.readouterr().err


def test_pid_write_failure_cleans_up_only_new_launch(tmp_path, monkeypatch):
    from types import SimpleNamespace

    daemon = _load_start_daemon()
    checks = iter([False, True])
    stopped = []
    launch = SimpleNamespace(process=SimpleNamespace(pid=123))
    owned = SimpleNamespace(observe=lambda: None, stop=lambda: stopped.append(launch) or True)
    monkeypatch.setattr(daemon, "_is_running", lambda: next(checks))
    monkeypatch.setattr(daemon, "_port_listener", lambda: None)
    monkeypatch.setattr(daemon, "_ensure_ollama", lambda: None)
    monkeypatch.setattr(daemon, "PID_DIR", tmp_path)
    monkeypatch.setattr(daemon, "PID_FILE", tmp_path)  # cannot write a PID over a directory
    monkeypatch.setattr(daemon, "spawn_admitted_backend", lambda **kwargs: launch)
    monkeypatch.setattr(daemon, "record_backend_outcome", lambda *args, **kwargs: None)
    monkeypatch.setattr(daemon, "_AdmittedProcessTree", lambda proc: owned)
    assert daemon.start_nova(open_browser=False) == 1
    assert stopped == [launch]
