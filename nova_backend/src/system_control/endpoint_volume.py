"""Opt-in Windows endpoint state checks. No keyboard fallback or automatic rollback."""

import sys
import threading

EPSILON = 0.00001


def apply(endpoint, action, level):
    identity = endpoint.open()
    scalar, muted = endpoint.read()
    if not identity or not 0 <= scalar <= 1 or type(muted) is not bool:
        return "unavailable"
    target, silence = scalar, muted
    if action == "set" and type(level) is int and 0 <= level <= 100:
        target = level / 100
    elif action in ("up", "down"):
        target = min(1.0, max(0.0, scalar + (0.04 if action == "up" else -0.04)))
    elif action in ("mute", "unmute"):
        silence = action == "mute"
    else:
        return "unavailable"
    if endpoint.default()[1] != identity or endpoint.read() != (scalar, muted):
        return "unavailable"
    tolerance = 0.0 if target in (0, 1) else EPSILON
    change = silence != muted or abs(target - scalar) > tolerance
    try:
        if change:
            if silence != muted:
                endpoint.write(None, silence)
            else:
                endpoint.write(target, None)
        actual, flag = endpoint.read()
        if (
            endpoint.default()[1] == identity
            and 0 <= actual <= 1
            and abs(actual - target) <= tolerance
            and flag is silence
        ):
            return "changed" if change else "unchanged"
    except Exception:
        pass
    return "uncertain" if change else "unavailable"


def _transaction(action, level):
    # Drop all interface references, including exception frames, before apartment teardown.
    try:
        from ._endpoint_com import Endpoint

        return apply(Endpoint(), action, level)
    except Exception:
        return "unavailable"


_lock = threading.Lock()
_binding = None


def prepare():
    # comtypes initializes the importing thread and registers a process-exit
    # uninitializer. Only the main thread may prime this adapter.
    global _binding
    if sys.platform != "win32" or threading.current_thread() is not threading.main_thread():
        return
    try:
        import comtypes
    except Exception:
        return
    _binding = comtypes


def request(action, level):
    if sys.platform != "win32" or not _lock.acquire(blocking=False):
        return "unavailable"
    try:
        if _binding is None:
            prepare()
        binding = _binding
        if binding is None:
            return "unavailable"
        try:
            binding.CoInitialize()
        except Exception:
            return "unavailable"
        try:
            return _transaction(action, level)
        finally:
            binding.CoUninitialize()
    finally:
        _lock.release()
