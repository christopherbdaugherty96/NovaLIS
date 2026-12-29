import ctypes
import runpy
import sys
from types import SimpleNamespace

import pytest
from src.actions.action_request import ActionRequest
from src.executors.volume_executor import VolumeExecutor
from src.system_control import endpoint_volume as audio


class Fake:
    def __init__(self):
        self.ids = iter(["A", "A"] * 12)
        self.state = (0.5, False)
        self.calls = []

    def open(self):
        return "A"

    def default(self):
        return None, next(self.ids)

    def read(self):
        return self.state

    def write(self, scalar, mute):
        self.calls.append((scalar, mute))
        self.state = (scalar, self.state[1]) if mute is None else (self.state[0], mute)


@pytest.mark.parametrize(
    "action,level,target",
    [
        ("mute", None, (0.5, True)),
        ("set", 0, (0, False)),
        ("set", 100, (1, False)),
    ],
)
def test_desired_state_and_restore(action, level, target):
    e = Fake()
    original = e.state
    assert audio.apply(e, action, level) == "changed"
    assert e.state == target
    assert audio.apply(e, action, level) == "unchanged"
    assert len(e.calls) == 1
    restore = ("unmute", None) if action == "mute" else ("set", 50)
    assert audio.apply(e, *restore) == "changed"
    assert audio.apply(e, *restore) == "unchanged"
    assert e.state == original and len(e.calls) == 2


@pytest.mark.parametrize(
    "value,action,target", [(0.99, "up", 1), (0.01, "down", 0), (0.5, "up", 0.54)]
)
def test_relative_preserves_mute(value, action, target):
    e = Fake()
    e.state = value, True
    assert audio.apply(e, action, None) == "changed"
    assert e.state == (target, True)


@pytest.mark.parametrize("state", [(float("nan"), False), (-1, True), (1.1, True), (0.5, None)])
def test_unknown(state):
    e = Fake()
    e.state = state
    assert audio.apply(e, "mute", None) == "unavailable"
    assert not e.calls


@pytest.mark.parametrize("ids,count", [(["B"], 0), (["A", "B"], 1)])
def test_replacement(ids, count):
    e = Fake()
    e.ids = iter(ids)
    assert audio.apply(e, "mute", None) == ("uncertain" if count else "unavailable")
    assert len(e.calls) == count


@pytest.mark.parametrize("raises", [True, False])
def test_write_failure_or_mismatch_no_retry(raises):
    e = Fake()

    def write(*args):
        e.calls.append(args)
        if raises:
            raise OSError

    e.write = write
    assert audio.apply(e, "mute", None) == "uncertain"
    assert len(e.calls) == 1


def test_receipt(monkeypatch):
    monkeypatch.setenv("NOVA_CORE_AUDIO", "1")
    monkeypatch.setattr("platform.system", lambda: "Windows")
    monkeypatch.setattr(audio, "request", lambda *args: "unchanged")
    result = VolumeExecutor().execute(ActionRequest(capability_id=19, params={"action": "mute"}))
    assert result.success and result.data["os_state_verified"]
    assert not result.data["effect_verified"] and result.authority_class == "reversible_local"


def test_apartment(monkeypatch):
    monkeypatch.setattr(audio, "_binding", None)
    events = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "comtypes", None)
    assert audio.request("up", None) == "unavailable"
    monkeypatch.setitem(
        sys.modules,
        "comtypes",
        SimpleNamespace(
            CoInitialize=lambda: events.append("init"), CoUninitialize=lambda: events.append("exit")
        ),
    )
    monkeypatch.setattr(audio, "_transaction", lambda *args: "uncertain")
    assert audio.request("up", None) == "uncertain"
    assert events == ["init", "exit"]


