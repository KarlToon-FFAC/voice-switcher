import tempfile
import unittest
from pathlib import Path

from voice_switcher.core import (Device, Profile, ROLES, Settings, SwitchError,
                                 load_settings, parse_hotkey, save_settings, switch_profile)


class FakeAudio:
    def __init__(self):
        self.ids = {0: [Device("s1", "Speakers"), Device("s2", "Headset")],
                    1: [Device("m1", "Webcam"), Device("m2", "Mic")]}
        self.state = {(f, r): self.ids[f][0].id for f in (0, 1) for r in ROLES}
        self.calls = []
        self.fail = None
        self.ignore = None

    def devices(self, flow):
        return self.ids[flow]

    def default(self, flow, role):
        return self.state[flow, role]

    def set_default(self, device_id, role):
        self.calls.append((device_id, role))
        if (device_id, role) == self.fail:
            raise OSError("simulated error")
        if (device_id, role) != self.ignore:
            flow = 0 if device_id.startswith("s") else 1
            self.state[flow, role] = device_id


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.audio = FakeAudio()
        self.profile = Profile("会议", self.audio.ids[0][1], self.audio.ids[1][1])

    def test_switch_all_roles(self):
        switch_profile(self.audio, self.profile)
        self.assertEqual(self.audio.state, {(f, r): "s2" if f == 0 else "m2"
                                           for f in (0, 1) for r in ROLES})
        self.assertEqual(len(self.audio.calls), 6)
        switch_profile(self.audio, self.profile)
        self.assertEqual(len(self.audio.calls), 6)

    def test_disconnected_mic_no_changes(self):
        self.audio.ids[1].pop()
        with self.assertRaisesRegex(SwitchError, "未连接"):
            switch_profile(self.audio, self.profile)
        self.assertEqual(self.audio.calls, [])

    def test_wrong_device_direction(self):
        p = Profile("wrong", self.audio.ids[1][1], self.audio.ids[0][1])
        with self.assertRaises(SwitchError):
            switch_profile(self.audio, p)
        self.assertEqual(self.audio.calls, [])

    def test_partial_failure_restores(self):
        original = self.audio.state.copy()
        self.audio.fail = ("m2", 1)
        with self.assertRaisesRegex(SwitchError, "已恢复"):
            switch_profile(self.audio, self.profile)
        self.assertEqual(original, self.audio.state)

    def test_verification_detects_silent_failure(self):
        original = self.audio.state.copy()
        self.audio.ignore = ("s2", 1)
        with self.assertRaisesRegex(SwitchError, "验证失败"):
            switch_profile(self.audio, self.profile)
        self.assertEqual(original, self.audio.state)

    def test_missing_current_default_never_changes(self):
        self.audio.state[1, 2] = ""
        with self.assertRaisesRegex(SwitchError, "未执行切换"):
            switch_profile(self.audio, self.profile)
        self.assertFalse(self.audio.calls)

    def test_roundtrip_unicode_and_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "settings.json"
            self.assertEqual(load_settings(path), Settings([]))
            settings = Settings([self.profile], "Ctrl+Alt+3")
            save_settings(path, settings)
            self.assertEqual(load_settings(path), settings)

    def test_corrupt_config_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text("broken")
            with self.assertRaises(ValueError):
                load_settings(path)
            self.assertEqual(path.read_text(), "broken")

    def test_hotkey(self):
        self.assertEqual(parse_hotkey("Ctrl+Alt+V"), (0x4003, 86))
        self.assertEqual(parse_hotkey("Ctrl+Shift+F9"), (0x4006, 0x78))
        for value in ("V", "Shift+V", "Ctrl+Ctrl+V", "Ctrl+F12", "Ctrl+???"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_hotkey(value)


if __name__ == "__main__":
    unittest.main()
