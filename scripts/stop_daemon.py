#!/usr/bin/env python3
"""Stop the Nova backend background process safely.

The Windows ``stop_nova.bat`` wrapper delegates here so stop behavior can
clean stale PID files and fall back to a Nova-owned port listener when the PID
file is missing or stale. Unknown processes on the configured port are left
alone.
"""

from __future__ import annotations

import os
import sys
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


def _matches_admitted_args(args: list[str]) -> bool:
    # Keep the exact command and both literal binds from build_backend_startup_plan.
    return any(args == [
        "-m", "uvicorn", "src.brain_server:app", "--host", host,
        "--port", str(PORT), "--app-dir", str(BACKEND_DIR),
    ] for host in ("127.0.0.1", "::1"))


def _stop_pid(pid: int) -> bool:
    import psutil

    proc = psutil.Process(pid)
    if not _matches_admitted_args(proc.cmdline()[1:]) or proc.username() != psutil.Process().username():
        return False

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.OpenEventW.restype = wintypes.HANDLE
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenEventW(0x0002, False, rf"Local\NovaLIS-stop-{pid}")  # EVENT_MODIFY_STATE
        if not handle:
            return False
        try:
            if not proc.is_running() or not kernel.SetEvent(handle):
                return False
        finally:
            kernel.CloseHandle(handle)
    else:
        import signal
        proc.send_signal(signal.SIGTERM)

    try:
        return proc.wait(timeout=60) in (0, None)
    except psutil.TimeoutExpired:
        return False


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
    except (OSError, RuntimeError, psutil.Error) as error:
        print(f"[Nova] ERROR: Cannot verify shutdown ({error}).", file=sys.stderr)
        return 1


def _stop_and_verify(psutil) -> int:
    stopped = set()
    pid = _pid_from_file()
    if pid is not None:
        listener = _port_listener()
        if listener and listener[0] != pid and psutil.pid_exists(pid):
            print("[Nova] PID and listener disagree.", file=sys.stderr)
            return 1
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
        if stopped or not _stop_pid(listener_pid):
            print(f"[Nova] Backend listener still present (PID {listener_pid}).", file=sys.stderr)
            return 1
        stopped.add(listener_pid)

    if stopped and (any(psutil.pid_exists(p) for p in stopped) or _port_listener() is not None):
        print("[Nova] Backend shutdown could not be verified.", file=sys.stderr)
        return 1
    if _pid_from_file() != pid:
        print("[Nova] PID file changed during shutdown.", file=sys.stderr)
        return 1
    _cleanup_pid_file()
    if stopped:
        print("[Nova] Backend stopped.")
    else:
        print("[Nova] Backend was not running.")
    return 0


if __name__ == "__main__":
    sys.exit(stop_nova())
