"""Regression tests for FFprobe availability and video validation."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, UploadFile

from app import main


class FFprobeAvailabilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_data_dir = main.DATA_DIR
        main.DATA_DIR = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        main.DATA_DIR = self.original_data_dir
        self.temp_dir.cleanup()

    async def test_missing_ffprobe_returns_503_and_removes_job_files(self) -> None:
        upload = UploadFile(filename="sample.mp4", file=io.BytesIO(b"video data"))

        with patch.object(main, "probe_video", side_effect=FileNotFoundError("ffprobe")):
            with self.assertRaises(HTTPException) as raised:
                await main.create_job(upload)

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("FFprobe could not be started", raised.exception.detail)
        self.assertEqual(list(main.DATA_DIR.iterdir()), [])

    async def test_unreadable_video_still_returns_422(self) -> None:
        upload = UploadFile(filename="sample.mp4", file=io.BytesIO(b"not a video"))

        with patch.object(main, "probe_video", side_effect=ValueError("The uploaded file is not a readable video.")):
            with self.assertRaises(HTTPException) as raised:
                await main.create_job(upload)

        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(list(main.DATA_DIR.iterdir()), [])

    async def test_valid_video_is_still_queued(self) -> None:
        upload = UploadFile(filename="sample.mp4", file=io.BytesIO(b"video data"))
        metadata = {
            "duration_seconds": 60.0,
            "width": 1280,
            "height": 720,
            "fps": 30.0,
        }

        with patch.object(main, "probe_video", return_value=metadata), patch.object(main.executor, "submit") as submit:
            response = await main.create_job(upload)

        self.assertEqual(response.status, "queued")
        submit.assert_called_once()

    def test_health_reports_ffprobe_availability(self) -> None:
        def available(command: str) -> str | None:
            return f"/usr/bin/{command}" if command in {"colmap", "ffmpeg"} else None

        with patch.object(main.shutil, "which", side_effect=available):
            result = main.health()

        self.assertIn("ffprobe_available", result)
        self.assertFalse(result["ffprobe_available"])


if __name__ == "__main__":
    unittest.main()
