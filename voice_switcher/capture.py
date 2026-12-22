"""Native shared-mode WASAPI capture, on a dedicated COM worker thread.

Open the selected endpoint by its immutable MMDevice ID. Drain short packets
and report only a numeric peak; no audio is stored or played back.
"""
import ctypes as ct
from ctypes import wintypes as wt
import comtypes
from comtypes import COMMETHOD, GUID, IUnknown
from pycaw.api.audioclient import IAudioClient
from pycaw.utils import AudioUtilities
from .audio_test import pcm_peak

UINT32 = ct.c_uint32
UINT64 = ct.c_uint64


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _methods_ = (
        COMMETHOD([], ct.HRESULT, "GetBuffer",
                  (["out"], ct.POINTER(ct.c_void_p), "data"),
                  (["out"], ct.POINTER(UINT32), "frames"),
                  (["out"], ct.POINTER(wt.DWORD), "flags"),
                  (["out"], ct.POINTER(UINT64), "device_position"),
                  (["out"], ct.POINTER(UINT64), "qpc_position")),
        COMMETHOD([], ct.HRESULT, "ReleaseBuffer", (["in"], UINT32, "frames")),
        COMMETHOD([], ct.HRESULT, "GetNextPacketSize", (["out"], ct.POINTER(UINT32), "frames")),
    )


def _capture(stop, report):
    device = client = unknown = capture = fmt = None
    started = False
    try:
        device = AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(1, 1)
        unknown = device.Activate(IAudioClient._iid_, comtypes.CLSCTX_ALL, None)
        client = unknown.QueryInterface(IAudioClient)
        fmt = client.GetMixFormat()
        bits = int(fmt.contents.wBitsPerSample)
        tag = int(fmt.contents.wFormatTag)
        block = int(fmt.contents.nBlockAlign)
        if tag == 0xFFFE and fmt.contents.cbSize >= 22:
            # WAVEFORMATEXTENSIBLE.SubFormat GUID begins at byte 24 (packed ABI).
            tag = int.from_bytes(ct.string_at(ct.addressof(fmt.contents) + 24, 4), "little")
        if (tag, bits) not in {(1, 8), (1, 16), (1, 24), (1, 32), (3, 32)} or block <= 0:
            raise RuntimeError(f"不支持的麦克风采样格式：{tag}/{bits}")
        client.Initialize(0, 0, 1_000_000, 0, fmt, None)  # shared, 100 ms
        capture = client.GetService(IAudioCaptureClient._iid_).QueryInterface(IAudioCaptureClient)
        if stop.is_set():
            return
        client.Start()
        started = True
        report("ready", None)
        while not stop.wait(0.035):
            peak = 0.0
            # Bound backlog to prevent a busy driver from starving cancellation.
            for _ in range(32):
                if stop.is_set() or not capture.GetNextPacketSize():
                    break
                data, frames, flags, _, _ = capture.GetBuffer()
                try:
                    if frames and data and not flags & 2:  # AUDCLNT_BUFFERFLAGS_SILENT
                        peak = max(peak, pcm_peak(ct.string_at(data, frames * block), bits, tag == 3))
                finally:
                    capture.ReleaseBuffer(frames)
            report("level", peak)
    finally:
        if started:
            try:
                client.Stop()
            except Exception:
                pass
        if fmt:
            free = ct.windll.ole32.CoTaskMemFree
            free.argtypes = [ct.c_void_p]
            free.restype = None
            free(ct.cast(fmt, ct.c_void_p))
        # Release COM references in their owning apartment.
        capture = client = unknown = device = None


def monitor(stop, report):
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    try:
        _capture(stop, report)
    finally:
        comtypes.CoUninitialize()
