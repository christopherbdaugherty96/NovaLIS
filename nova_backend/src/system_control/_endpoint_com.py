"""Windows only. SDK 10.0.26100.0 endpointvolume.h and mmdeviceapi.h.

STDMETHOD retains explicit pointer arguments. Unused opaque interfaces
and PROPVARIANT are represented by void pointers at the same depth.
"""
from ctypes import POINTER as P
from ctypes import byref, c_float, c_int, c_uint, c_void_p, c_wchar_p, wstring_at
from ctypes.wintypes import BOOL, DWORD

from comtypes import CLSCTX_INPROC_SERVER, GUID, HRESULT, STDMETHOD, CoCreateInstance, IUnknown

ENUMERATOR = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")


class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        STDMETHOD(HRESULT, "RegisterControlChangeNotify", [c_void_p]),
        STDMETHOD(HRESULT, "UnregisterControlChangeNotify", [c_void_p]),
        STDMETHOD(HRESULT, "GetChannelCount", [P(c_uint)]),
        STDMETHOD(HRESULT, "SetMasterVolumeLevel", [c_float, P(GUID)]),
        STDMETHOD(HRESULT, "SetMasterVolumeLevelScalar", [c_float, P(GUID)]),
        STDMETHOD(HRESULT, "GetMasterVolumeLevel", [P(c_float)]),
        STDMETHOD(HRESULT, "GetMasterVolumeLevelScalar", [P(c_float)]),
        STDMETHOD(HRESULT, "SetChannelVolumeLevel", [c_uint, c_float, P(GUID)]),
        STDMETHOD(HRESULT, "SetChannelVolumeLevelScalar", [c_uint, c_float, P(GUID)]),
        STDMETHOD(HRESULT, "GetChannelVolumeLevel", [c_uint, P(c_float)]),
        STDMETHOD(HRESULT, "GetChannelVolumeLevelScalar", [c_uint, P(c_float)]),
        STDMETHOD(HRESULT, "SetMute", [BOOL, P(GUID)]),
        STDMETHOD(HRESULT, "GetMute", [P(BOOL)]),
        STDMETHOD(HRESULT, "GetVolumeStepInfo", [P(c_uint), P(c_uint)]),
        STDMETHOD(HRESULT, "VolumeStepUp", [P(GUID)]),
        STDMETHOD(HRESULT, "VolumeStepDown", [P(GUID)]),
        STDMETHOD(HRESULT, "QueryHardwareSupport", [P(DWORD)]),
        STDMETHOD(HRESULT, "GetVolumeRange", [P(c_float), P(c_float), P(c_float)]),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        STDMETHOD(HRESULT, "Activate", [P(GUID), DWORD, c_void_p, P(c_void_p)]),
        STDMETHOD(HRESULT, "OpenPropertyStore", [DWORD, P(c_void_p)]),
        STDMETHOD(HRESULT, "GetId", [P(c_void_p)]),
        STDMETHOD(HRESULT, "GetState", [P(DWORD)]),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        STDMETHOD(HRESULT, "EnumAudioEndpoints", [c_int, DWORD, P(c_void_p)]),
        STDMETHOD(HRESULT, "GetDefaultAudioEndpoint", [c_int, c_int, P(P(IMMDevice))]),
        STDMETHOD(HRESULT, "GetDevice", [c_wchar_p, P(P(IMMDevice))]),
        STDMETHOD(HRESULT, "RegisterEndpointNotificationCallback", [c_void_p]),
        STDMETHOD(HRESULT, "UnregisterEndpointNotificationCallback", [c_void_p]),
    ]


class Endpoint:
    def __init__(self):
        self.devices = CoCreateInstance(ENUMERATOR, interface=IMMDeviceEnumerator, clsctx=CLSCTX_INPROC_SERVER)

    def default(self):
        import ctypes

        device = P(IMMDevice)()
        self.devices.GetDefaultAudioEndpoint(0, 1, byref(device))  # eRender, eMultimedia
        state = DWORD()
        device.GetState(byref(state))
        if state.value != 1:
            raise ValueError("Inactive endpoint")
        address = c_void_p()
        device.GetId(byref(address))
        if not address.value:
            raise ValueError("Missing endpoint ID")
        try:
            identity = wstring_at(address)
        finally:
            free = ctypes.WinDLL("ole32").CoTaskMemFree
            free.argtypes = [c_void_p]
            free.restype = None
            free(address)
        if not identity:
            raise ValueError("Empty endpoint ID")
        return device, identity

    def open(self):
        import ctypes

        device, identity = self.default()
        address = c_void_p()
        device.Activate(byref(IAudioEndpointVolume._iid_), CLSCTX_INPROC_SERVER, None, byref(address))
        if not address.value:
            raise ValueError("No endpoint volume")
        self.volume = ctypes.cast(address.value, P(IAudioEndpointVolume))
        return identity

    def read(self):
        scalar, mute = c_float(float("nan")), BOOL(-1)
        self.volume.GetMasterVolumeLevelScalar(byref(scalar))
        self.volume.GetMute(byref(mute))
        if mute.value not in (0, 1):
            raise ValueError("Invalid mute")
        return scalar.value, bool(mute.value)

    def write(self, scalar, mute):
        if mute is None:
            self.volume.SetMasterVolumeLevelScalar(scalar, None)
        else:
            self.volume.SetMute(int(mute), None)
