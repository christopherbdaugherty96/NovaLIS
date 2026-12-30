"""Opt-in, single-flight Windows chat. No authority to start or kill Ollama."""
import ctypes
import math
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import psutil

dashboard_only = os.getenv("NOVA_DASHBOARD_ONLY") == "1"
enabled = dashboard_only or os.getenv("NOVA_DAILY_QWEN") == "1"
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
        self.next_sample = 0.0
        self.sock = None
        self.transport = None
        self.identity = None
        self.claimed = False
        self.digest = None
        self.deadline = time.monotonic() + 120

    def claim(self, digest):
        if (self.claimed or digest != DIGEST or self.cancelled.is_set()
                or _halt or time.monotonic() >= self.deadline or not safe(admission=True)):
            raise RuntimeError("Daily local chat unavailable")
        self.claimed = True

    def cancel(self):
        self.cancelled.set()
        sock = self.sock
        if sock is not None:
            try:
                from src.llm.model_network_mediator import interrupt_chat

                interrupt_chat(sock)
            except OSError:
                pass

    def check_runtime(self, *, final=False):
        """Check on the request thread, including while waiting for headers."""
        now = time.monotonic()
        if _halt or now >= self.deadline:
            self.cancel()
        elif final or now >= self.next_sample:
            self.next_sample = now + 0.2
            if not safe(admission=False):
                self.cancel()
        return not self.cancelled.is_set()

    def session(self, session):
        from src.llm.model_network_mediator import owned_chat_session

        return owned_chat_session(self, session)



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
        try:
            yield guard
        finally:
            if guard.transport:
                guard.transport.close()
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
