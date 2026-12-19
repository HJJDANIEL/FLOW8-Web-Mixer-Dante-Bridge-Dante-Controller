import tempfile
import unittest
import wave
from pathlib import Path

try:
    import numpy as np
except ImportError:
    raise unittest.SkipTest("NumPy required for offline analog measurements")

if __package__:
    from . import measure_link as link
else:
    import measure_link as link


class LinkCheck(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "test.wav"
        link.generate(self.path, 1)
        with wave.open(str(self.path)) as f:
            self.x = np.frombuffer(f.readframes(link.RATE), dtype="<i2")

    def check(self, lag, gap=False, offset=0):
        y = -np.roll(self.x, lag) // 2
        if gap:
            y[10000:14000] = 0
        with wave.open(str(self.path), "wb") as f:
            f.setparams((2, 2, link.RATE, 0, "NONE", ""))
            f.writeframes(np.column_stack((self.x,y)).astype("<i2").tobytes())
        return link.measure(self.path, 0, 1, offset)

    def test_threshold(self):
        self.assertTrue(self.check(238)["window_check"])
        self.assertFalse(self.check(239)["window_check"])
        result = self.check(240)
        self.assertEqual(result["at_least_5ms"], result["windows"])
        self.assertFalse(result["window_check"])
        self.assertTrue(self.check(241, offset=3)["window_check"])

    def test_gap_and_swapped_inputs(self):
        self.assertGreater(self.check(150, True)["invalid"], 0)
        self.assertFalse(self.check(-150)["window_check"])

    def test_format_and_overwrite(self):
        with self.assertRaises(FileExistsError):
            link.generate(self.path, 1)
        with self.assertRaises(ValueError):
            link.measure(self.path, 0, 1)