def test_sdk_layout_without_com(monkeypatch):
    from pathlib import Path

    fake = SimpleNamespace(
        GUID=ctypes.c_wchar_p,
        HRESULT=ctypes.c_int32,
        STDMETHOD=lambda result, name, args: (name, args),
        CLSCTX_INPROC_SERVER=1,
        CoCreateInstance=None,
        IUnknown=ctypes.Structure,
    )
    monkeypatch.setitem(sys.modules, "comtypes", fake)
    mod = runpy.run_path(str(Path(audio.__file__).with_name("_endpoint_com.py")))
    for name, count in [("IMMDeviceEnumerator", 5), ("IMMDevice", 4), ("IAudioEndpointVolume", 18)]:
        assert len(mod[name]._methods_) == count
    # Exercise the SDK void** activation boundary with inert ctypes storage.
    volume = mod["IAudioEndpointVolume"]
    storage = ctypes.c_uint64()
    activations = []

    class Device:
        def Activate(self, iid, context, params, out):
            activations.append((iid._obj.value, context, params))
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(storage)

    bound = object.__new__(mod["Endpoint"])
    bound.default = lambda: (Device(), "A")
    assert bound.open() == "A"
    assert activations == [("{5CDF2C82-841E-4546-9722-0CF74078229A}", 1, None)]
    assert ctypes.cast(bound.volume, ctypes.c_void_p).value == ctypes.addressof(storage)
    assert isinstance(bound.volume, ctypes.POINTER(volume))
    methods = mod["IAudioEndpointVolume"]._methods_
    assert [methods[i][0] for i in (4, 6, 11, 12)] == [
        "SetMasterVolumeLevelScalar",
        "GetMasterVolumeLevelScalar",
        "SetMute",
        "GetMute",
    ]
    assert methods[6][1] == [ctypes.POINTER(ctypes.c_float)]

    calls = []

    class MockVolume:
        def GetMasterVolumeLevelScalar(self, ptr):
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_float))[0] = 0.5

        def GetMute(self, ptr):
            ctypes.cast(ptr, ctypes.POINTER(ctypes.wintypes.BOOL))[0] = 0

        def SetMasterVolumeLevelScalar(self, value, context):
            calls.append(("scalar", value, context))

        def SetMute(self, value, context):
            calls.append(("mute", value, context))

    endpoint = object.__new__(mod["Endpoint"])
    endpoint.volume = MockVolume()
    assert endpoint.read() == (0.5, False)
    endpoint.write(0.0, None)
    endpoint.write(None, True)
    assert calls == [("scalar", 0.0, None), ("mute", 1, None)]


def test_trial_denies_opted_in_mute(monkeypatch):
    from src.governor.governor_mediator import Clarification, GovernorMediator

    monkeypatch.setenv("NOVA_RUNTIME_PROFILE", "trial")
    monkeypatch.setenv("NOVA_CORE_AUDIO", "1")
    monkeypatch.setattr("platform.system", lambda: "Windows")
    result = GovernorMediator.parse_governed_invocation("mute volume")
    assert isinstance(result, Clarification) and result.capability_id == 19
    assert "trial" in result.message


def test_no_keyboard_fallback(monkeypatch):
    from src.system_control.system_control_executor import SystemControlExecutor

    monkeypatch.setenv("NOVA_CORE_AUDIO", "1")
    monkeypatch.setattr("platform.system", lambda: "Windows")
    monkeypatch.setattr(audio, "request", lambda *args: "unavailable")
    controller = SystemControlExecutor()
    monkeypatch.setattr(
        controller, "_send_windows_volume_key", lambda *a, **kw: pytest.fail("key fallback")
    )
    assert not controller.set_volume("set", 50)


def test_worker_requires_priming_and_refuses_overlap(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    events = []
    entered, release = threading.Event(), threading.Event()
    fake = SimpleNamespace(
        CoInitialize=lambda: events.append(("init", threading.get_ident())),
        CoUninitialize=lambda: events.append(("exit", threading.get_ident())),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "comtypes", fake)
    monkeypatch.setattr(audio, "_binding", None)

    def transaction(*args):
        entered.set()
        assert release.wait(3)
        return "changed"

    monkeypatch.setattr(audio, "_transaction", transaction)
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(audio.request, "up", None).result() == "unavailable"
        assert not events and audio._binding is None
        audio.prepare()
        work = pool.submit(audio.request, "up", None)
        try:
            assert entered.wait(2)
            assert audio.request("down", None) == "unavailable"
        finally:
            release.set()
        assert work.result() == "changed"
    assert events == [("init", events[0][1]), ("exit", events[0][1])]
    assert events[0][1] != threading.get_ident()


def test_failed_apartment_init_never_uninitializes(monkeypatch):
    def fail():
        raise OSError

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(audio, "_binding", SimpleNamespace(CoInitialize=fail))
    assert audio.request("mute", None) == "unavailable"
    assert not audio._lock.locked()
