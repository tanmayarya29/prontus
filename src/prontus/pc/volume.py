"""The Windows speaker volume, through Core Audio. Only the methods we call are spelled out; the rest keep their places."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from comtypes import COMMETHOD, GUID, IUnknown

_H = ctypes.HRESULT
_EVENT = ctypes.POINTER(GUID)


def _skip(name: str):
    return COMMETHOD([], _H, name)


class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        _skip("RegisterControlChangeNotify"),
        _skip("UnregisterControlChangeNotify"),
        _skip("GetChannelCount"),
        _skip("SetMasterVolumeLevel"),
        COMMETHOD([], _H, "SetMasterVolumeLevelScalar", (["in"], ctypes.c_float, "level"), (["in"], _EVENT, "context")),
        _skip("GetMasterVolumeLevel"),
        _skip("GetMasterVolumeLevelScalar"),
        _skip("SetChannelVolumeLevel"),
        _skip("SetChannelVolumeLevelScalar"),
        _skip("GetChannelVolumeLevel"),
        _skip("GetChannelVolumeLevelScalar"),
        COMMETHOD([], _H, "SetMute", (["in"], wintypes.BOOL, "mute"), (["in"], _EVENT, "context")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD(
            [],
            _H,
            "Activate",
            (["in"], ctypes.POINTER(GUID), "iid"),
            (["in"], wintypes.DWORD, "context"),
            (["in"], ctypes.c_void_p, "params"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "found"),
        ),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        _skip("EnumAudioEndpoints"),
        COMMETHOD(
            [],
            _H,
            "GetDefaultAudioEndpoint",
            (["in"], ctypes.c_int, "flow"),
            (["in"], ctypes.c_int, "role"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IMMDevice)), "device"),
        ),
    ]


def endpoint():
    import comtypes.client

    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    devices = comtypes.client.CreateObject(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=IMMDeviceEnumerator)
    device = devices.GetDefaultAudioEndpoint(0, 1)
    found = device.Activate(ctypes.byref(IAudioEndpointVolume._iid_), 23, None)
    return found.QueryInterface(IAudioEndpointVolume)
