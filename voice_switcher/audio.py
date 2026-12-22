"""Windows Core Audio adapter. All methods run on the Tk main thread."""
from pycaw.utils import AudioUtilities
from pycaw.constants import ERole

from .core import Device


class WindowsAudio:
    def devices(self, flow: int) -> list[Device]:
        devices = AudioUtilities.GetAllDevices(data_flow=flow, device_state=1)
        return sorted(
            [Device(d.id, d.FriendlyName or d.id) for d in devices],
            key=lambda d: (d.name.casefold(), d.id),
        )

    def default(self, flow: int, role: int) -> str:
        return AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(
            flow, role
        ).GetId()

    def set_default(self, device_id: str, role: int) -> None:
        AudioUtilities.SetDefaultDevice(device_id, [ERole(role)])
