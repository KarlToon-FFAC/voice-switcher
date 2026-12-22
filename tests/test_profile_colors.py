import json
import tempfile
import unittest
from pathlib import Path
from voice_switcher.core import Device, Profile, Settings, load_settings, save_settings, next_color


class ColorTests(unittest.TestCase):
    def test_legacy_settings_migrate_without_loss(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            raw = {"version": 1, "hotkey": "Ctrl+Alt+V", "profiles": [
                {"name": "会议", "input": {"id": "m", "name": "Mic"}, "output": {"id": "s", "name": "Speakers"}},
                {"name": "游戏", "input": {"id": "m2", "name": "Mic2"}, "output": {"id": "s2", "name": "Headphones"}}]}
            path.write_text(json.dumps(raw), encoding="utf-8")
            config = load_settings(path)
            self.assertNotEqual(config.profiles[0].color, config.profiles[1].color)
            self.assertEqual(config.profiles[1].input.id, "m2")
            save_settings(path, config)
            self.assertEqual(load_settings(path), config)

    def test_distinct_automatic_colors(self):
        profiles = []
        for i in range(20):
            color = next_color(profiles)
            profiles.append(Profile(str(i), Device("s", "out"), Device("m", "in"), color))
        self.assertEqual(len({p.color for p in profiles}), len(profiles))
