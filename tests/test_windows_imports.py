"""Windows CI smoke test without changing any audio or registry settings."""
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows-only dependencies")
class WindowsSmoke(unittest.TestCase):
    def test_imports_and_tray_image(self):
        from voice_switcher.app import tray_image
        from voice_switcher.audio import WindowsAudio
        import sounddevice
        from voice_switcher.windows import startup_command
        self.assertEqual(tray_image().size, (128, 128))
        self.assertTrue(callable(WindowsAudio().devices))
        self.assertIn("--background", startup_command())


if __name__ == "__main__":
    unittest.main()
