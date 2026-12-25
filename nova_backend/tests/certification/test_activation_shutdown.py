"""Windows-only cooperative stop regression. Run from a disposable checkout."""
import concurrent.futures
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows daemon")
ROOT = Path(__file__).resolve().parents[3]

# This temporary interpreter hook is scoped to the synthetic child only.
ISOLATION = r"""
import asyncio, os, socket, sys, threading, time
from pathlib import Path
state = Path(os.environ["NOVA_RUNTIME_DIR"])
def guard(event, args):
    if event == "socket.connect" and not (
        sys._getframe(1).f_code is socket.socketpair.__code__ and args[1][0] in ("127.0.0.1", "::1")
    ):
        raise PermissionError("external connection prohibited")
    if event in ("subprocess.Popen", "os.startfile", "winreg.SetValue", "winreg.DeleteValue"):
        raise PermissionError(event)
sys.addaudithook(guard)
try:
    import uvicorn
    from src.tasks.windows_startup import _WindowsRunRegistry
    _WindowsRunRegistry.get = lambda self, name: None
    from src import brain_server as b
    from src.llm.llm_gateway import llm_manager
    assert llm_manager.inference_blocked
    assert Path(b.__file__).resolve().is_relative_to(Path.cwd() / "nova_backend")
    assert Path(b.RUNTIME_GOVERNOR.ledger.path).resolve().is_relative_to(state)
    run = uvicorn.Server.run
    def bounded(self, *args, **kwargs):
        def cleanup():
            while not (state / "cleanup").exists():
                time.sleep(.2)
            self.should_exit = True
        threading.Thread(target=cleanup, daemon=True).start()
        return run(self, *args, **kwargs)
    uvicorn.Server.run = bounded
    @b.app.middleware("http")
    async def hold_one_request(request, call_next):
        if request.headers.get("x-test-drain"):
            (state / "pending").touch()
            for _ in range(400):
                if (state / "release").exists():
                    break
                await asyncio.sleep(.05)
        return await call_next(request)
except BaseException as error:
    raise SystemExit(str(error))
"""


def test_windows_graceful_drain(tmp_path):
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    # The test never reads, writes or signals a production PID file.
    exe = os.environ.get("TEST_BACKEND_PYTHON", sys.executable)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "COMSPEC", "PATH",
        "PATHEXT", "PROGRAMFILES", "PROGRAMDATA", "OS", "NUMBER_OF_PROCESSORS",
    }}
    env.update(NOVA_RUNTIME_DIR=str(tmp_path), NOVA_HOST="127.0.0.1", NOVA_PORT=str(port),
               OLLAMA_URL="http://127.0.0.1:1", LOCALAPPDATA=str(tmp_path / "Local"),
               APPDATA=str(tmp_path / "Roaming"), USERPROFILE=str(tmp_path), HOME=str(tmp_path),
               PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    (tmp_path / "sitecustomize.py").write_text(ISOLATION, encoding="utf8")
    backend = ROOT / "nova_backend"
    command = [exe, "-m", "uvicorn", "src.brain_server:app", "--host", "127.0.0.1",
               "--port", str(port), "--app-dir", str(backend)]
    stop = [exe, "-B", "-c", (
        "import sys,pathlib;sys.path.insert(0,'scripts');import stop_daemon as d;"
        "d.PID_FILE=pathlib.Path(sys.argv[1]);sys.exit(d.stop_nova())"
    ), str(tmp_path / "test.pid")]
    log = tmp_path / "server.log"

    def pending_request():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            conn.request("GET", "/", headers={"x-test-drain": "1"})
            response = conn.getresponse()
            return response.status, len(response.read())
        finally:
            conn.close()

    def wait_for(check):
        for _ in range(900):
            if check():
                return
            assert child.poll() is None, log.read_text(errors="replace")[-800:]
            time.sleep(.1)
        pytest.fail("Timed out waiting for backend")

    with log.open("w") as out:
        child = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=out,
                                 creationflags=subprocess.CREATE_NO_WINDOW,
                                 env=dict(env, PYTHONPATH=os.pathsep.join(map(str, [tmp_path, backend]))))
        try:
            wait_for(lambda: "Uvicorn running" in log.read_text(errors="replace"))
            with connect(f"ws://127.0.0.1:{port}/ws", origin=origin, proxy=None) as ws:
                assert json.loads(ws.recv(10))["type"] == "chat"
                assert json.loads(ws.recv(10))["type"] == "chat_done"
                ledger = tmp_path / "data" / "ledger.jsonl"
                before = ledger.read_bytes()
                assert before
                # A mismatched live PID must refuse without closing the socket.
                pid = tmp_path / "test.pid"
                pid.write_text(str(os.getpid()))
                assert subprocess.run(stop, env=env, cwd=ROOT).returncode == 1
                import psutil
                owners = {c.pid for c in psutil.net_connections("tcp")
                          if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN}
                assert len(owners) == 1
                pid.write_text(str(owners.pop()))
                ws.send(json.dumps({"text": "2 + 2", "turn_id": "probe"}))
                for _ in range(10):
                    frame = json.loads(ws.recv(10))
                    if frame.get("message") == "4.":
                        break
                else:
                    pytest.fail("arithmetic did not complete")
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    request = pool.submit(pending_request)
                    wait_for(lambda: (tmp_path / "pending").exists())
                    stopping = subprocess.Popen(stop, env=env, cwd=ROOT)
                    try:
                        with pytest.raises(ConnectionClosed) as closed:
                            while True:
                                ws.recv(10)
                        assert closed.value.rcvd.code == 1012
                        assert not request.done() and child.poll() is None
                    finally:
                        (tmp_path / "release").touch()
                    status, size = request.result(timeout=10)
                    assert status == 200 and size > 0
                    assert stopping.wait(65) == 0
                    assert not pid.exists()
                assert child.wait(10) == 0
                assert "Application shutdown complete" in log.read_text(errors="replace")
                after = ledger.read_bytes()
                assert after.startswith(before) and len(after) > len(before)
                assert all(json.loads(row) for row in after.splitlines())
                with socket.socket() as probe:
                    probe.settimeout(.3)
                    assert probe.connect_ex(("127.0.0.1", port)) != 0
        finally:
            (tmp_path / "cleanup").touch()
            child.wait(90)
