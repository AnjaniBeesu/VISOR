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

    def write_frame(self, index, position, brightness=0):
        image = np.full((72, 128), 64 + brightness, dtype=np.uint8)
        x = position * 4
        image[12:60, x:x + 32] = 192 + brightness
        path = self.frames / f"frame_{index:05d}.jpg"
        self.assertTrue(cv2.imwrite(str(path), image))
        return path

    def filter_frames(self):
        # Supply JPEGs directly so only the FFmpeg invocation is skipped. The stand-in
        # writes them back, because extract_frames first deletes old frames.
        frames = {path: path.read_bytes() for path in self.frames.glob("*.jpg")}

        def ffmpeg(*args, **kwargs):
            for path, data in frames.items():
                path.write_bytes(data)

        with patch("app.worker.run", side_effect=ffmpeg):
            return extract_frames(self.frames.parent / "input.mp4", self.frames)

    def test_brightness_changes_alone_do_not_count_as_new_views(self):
        for i in range(20):
            self.write_frame(i, 0, 16 if i % 2 else -16)

        with self.assertRaisesRegex(RuntimeError, "Too few usable frames"):
            self.filter_frames()
        self.assertEqual(list(self.frames.glob("*.jpg")), [self.frames / "frame_00000.jpg"])

    def test_keep_motion_and_remove_brighter_and_darker_duplicates(self):
        expected = []
        for i in range(20):
            expected.append(self.write_frame(3 * i, i))
            self.write_frame(3 * i + 1, i, 16)
            self.write_frame(3 * i + 2, i, -16)

        self.assertEqual(self.filter_frames(), expected)
        self.assertEqual(sorted(self.frames.glob("*.jpg")), expected)
