"""Exercise the installed launcher layout on a disposable Windows runner."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from http.client import HTTPConnection
from pathlib import Path

import psutil
import pytest


pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="requires disposable GitHub-hosted Windows",
)


@pytest.mark.parametrize("folders", [
    (".venv",), ("venv",), ("venv", ".venv"), ("nova_backend/venv", "venv", ".venv"),
])
def test_source_shortcuts_use_documented_virtual_environment(tmp_path, folders):
    """A shortcut has no activated shell. Exercise both wrappers without PATH Python."""
    source = Path(__file__).resolve().parents[3]
    root = tmp_path / "Nova source"
    (root / "scripts").mkdir(parents=True)
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", *(str(root / name) for name in folders)],
        check=True, timeout=30,
    )
    env = {**os.environ, "PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
    for action in ("start", "stop"):
        wrapper = f"{action}_nova.bat"
        shutil.copy2(source / wrapper, root)
        (root / "scripts" / f"{action}_daemon.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "selected = Path(sys.prefix).relative_to(Path(__file__).parents[1])\n"
            "print(selected.as_posix(), *sys.argv[1:])\n"
            "sys.exit(2)\n", encoding="utf-8",
        )
        result = subprocess.run(
            [env["COMSPEC"], "/d", "/c", wrapper], cwd=root, env=env,
            capture_output=True, text=True, timeout=15,
        )
        assert result.returncode == 2, (wrapper, result.stdout, result.stderr)
        expected = folders[0] + (" --app-window" if action == "start" else "")
        assert result.stdout.strip() == expected


def test_installed_backend_start_reuse_stop_and_restart(tmp_path):
    # Windows can reset ProgramFiles on child creation. Use a unique temporary
    # directory under the real installation root on the disposable runner.
    with tempfile.TemporaryDirectory(prefix="Nova-test-", dir=os.environ["ProgramFiles"]) as folder:
        _exercise_launcher(Path(folder), tmp_path / "LocalAppData")


def _check_dashboard(root, local, python, port, run):
    # Capture the admitted URL in the launcher process without opening the
    # runner's default browser. No changes to the launcher's admission path.
    capture = """
import runpy
import sys
from unittest.mock import patch

sys.argv = [sys.argv[1], "--app-window"]
with patch("webbrowser.open", return_value=True) as browser:
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    except SystemExit as result:
        if result.code != 0:
            raise
    browser.assert_called_once()
    print(browser.call_args.args[0])
"""
    url = run([python, "-c", capture, str(root / "scripts" / "start_daemon.py")]).splitlines()[-1]
    assert re.fullmatch(rf"http://127\.0\.0\.1:{port}/\?launch=[0-9a-f]{{32}}", url)

    # Only in this disposable Windows test. Use a fresh headless profile and
    # keep traffic on loopback. The navigation buttons require real JS execution.
    chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    html = run([
        str(chrome), "--headless", "--dump-dom", "--no-first-run", "--disable-sync",
        "--disable-background-networking", "--disable-component-update",
        "--proxy-server=http://127.0.0.1:1", "--proxy-bypass-list=127.0.0.1",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        f"--user-data-dir={local / 'browser-test'}", url,
    ])
    assert 'id="chat-input"' in html
    assert re.search(r'<button[^>]*class="primary-nav-btn[^"]*"[^>]*data-page="chat"', html)


def _exercise_launcher(root, local):
    from websockets.sync.client import connect

    source = Path(__file__).resolve().parents[3]
    pid_path = local / "Nova" / "logs" / "nova_backend.pid"
    for tree in ("scripts", "nova_backend/src", "nova_backend/static"):
        shutil.copytree(
            source / tree, root / tree,
            ignore=shutil.ignore_patterns("__pycache__", "nova_state", "pids", "*.log"),
        )
    for wrapper in ("start_nova.bat", "stop_nova.bat"):
        shutil.copy2(source / wrapper, root)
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
    batch = [env["COMSPEC"], "/d", "/c", "start_nova.bat", "--no-browser"]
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

    for launch, reuse in ((start, batch), (batch, start)):
        try:
            output = run(launch)
            assert pid_path.is_file(), output
            backend = psutil.Process(int(pid_path.read_text()))
            assert "src.brain_server:app" in backend.cmdline()
            assert not (root / "scripts" / "pids").exists()
            assert "Already running" in run(reuse)
            assert int(pid_path.read_text()) == backend.pid
            if launch == batch:
                _check_dashboard(root, local, start[0], port, run)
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
