"""Exercise the installed launcher layout on a disposable Windows runner."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from http.client import HTTPConnection
from pathlib import Path

import psutil
import pytest


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="requires disposable GitHub-hosted Windows",
)
def test_installed_backend_start_reuse_stop_and_restart(tmp_path):
    # Windows can reset ProgramFiles on child creation. Use a unique temporary
    # directory under the real installation root on the disposable runner.
    with tempfile.TemporaryDirectory(prefix="Nova-test-", dir=os.environ["ProgramFiles"]) as folder:
        _exercise_launcher(Path(folder), tmp_path / "LocalAppData")


def _exercise_launcher(root, local):
    from websockets.sync.client import connect

    source = Path(__file__).resolve().parents[3]
    pid_path = local / "Nova" / "logs" / "nova_backend.pid"
    for tree in ("scripts", "nova_backend/src", "nova_backend/static"):
        shutil.copytree(
            source / tree, root / tree,
            ignore=shutil.ignore_patterns("__pycache__", "nova_state", "pids", "*.log"),
        )
    shutil.copy2(source / "stop_nova.bat", root)
    venv = root / "nova_backend" / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)],
        check=True, timeout=30,
    )
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    env = {k: v for k, v in os.environ.items() if not k.startswith(("NOVA_", "OLLAMA_", "PYTHON"))}
    env.update({
        "LOCALAPPDATA": str(local),
        "NOVA_HOST": "127.0.0.1",
        "NOVA_PORT": str(port),
        "NOVA_RUNTIME_PROFILE": "trial",
        "PYTHONUTF8": "1",
        # Unsupported by the fixed Ollama admission policy. No model launch.
        "OLLAMA_URL": "http://127.0.0.1:1",
        "NOVA_STARTUP_TIMEOUT": "40",
    })
    start = [
        str(venv / "Scripts" / "python.exe"), str(root / "scripts" / "start_daemon.py"),
        "--no-browser",
    ]
    stop = [env["COMSPEC"], "/d", "/c", "stop_nova.bat"]

    def run(command):
        result = subprocess.run(
            command, cwd=root, env=env, capture_output=True, timeout=55,
            encoding="utf-8", errors="replace",
        )
        if result.returncode:
            log = pid_path.with_name("nova.log")
            tail = log.read_text(encoding="utf-8", errors="replace")[-1500:] if log.exists() else ""
            pytest.fail(f"Exit {result.returncode}\n{result.stdout}\n{result.stderr}\n{tail}")
        return result.stdout

    for _ in range(2):
        try:
            output = run(start)
            assert pid_path.is_file(), output
            backend = psutil.Process(int(pid_path.read_text()))
            assert "src.brain_server:app" in backend.cmdline()
            assert not (root / "scripts" / "pids").exists()
            assert "Already running" in run(start)
            assert int(pid_path.read_text()) == backend.pid
            for path in ("/phase-status", "/"):
                http = HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    http.request("GET", path)
                    response = http.getresponse()
                    assert response.status == 200
                    assert response.read()
                finally:
                    http.close()
            with connect(
                f"ws://127.0.0.1:{port}/ws", origin=f"http://127.0.0.1:{port}",
                proxy=None, open_timeout=10, close_timeout=3,
            ) as ws:
                assert json.loads(ws.recv(timeout=10))["type"] == "chat"
                assert json.loads(ws.recv(timeout=10))["type"] == "chat_done"
                ws.send(json.dumps({"type": "chat", "text": "138 plus 17"}))
                replies = []
                for _ in range(12):
                    frame = json.loads(ws.recv(timeout=10))
                    if frame["type"] == "chat":
                        replies.append(frame["message"])
                    if frame["type"] == "chat_done":
                        break
                else:
                    pytest.fail("Local arithmetic turn did not complete")
                assert replies == ["155."]
            assert backend.is_running()
        finally:
            run(stop)
        assert not pid_path.exists()
        assert not backend.is_running()
        with socket.socket() as probe:
            probe.settimeout(2)
            assert probe.connect_ex(("127.0.0.1", port)) != 0
