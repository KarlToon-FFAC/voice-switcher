"""Windows CI smoke test; no real device changes."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


@unittest.skipUnless(sys.platform == "win32", "Windows-only dependencies")
class WindowsSmoke(unittest.TestCase):
    def test_imports_and_tray_image(self):
        from voice_switcher.app import tray_image
        from voice_switcher.audio import WindowsAudio
        from voice_switcher.capture import IAudioCaptureClient
        from voice_switcher.windows import startup_command
        self.assertEqual(tray_image().size, (128, 128))
        self.assertNotEqual(tray_image("#1267D5").tobytes(), tray_image("#15966B").tobytes())
        self.assertTrue(callable(WindowsAudio().devices))
        self.assertTrue(IAudioCaptureClient._iid_)
        self.assertIn("--background", startup_command())

    def test_mini_window_and_meter(self):
        import tkinter as tk
        from voice_switcher import app
        from voice_switcher.core import Device, Profile, Settings, save_settings
        from test_core import FakeAudio
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "settings.json"
                profile = Profile("桌面", Device("s1", "Speakers"), Device("m1", "Mic"), "#15966B")
                alternate = Profile("耳机", Device("s2", "Headset"), Device("m2", "Mic"), "#1267D5")
                save_settings(path, Settings([profile, alternate]))
                with patch.object(app, "WindowsAudio", return_value=FakeAudio()), \
                     patch.object(app, "Hotkey"), patch.object(app.pystray, "Icon"), \
                     patch.object(app, "autostart_enabled", return_value=False):
                    instance = MagicMock()
                    instance.requested.return_value = False
                    ui = app.App(root, path, instance)
                    self.assertTrue(root.overrideredirect())
                    self.assertEqual(ui.active, profile)
                    self.assertEqual(ui.tray_color, profile.color)
                    self.assertLess(root.winfo_reqheight(), 250)
                    # Selection from an already visible popup should stay visible.
                    root.deiconify()
                    ui.visible = True
                    ui.apply(alternate)
                    self.assertTrue(ui.visible)
                    self.assertEqual(root.state(), "normal")
                    self.assertEqual(ui.active, alternate)
                    self.assertEqual(ui.tray_color, alternate.color)
                    # Switching via a tray item must not open a hidden popup.
                    ui.hide()
                    ui.apply(profile)
                    self.assertFalse(ui.visible)
                    self.assertEqual(root.state(), "withdrawn")
                    self.assertEqual(ui.active, profile)
                    import threading
                    ui.mic = (1, threading.Event())
                    ui.handle_mic((1, "ready", None))
                    ui.handle_mic((1, "level", .5))
                    self.assertGreater(ui.levels[-1], 0)
                    ui.hide()
                    self.assertTrue(ui.mic[1].is_set())
                    self.assertEqual(ui.levels[-1], 0)
                    ui.quit()
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass
