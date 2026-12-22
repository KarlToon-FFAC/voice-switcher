import io
import math
import unittest
import wave
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
from array import array

from voice_switcher.audio_test import chime_wave, meter_level, pcm_peak, play_chime


class AudioSignalTest(unittest.TestCase):
    def test_chime_short_audible_not_clipped(self):
        with wave.open(io.BytesIO(chime_wave(8000)), "rb") as source:
            self.assertEqual(source.getnchannels(), 1)
            self.assertEqual(source.getsampwidth(), 2)
            self.assertAlmostEqual(source.getnframes() / source.getframerate(), .58, places=2)
            samples = array("h")
            samples.frombytes(source.readframes(source.getnframes()))
        self.assertEqual(samples[0], 0)
        self.assertGreater(max(samples), 1000)
        self.assertLess(max(samples), 32767)

    def test_peak_pcm(self):
        self.assertEqual(pcm_peak(array("h", [0, 16384, -100]).tobytes(), 16), .5)
        self.assertEqual(pcm_peak(array("i", [-2147483648]).tobytes(), 32), 1.0)
        self.assertEqual(pcm_peak(bytes([128, 0]), 8), 1)
        self.assertEqual(pcm_peak(bytes([0, 0, 0x80]), 24), 1)
        self.assertEqual(pcm_peak(b"", 16), 0)

    def test_float_and_meter(self):
        self.assertAlmostEqual(pcm_peak(array("f", [0, -.5, float("nan")]).tobytes(), 32, True), .5)
        self.assertEqual(meter_level(0), 0)
        self.assertEqual(meter_level(1), 1)
        self.assertEqual(meter_level(float("nan")), 0)
        self.assertGreater(meter_level(.1), meter_level(.01))

    def test_playback_compatible_with_python312(self):
        # Deliberately lacks SND_SYNC, matching Python 3.12 winsound.
        fake = SimpleNamespace(SND_MEMORY=4, SND_NODEFAULT=2, PlaySound=Mock())
        with patch.dict(sys.modules, {"winsound": fake}):
            play_chime()
        sound, flags = fake.PlaySound.call_args.args
        self.assertEqual(flags, 6)
        self.assertEqual(sound[:4], b"RIFF")
