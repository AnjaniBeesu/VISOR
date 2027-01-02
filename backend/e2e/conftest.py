"""End-to-end tests: a real video through the real API, with a fake COLMAP.

See docs/END_TO_END_TESTS.md for what this does and does not prove.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_import_data_dir = tempfile.TemporaryDirectory()
os.environ.setdefault("VISOR_DATA_DIR", _import_data_dir.name)

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

FAKE_COLMAP = Path(__file__).with_name("fake_colmap.py")


def make_video(path: Path, seconds: int = 31, size: str = "1280x720", rate: int = 15) -> Path:
    """A scrolling FFmpeg test pattern: generated here, so free of licensing concerns."""
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}",
         "-vf", "scroll=horizontal=0.004", "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


@pytest.fixture(scope="session", autouse=True)
def require_ffmpeg():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.fail("The end-to-end tests need FFmpeg and FFprobe on PATH.")


@pytest.fixture(scope="session")
def video(tmp_path_factory) -> Path:
    return make_video(tmp_path_factory.mktemp("video") / "clip.mp4")


@pytest.fixture
def fake_colmap(tmp_path, monkeypatch) -> Path:
    """Puts the fake ``colmap`` first on PATH and returns the log of its calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    program = bin_dir / "colmap"
    program.write_text(f"#!{sys.executable}\n{FAKE_COLMAP.read_text()}")
    program.chmod(0o755)
    log = tmp_path / "colmap.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_COLMAP_LOG", str(log))
    return log


@pytest.fixture
def client(tmp_path, monkeypatch):
    data = tmp_path / "jobs"
    data.mkdir()
    monkeypatch.setattr(main, "DATA_DIR", data)
    with TestClient(main.app) as client:
        yield client
