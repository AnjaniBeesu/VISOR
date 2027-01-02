from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from app.worker import extract_frames


class FrameFilteringTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.frames = Path(tmp.name)

    def filter_frames(self, samples):
        # The worker removes stale JPEGs before invoking FFmpeg.
        def fake_ffmpeg(command, **kwargs):
            self.assertEqual(command[0], "ffmpeg")
            for index, (position, brightness) in enumerate(samples, start=1):
                image = np.full((72, 128), 64 + brightness, dtype=np.uint8)
                x = position * 4
                image[12:60, x:x + 32] = 192 + brightness
                self.assertTrue(cv2.imwrite(command[-1] % index, image))

        with patch("app.worker.run", side_effect=fake_ffmpeg):
            return extract_frames(self.frames.parent / "input.mp4", self.frames)

    def test_brightness_changes_alone_do_not_count_as_new_views(self):
        samples = [(0, 16 if i % 2 else -16) for i in range(20)]

        with self.assertRaisesRegex(RuntimeError, "Too few usable frames"):
            self.filter_frames(samples)
        self.assertEqual(list(self.frames.glob("*.jpg")), [self.frames / "frame_00001.jpg"])

    def test_keep_motion_and_remove_brighter_and_darker_duplicates(self):
        samples = [(i, brightness) for i in range(20) for brightness in (0, 16, -16)]
        expected = [self.frames / f"frame_{3 * i + 1:05d}.jpg" for i in range(20)]

        self.assertEqual(self.filter_frames(samples), expected)
        self.assertEqual(sorted(self.frames.glob("*.jpg")), expected)
