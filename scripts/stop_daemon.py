#!/usr/bin/env python3
"""Stop the Nova backend background process safely.

The Windows ``stop_nova.bat`` wrapper delegates here so stop behavior can
clean stale PID files and fall back to a Nova-owned port listener when the PID
file is missing or stale. Unknown processes on the configured port are left
alone.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from daemon_paths import launcher_directory

PORT = int(os.environ.get("NOVA_PORT", "8000"))
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "nova_backend"
PID_DIR = launcher_directory(PROJECT_ROOT)
PID_FILE = PID_DIR / "nova_backend.pid"


def _pid_from_file() -> int | None:
    try:
        raw = PID_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _port_listener() -> tuple[int, str] | None:
    import psutil

    for conn in psutil.net_connections(kind="tcp"):
        try:
            if not conn.laddr or conn.laddr.port != PORT:
                continue
            if conn.status != psutil.CONN_LISTEN or not conn.pid:
                continue
            proc = psutil.Process(conn.pid)
            return conn.pid, " ".join(proc.cmdline())
        except psutil.NoSuchProcess:
            continue
    return None


def _is_nova_backend_command(command_line: str) -> bool:
    normalized = command_line.replace("\\", "/").lower()
    backend = str(BACKEND_DIR).replace("\\", "/").lower()
    return "uvicorn" in normalized and "src.brain_server:app" in normalized and backend in normalized


def _command_line_for_pid(pid: int) -> str | None:
    try:
        import psutil

        return " ".join(psutil.Process(pid).cmdline())
    except Exception:
        return None


def _stop_pid(pid: int) -> bool:
    import psutil

    proc = psutil.Process(pid)
    children = proc.children(recursive=True)
    print(f"[Nova] Stopping backend (PID {pid})...")
    try:
        proc.terminate()
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        if not proc.is_running():
            return False
    else:
        for child in children:
            with suppress(psutil.NoSuchProcess):
                child.terminate()
        _, alive = psutil.wait_procs([proc, *children], timeout=8)
        for process in alive:
            with suppress(psutil.NoSuchProcess):
                process.kill()
        return not psutil.wait_procs(alive, timeout=3)[1]

    result = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _cleanup_pid_file() -> None:
    try:
        PID_FILE.unlink()
    except FileNotFoundError:
        pass


def stop_nova() -> int:
    try:
        import psutil
    except ImportError:
        print("[Nova] Cannot verify backend shutdown without psutil.", file=sys.stderr)
        return 1

    try:
        return _stop_and_verify(psutil)
    except (OSError, psutil.Error) as error:
        print(f"[Nova] ERROR: Cannot verify shutdown ({error}).", file=sys.stderr)
        return 1


def _stop_and_verify(psutil) -> int:
    stopped = set()
    pid = _pid_from_file()
    if pid is not None:
        command_line = _command_line_for_pid(pid)
        if command_line is None:
            if psutil.pid_exists(pid):
                print(f"[Nova] Cannot verify process identity (PID {pid}).", file=sys.stderr)
                return 1
            print(f"[Nova] PID file points to a process that is no longer running (PID {pid}).")
        elif _is_nova_backend_command(command_line):
            if not _stop_pid(pid):
                print(f"[Nova] Failed to stop backend (PID {pid}).", file=sys.stderr)
                return 1
            stopped.add(pid)
        else:
            print(f"[Nova] PID file points to a non-Nova process (PID {pid}); leaving it alone.")

    listener = _port_listener()
    if listener is not None:
        listener_pid, command_line = listener
        if not _is_nova_backend_command(command_line):
            print(
                f"[Nova] Port {PORT} is owned by a non-Nova process (PID {listener_pid}); leaving it alone.",
                file=sys.stderr,
            )
            return 1
        if listener_pid in stopped or not _stop_pid(listener_pid):
            print(f"[Nova] Backend listener still present (PID {listener_pid}).", file=sys.stderr)
            return 1
        stopped.add(listener_pid)

    if stopped and (any(psutil.pid_exists(p) for p in stopped) or _port_listener() is not None):
        print("[Nova] Backend shutdown could not be verified.", file=sys.stderr)
        return 1
    _cleanup_pid_file()
    if stopped:
        print("[Nova] Backend stopped.")
    else:
        print("[Nova] Backend was not running.")
    return 0


if __name__ == "__main__":
    sys.exit(stop_nova())
