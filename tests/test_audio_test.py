import unittest
from array import array
from voice_switcher.audio_test import convert, tone


class AudioSignalTest(unittest.TestCase):
    def test_tone_is_audible_but_not_clipped(self):
        samples = tone(8000, 2, 0.2)
        self.assertEqual(len(samples), 3200)
        self.assertGreater(max(samples), 1000)
        self.assertLess(max(samples), 32767)
        self.assertEqual(samples[0], 0)
        self.assertEqual(samples[::2], samples[1::2])

    def test_convert_mono_to_stereo_and_resample(self):
        samples = convert(array("h", [0, 1000, 2000]), 1000, 2000, 2)
        self.assertEqual(list(samples), [0, 0, 500, 500, 1000, 1000,
                                         1500, 1500, 2000, 2000, 2000, 2000])
