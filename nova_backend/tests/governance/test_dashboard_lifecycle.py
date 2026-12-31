"""Exercise dashboard-only startup without a server, OS handoff or model."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest


def _script(name):
    path = Path(__file__).resolve().parents[3] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def launch(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_DASHBOARD_ONLY", "1")
    monkeypatch.setenv("NOVA_HOST", "127.0.0.1")
    monkeypatch.setenv("NOVA_PORT", "8000")
    monkeypatch.setenv("NOVA_RUNTIME_DIR", str(tmp_path))
    start = _script("start_daemon")
    stop = _script("stop_daemon")
    command = (sys.executable, "-m", "uvicorn", "src.brain_server:app", "--host",
               start.HOST, "--port", "8000", "--app-dir", str(start.BACKEND_DIR))
    root = Mock(pid=101)
    root.poll.return_value = None
    root.is_running.return_value = True
    root.children.return_value = []
    root.cmdline.return_value = list(command)
    root.exe.return_value = sys.executable
    root.create_time.return_value = 1000.25
    root.username.return_value = "fixture"
    listener = SimpleNamespace(pid=root.pid, status=psutil.CONN_LISTEN,
                               laddr=SimpleNamespace(ip=start.HOST, port=start.PORT))
    spawn = Mock(return_value=SimpleNamespace(process=root, plan=SimpleNamespace(command=command)))
    probe, evidence, browser = Mock(return_value=True), Mock(), Mock(return_value=True)
    table = Mock(side_effect=[[], [listener], [listener], [listener]])
    model = Mock(return_value=dict(inference_blocked=True, ready=False, status="unavailable",
                                  note="Dashboard only. Model chat is off.", active_model=None,
                                  fallback_model=None, using_fallback=False))
    monkeypatch.setattr(start, "read_dashboard_model_status", model)
    processes = {root.pid: root, None: root}
    monkeypatch.setattr(psutil, "net_connections", table)
    monkeypatch.setattr(psutil, "Process", lambda pid=None: processes[pid])
    monkeypatch.setattr(psutil, "wait_procs", lambda children, timeout: (children, []))
    monkeypatch.setattr(start, "spawn_admitted_backend", spawn)
    monkeypatch.setattr(start, "probe_phase_status", probe)
    monkeypatch.setattr(start, "record_backend_outcome", evidence)
    monkeypatch.setattr(start, "_open_dashboard", browser)
    guarded_stop = stop._stop_process
    monkeypatch.setattr(stop, "_stop_process", Mock(side_effect=AssertionError("unexpected stop")))
    monkeypatch.setattr(stop, "_stop_pid", Mock(side_effect=AssertionError("no PID fallback")))
    monkeypatch.setattr(start, "STARTUP_TIMEOUT", 2)
    monkeypatch.setattr(start, "_startup_ollama_status", Mock(side_effect=AssertionError("Ollama")))
    return SimpleNamespace(start=start, stop=stop, root=root, listener=listener, spawn=spawn,
                           probe=probe, evidence=evidence, browser=browser, table=table,
                           processes=processes, guarded_stop=guarded_stop, model=model)


def test_existing_listener_is_never_adopted(launch):
    launch.table.side_effect = [[launch.listener]]
    assert launch.start.start_nova() == 1
    launch.probe.assert_not_called()
    launch.browser.assert_not_called()
    launch.spawn.assert_not_called()
    launch.root.terminate.assert_not_called()


@pytest.mark.parametrize("conflict", ["unknown", "wildcard", "multiple", "denied"])
def test_ambiguous_port_fails_closed(launch, conflict):
    if conflict == "unknown":
        launch.listener.pid = None
    if conflict == "wildcard":
        launch.listener.laddr.ip = "0.0.0.0"
    launch.table.side_effect = (psutil.AccessDenied() if conflict == "denied"
                                else [[launch.listener] * (2 if conflict == "multiple" else 1)])
    assert launch.start.start_nova() == 1
    launch.spawn.assert_not_called()
    launch.probe.assert_not_called()
    launch.browser.assert_not_called()


@pytest.mark.parametrize("failure", ["foreign", "wrong_args", "replaced", "reused", "probe_error"])
def test_ownership_loss_cleans_only_our_launch(launch, failure):
    unrelated = Mock(pid=305)
    launch.processes[unrelated.pid] = unrelated
    foreign = SimpleNamespace(pid=unrelated.pid, status=psutil.CONN_LISTEN,
                              laddr=launch.listener.laddr)
    if failure == "foreign":
        launch.table.side_effect = [[], [foreign]]
    elif failure == "wrong_args":
        launch.root.cmdline.return_value.append("--other")
    elif failure == "replaced":
        launch.table.side_effect = [[], [launch.listener], [foreign]]
    elif failure == "reused":
        def replace(**kwargs):
            launch.root.is_running.return_value = False
            launch.root.poll.return_value = 0
            launch.processes[launch.root.pid] = unrelated
            return True
        launch.probe.side_effect = replace
    else:
        launch.probe.side_effect = OSError("offline fixture")

    assert launch.start.start_nova() == 1
    if failure in ("foreign", "wrong_args"):
        launch.probe.assert_not_called()
    if failure != "reused":
        launch.root.terminate.assert_called_once()
    unrelated.terminate.assert_not_called()
    launch.browser.assert_not_called()
    launch.evidence.assert_not_called()
    assert not launch.start.PID_FILE.exists()


@pytest.mark.parametrize("wrapper_exits", [True, False])
def test_wrapper_child_ready_then_graceful_stop(launch, capsys, wrapper_exits):
    child = Mock(pid=202)
    child.ppid.return_value = launch.root.pid
    child.username.return_value = "fixture"
    child.is_running.return_value = True
    child.create_time.return_value = 2000.5
    child.exe.return_value = sys._base_executable
    child.cmdline.return_value = [sys._base_executable, *launch.root.cmdline.return_value[1:]]
    launch.root.children.return_value = [child]
    launch.processes[child.pid] = child
    launch.listener.pid = child.pid
    assert launch.start.start_nova(open_browser=False) == 0
    launch.browser.assert_not_called()
    launch.evidence.assert_called_once_with(launch.spawn.return_value, outcome="ready",
                                            listener_pid=child.pid)
    assert "Dashboard visibility unverified. Model chat is off." in capsys.readouterr().out
    launch.model.assert_called_once_with(host="127.0.0.1", port=8000)
    assert launch.start.PID_FILE == launch.stop.PID_FILE
    assert launch.stop.PID_FILE.read_text() == "202 2000.5 101 1000.25"

    def graceful(process):
        assert process is child
        child.is_running.return_value = False
        launch.root.is_running.return_value = not wrapper_exits
        return True

    launch.table.side_effect = [[launch.listener], [], []]
    launch.stop._stop_process.side_effect = graceful
    assert launch.stop.stop_nova() == (0 if wrapper_exits else 1)
    launch.stop._stop_process.assert_called_once_with(child)
    assert launch.stop.PID_FILE.exists() is not wrapper_exits
    launch.root.wait.assert_called_once_with(timeout=3)
    launch.root.terminate.assert_not_called()


@pytest.mark.parametrize("problem", ["missing", "malformed", "corrupt", "reused", "foreign", "still_alive",
                                    "port_reoccupied", "stop_failed", "record_changed"])
def test_shutdown_never_retargets_or_reports_false_success(launch, problem):
    assert launch.start.start_nova(open_browser=False) == 0
    record = launch.stop.PID_FILE
    if problem == "missing":
        launch.stop.PID_FILE = record.with_name("missing.pid")
    if problem == "malformed":
        record.write_text("101")
    if problem == "corrupt":
        record.write_bytes(b"\xff")
    if problem == "reused":
        launch.root.create_time.return_value += 1
    if problem == "foreign":
        launch.listener.pid = 305

    def graceful(process):
        if problem == "record_changed":
            record.write_text("999 45.0")
        process.is_running.return_value = problem == "still_alive"
        return problem != "stop_failed"

    launch.table.side_effect = [[launch.listener], [launch.listener] if problem == "port_reoccupied" else []]
    launch.stop._stop_process.side_effect = graceful
    assert launch.stop.stop_nova() == 1
    if problem in ("missing", "malformed", "corrupt", "reused", "foreign"):
        launch.stop._stop_process.assert_not_called()
    else:
        launch.stop._stop_process.assert_called_once_with(launch.root)
    assert record.exists()
    launch.root.terminate.assert_not_called()


def test_timeout_cleans_admitted_tree_without_touching_existing_state(launch):
    child = Mock(pid=202)
    launch.root.children.return_value = [child]
    launch.start.STARTUP_TIMEOUT = 0
    assert launch.start.start_nova(open_browser=False) == 1
    launch.root.terminate.assert_called_once()
    child.terminate.assert_called_once()
    launch.evidence.assert_called_once_with(launch.spawn.return_value, outcome="readiness_timeout")
    assert not launch.start.PID_FILE.exists()


def test_existing_record_blocks_restart(launch):
    record = launch.start.PID_FILE
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("999 45.0")
    assert launch.start.start_nova() == 1
    launch.spawn.assert_not_called()
    assert record.read_text() == "999 45.0"


def test_mode_change_blocks_start_and_stop(launch, monkeypatch):
    monkeypatch.delenv("NOVA_DASHBOARD_ONLY")
    assert launch.start.start_nova() == 1
    assert launch.stop.stop_nova() == 1
    launch.table.assert_not_called()
    launch.probe.assert_not_called()
    launch.spawn.assert_not_called()


@pytest.mark.parametrize("problem", ["user", "command"])
def test_stop_guard_rejects_other_account_or_command(launch, problem, monkeypatch):
    import ctypes

    monkeypatch.setattr(ctypes, "WinDLL", Mock(side_effect=AssertionError("OS event")), raising=False)
    assert launch.start.start_nova(open_browser=False) == 0
    launch.processes[None] = Mock()
    launch.processes[None].username.return_value = "fixture"
    if problem == "user":
        launch.root.username.return_value = "different"
    else:
        launch.root.cmdline.return_value.append("--other")
    launch.table.side_effect = [[launch.listener]]
    launch.stop._stop_process.side_effect = launch.guarded_stop
    assert launch.stop.stop_nova() == 1
    launch.root.send_signal.assert_not_called()
    launch.root.wait.assert_not_called()
    assert launch.stop.PID_FILE.exists()


def test_handoff_is_not_ui_proof(launch, capsys):
    launch.browser.return_value = False
    assert launch.start.start_nova() == 2
    assert "visibility unverified" in capsys.readouterr().out
    assert launch.stop.PID_FILE.exists()
    launch.browser.assert_called_once()


@pytest.mark.parametrize("stage", ["evidence", "record"])
def test_failed_handoff_to_supervisor_cleans_up(launch, stage):
    if stage == "evidence":
        launch.evidence.side_effect = launch.start.BackendStartupAdmissionError("fixture")
    else:
        def concurrent_record(*args, **kwargs):
            launch.start.PID_FILE.write_text("999 45.0")
        launch.evidence.side_effect = concurrent_record
    assert launch.start.start_nova(open_browser=False) == 1
    launch.root.terminate.assert_called_once()
    if stage == "record":
        assert launch.start.PID_FILE.read_text() == "999 45.0"


def test_package_admission_boundaries(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "scripts"))
    from dashboard_lifecycle import dashboard_admitted, environment, inference_admitted

    with pytest.raises(ValueError):
        environment({})
    trial = environment({"NOVA_RUNTIME_PROFILE": "trial", "NOVA_DAILY_QWEN": "1"})
    assert trial["NOVA_DASHBOARD_ONLY"] == "1" and trial["NOVA_DAILY_QWEN"] == "0"
    assert trial["OLLAMA_NO_CLOUD"] == "1" and not inference_admitted()
    initial = [(2201, 75, 3072, 3072)] * 3
    final = (2048, 95, 3072, 3072)
    assert dashboard_admitted(initial, final)
    assert not dashboard_admitted(initial[:2], final)
    assert not dashboard_admitted([(2200, 75, 3072, 3072)] + initial[1:], final)
    for sample in (None, (2047, 75, 3072, 3072), (2048, 96, 3072, 3072),
                   (2048, 75, 3071, 3072), (2048, 75, 3072, 3071), (float("nan"), 75, 3072, 3072)):
        assert not dashboard_admitted(initial, sample)


@pytest.mark.parametrize("wrong", ["argv0", "image", "wrapper_child"])
def test_other_interpreter_never_probed(launch, wrong):
    if wrong == "argv0":
        launch.root.cmdline.return_value[0] = "other/python.exe"
    elif wrong == "image":
        launch.root.exe.return_value = "other/python.exe"
    else:
        child = Mock(pid=202)
        child.ppid.return_value = launch.root.pid
        child.username.return_value = "fixture"
        child.cmdline.return_value = [sys._base_executable, *launch.root.cmdline.return_value[1:]]
        child.exe.return_value = "other/python.exe"
        launch.root.children.return_value = [child]
        launch.listener.pid = child.pid
    assert launch.start.start_nova() == 1
    launch.probe.assert_not_called()
    launch.model.assert_not_called()
    launch.root.terminate.assert_called_once()


@pytest.mark.parametrize("issue", ["ready", "fallback", "missing", "unreachable", "replacement"])
def test_health_cannot_mask_missing_model_off_proof(launch, issue):
    if issue == "ready":
        launch.model.return_value["ready"] = True
    elif issue == "fallback":
        launch.model.return_value["using_fallback"] = True
    elif issue == "missing":
        launch.model.return_value.pop("inference_blocked")
    elif issue == "unreachable":
        launch.model.side_effect = OSError("offline")
    else:
        launch.table.side_effect = [[], [launch.listener], [launch.listener], []]
    assert launch.start.start_nova() == 1
    launch.model.assert_called_once()
    launch.browser.assert_not_called()
    launch.evidence.assert_not_called()
    launch.root.terminate.assert_called_once()
    assert not launch.start.PID_FILE.exists()


def test_status_probe_uses_only_bounded_local_get(monkeypatch):
    import urllib.request

    probe = _script("local_readiness_probe")
    response = Mock(status=200)
    response.headers.get_content_type.return_value = "application/json"
    response.read.return_value = b'{"ready":false}'
    from contextlib import nullcontext
    opener = Mock()
    opener.open.side_effect = lambda *args, **kwargs: nullcontext(response)
    build = Mock(return_value=opener)
    monkeypatch.setattr(urllib.request, "build_opener", build)
    with pytest.raises(RuntimeError):
        probe.read_dashboard_model_status(host="external.invalid", port=18096)
    build.assert_not_called()
    assert probe.read_dashboard_model_status(host="127.0.0.1", port=18096) == {"ready": False}
    assert build.call_args.args[0].proxies == {}
    assert isinstance(build.call_args.args[1], probe._NoRedirectHandler)
    request = opener.open.call_args.args[0]
    assert request.full_url == "http://127.0.0.1:18096/api/settings/model/status"
    assert request.method == "GET" and opener.open.call_args.kwargs["timeout"] == 3
    response.read.assert_called_once_with(8193)
    response.read.return_value = b" " * 8193
    with pytest.raises(RuntimeError, match="exceeds"):
        probe.read_dashboard_model_status(host="127.0.0.1", port=18096)
