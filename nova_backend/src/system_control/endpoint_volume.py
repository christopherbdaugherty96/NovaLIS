"""Opt-in Windows endpoint state checks. No keyboard fallback or automatic rollback."""

import sys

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


def request(action, level):
    if sys.platform != "win32":
        return "unavailable"
    try:
        import comtypes

        comtypes.CoInitialize()
    except Exception:
        return "unavailable"
    try:
        return _transaction(action, level)
    finally:
        comtypes.CoUninitialize()
