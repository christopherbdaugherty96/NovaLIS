"""Opt-in, single-flight Windows chat. No authority to start or kill Ollama."""
import ctypes
import math
import os
import shutil
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import psutil

enabled = os.getenv("NOVA_DAILY_QWEN") == "1"
MODEL = "qwen2.5:1.5b"
URL = "http://127.0.0.1:11434"
DIGEST = "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
OPTIONS = dict(num_ctx=2048, num_predict=128, temperature=0.7, top_k=50,
               repeat_penalty=1.1, stop=["User:", "Human:"])
_lock = threading.Lock()
_local = threading.local()
_active = None
_halt = False


def allowed(profile, label):
    return profile == "general_chat" and str(label).startswith("general_chat:")


def _windows_commit() -> tuple[int | None, int | None]:
    if os.name != "nt":
        return None, None

    class PerformanceInformation(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("CommitTotal", ctypes.c_size_t),
            ("CommitLimit", ctypes.c_size_t),
            ("CommitPeak", ctypes.c_size_t),
            ("PhysicalTotal", ctypes.c_size_t),
            ("PhysicalAvailable", ctypes.c_size_t),
            ("SystemCache", ctypes.c_size_t),
            ("KernelTotal", ctypes.c_size_t),
            ("KernelPaged", ctypes.c_size_t),
            ("KernelNonpaged", ctypes.c_size_t),
            ("PageSize", ctypes.c_size_t),
            ("HandleCount", ctypes.c_ulong),
            ("ProcessCount", ctypes.c_ulong),
            ("ThreadCount", ctypes.c_ulong),
        ]

    info = PerformanceInformation()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        return None, None
    return info.CommitTotal * info.PageSize, info.CommitLimit * info.PageSize


def _sample():
    used, limit = _windows_commit()
    memory = psutil.virtual_memory()
    drive = Path(__file__).drive
    if (len(drive) != 2 or drive[1] != ":" or not drive[0].isascii()
            or not drive[0].isalpha() or ctypes.windll.kernel32.GetDriveTypeW(drive + "/") != 3
            or Path(os.environ["NOVA_RUNTIME_DIR"]).anchor.lower() != Path(__file__).anchor.lower()):
        raise RuntimeError("Daily chat requires the local release volume")
    disk = shutil.disk_usage(drive + "/").free
    return memory.available // 2**20, memory.percent, (limit - used) // 2**20, disk // 2**20


def safe(*, admission):
    try:
        ram, percent, commit, disk = _sample()
        return (all(math.isfinite(x) and x >= 0 for x in (ram, percent, commit, disk))
                and percent <= 95 and ram >= (2048 if admission else 512)
                and commit >= (3072 if admission else 1)
                and disk >= (3072 if admission else 1))
    except Exception:
        return False


class Guard:
    def __init__(self):
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.sock = None
        self.transport = None
        self.identity = None
        self.claimed = False
        self.digest = None
        self.deadline = time.monotonic() + 120

    def claim(self, digest):
        if (self.claimed or digest != DIGEST or self.cancelled.is_set()
                or _halt or not safe(admission=True)):
            raise RuntimeError("Daily local chat unavailable")
        self.claimed = True

    def cancel(self):
        self.cancelled.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def watch(self):
        while not self.done.wait(0.25):
            if _halt or time.monotonic() >= self.deadline or not safe(admission=False):
                self.cancel()
                return

    def session(self, session):
        # Fresh pool per turn. Interrupt only the owned chat connection,
        # including while waiting for response headers.
        from urllib3.connection import HTTPConnection
        from urllib3.connectionpool import HTTPConnectionPool

        guard = self

        # On Windows shutdown alone may not wake Python's timed recv.
        # Reuse the already connected descriptor and poll for cancellation.
        import select

        class InterruptibleSocket(socket.socket):
            def recv_into(self, buffer, *args, **kwargs):
                timeout = self.gettimeout()
                end = min(guard.deadline, time.monotonic() + (timeout or 120))
                while not guard.cancelled.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        raise socket.timeout("Daily chat read timed out")
                    if select.select([self], [], [], min(left, 0.2))[0]:
                        return super().recv_into(buffer, *args, **kwargs)
                raise ConnectionAbortedError("Daily chat cancelled")

        class OwnedConnection(HTTPConnection):
            def _new_conn(self):
                raw = super()._new_conn()
                timeout = raw.gettimeout()
                owned = InterruptibleSocket(raw.family, raw.type, raw.proto, fileno=raw.detach())
                owned.settimeout(timeout)
                return owned

            def connect(self):
                super().connect()
                guard.sock = self.sock
                if guard.cancelled.is_set() or not safe(admission=True):
                    self.close()
                    raise RuntimeError("Daily chat cancelled")

        class OwnedPool(HTTPConnectionPool):
            ConnectionCls = OwnedConnection

        pool = session.get_adapter(URL).poolmanager
        pool.pool_classes_by_scheme = dict(pool.pool_classes_by_scheme, http=OwnedPool)
        self.transport = session
        return session


def current():
    return getattr(_local, "guard", None)


@contextmanager
def turn():
    global _active
    if not _lock.acquire(False):
        raise RuntimeError("Daily chat busy")
    try:
        guard = _active = _local.guard = Guard()
        if _halt or not safe(admission=True):
            raise RuntimeError("Insufficient local resources")
        watcher = threading.Thread(target=guard.watch, daemon=True)
        watcher.start()
        try:
            yield guard
        finally:
            if guard.transport:
                guard.transport.close()
            guard.done.set()
            watcher.join(1)
    finally:
        _active = _local.guard = None
        _lock.release()


def halted():
    return enabled and _halt


def shutdown():
    global _halt
    _halt = True
    guard = _active
    if guard:
        guard.cancel()
