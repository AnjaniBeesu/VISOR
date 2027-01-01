"""Shared fixtures. No test here starts FFmpeg, FFprobe, COLMAP or Open3D."""

import json
import os
import tempfile
from pathlib import Path

import pytest

# app.main creates its data directory on import, and the default (/data/jobs)
# only exists in the container. Point it at a temporary folder first.
_import_data_dir = tempfile.TemporaryDirectory()
os.environ["VISOR_DATA_DIR"] = _import_data_dir.name

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

JOB_ID = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    """An empty job directory for one test."""
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def queued(monkeypatch) -> list[tuple]:
    """Records queued reconstructions instead of running them."""
    calls: list[tuple] = []
    monkeypatch.setattr(main.executor, "submit", lambda *args: calls.append(args))
    return calls


@pytest.fixture
def client(data_dir, queued) -> TestClient:
    return TestClient(main.app)


@pytest.fixture
def make_job(data_dir):
    """Writes a job folder with the given metadata and returns the folder."""

    def make(**metadata) -> Path:
        folder = data_dir / JOB_ID
        folder.mkdir()
        (folder / "job.json").write_text(json.dumps({"job_id": JOB_ID, "status": "queued", **metadata}))
        return folder

    return make
