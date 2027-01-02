"""End-to-end API integration tests for frontend-backend communication.

Uses temporary storage and mocked worker execution so every test runs on CPU
without FFmpeg, FFprobe, COLMAP, Open3D, or a CUDA GPU.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

from app import main

from .conftest import JOB_ID

HEX_32 = re.compile(r"^[a-f0-9]{32}$")
VALID_VIDEO = {"duration_seconds": 45.0, "width": 1280, "height": 720, "fps": 30.0}
EXPECTED_JOB_KEYS = {
    "job_id",
    "status",
    "progress",
    "stage",
    "message",
    "created_at",
    "filename",
    "file_size_bytes",
    "video",
    "frames",
    "artifacts",
    "error",
}


def _assert_error_detail(response, expected_status: int) -> str:
    assert response.status_code == expected_status
    payload = response.json()
    assert set(payload.keys()) == {"detail"}
    assert isinstance(payload["detail"], str) and payload["detail"].strip()
    return payload["detail"]


def test_health_route_schema_and_tool_availability(client, monkeypatch):
    availability = {"colmap": None, "ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe"}
    monkeypatch.setattr(main.shutil, "which", lambda name: availability.get(name))

    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {
        "status",
        "engine",
        "colmap_available",
        "ffmpeg_available",
        "ffprobe_available",
    }
    assert body["status"] == "ok"
    assert isinstance(body["engine"], str) and body["engine"]
    assert body["colmap_available"] is False
    assert body["ffmpeg_available"] is True
    assert body["ffprobe_available"] is True


def test_cors_headers_allow_frontend_requests(client):
    response = client.options(
        "/api/jobs",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "POST" in response.headers["access-control-allow-methods"]


def test_full_job_lifecycle_from_upload_to_artifacts(client, data_dir, monkeypatch):
    monkeypatch.setattr(main, "probe_video", lambda path: VALID_VIDEO)

    def fake_worker(job_id: str, input_path: Path, folder: Path, writer) -> None:
        frames_dir = folder / "frames"
        frames_dir.mkdir(exist_ok=True)
        (frames_dir / "frame_00001.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        writer(
            job_id,
            {
                "job_id": job_id,
                "status": "processing",
                "progress": 40,
                "stage": "Extracting frames",
                "message": "Frames extracted.",
                "created_at": "2027-01-02T00:00:00+00:00",
                "filename": input_path.name,
                "file_size_bytes": input_path.stat().st_size,
                "video": VALID_VIDEO,
                "frames": ["frame_00001.jpg"],
                "artifacts": {},
                "error": None,
            },
        )

    monkeypatch.setattr(main, "run_reconstruction", fake_worker)
    monkeypatch.setattr(
        main.executor,
        "submit",
        lambda fn, *args: fn(*args),
    )

    create_resp = client.post(
        "/api/jobs",
        files={"video": ("walkthrough.mp4", b"fake-mp4-bytes", "video/mp4")},
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert set(created.keys()) == {"job_id", "status", "message"}
    assert HEX_32.match(created["job_id"])
    assert created["status"] == "queued"
    assert isinstance(created["message"], str) and created["message"]

    job_id = created["job_id"]
    status_resp = client.get(f"/api/jobs/{job_id}")
    assert status_resp.status_code == 200
    job = status_resp.json()
    assert set(job.keys()) == EXPECTED_JOB_KEYS
    assert job["job_id"] == job_id
    assert job["status"] == "processing"
    assert job["frames"] == ["frame_00001.jpg"]
    assert job["video"] == VALID_VIDEO
    assert datetime.fromisoformat(job["created_at"]).tzinfo is not None

    frame_resp = client.get(f"/api/jobs/{job_id}/frames/frame_00001.jpg")
    assert frame_resp.status_code == 200
    assert frame_resp.headers["content-type"] == "image/jpeg"
    assert frame_resp.content == b"\xff\xd8\xff\xe0fake-jpeg"

    # Model is not ready while processing.
    _assert_error_detail(client.get(f"/api/jobs/{job_id}/model"), 409)

    # Transition to completed with model artifact on disk.
    folder = data_dir / job_id
    artifacts_dir = folder / "artifacts"
    artifacts_dir.mkdir()
    (artifacts_dir / "reconstruction.glb").write_bytes(b"glTF-binary-payload")
    job["status"] = "completed"
    job["progress"] = 100
    job["artifacts"] = {"model": "artifacts/reconstruction.glb"}
    main.write_job(job_id, job)

    done_resp = client.get(f"/api/jobs/{job_id}")
    assert done_resp.status_code == 200
    assert done_resp.json()["status"] == "completed"
    assert done_resp.json()["artifacts"] == {"model": "artifacts/reconstruction.glb"}

    model_resp = client.get(f"/api/jobs/{job_id}/model")
    assert model_resp.status_code == 200
    assert model_resp.headers["content-type"] == "model/gltf-binary"
    assert 'filename="visor-reconstruction.glb"' in model_resp.headers["content-disposition"]
    assert model_resp.content == b"glTF-binary-payload"


def test_failed_worker_exposes_error_and_blocks_model_download(client, monkeypatch):
    monkeypatch.setattr(main, "probe_video", lambda path: VALID_VIDEO)

    def failing_worker(job_id: str, input_path: Path, folder: Path, writer) -> None:
        writer(
            job_id,
            {
                "job_id": job_id,
                "status": "failed",
                "progress": 10,
                "stage": "Failed",
                "message": "Reconstruction failed.",
                "created_at": "2027-01-02T00:00:00+00:00",
                "filename": input_path.name,
                "file_size_bytes": input_path.stat().st_size,
                "video": VALID_VIDEO,
                "frames": [],
                "artifacts": {},
                "error": "Mocked worker failure",
            },
        )

    monkeypatch.setattr(main, "run_reconstruction", failing_worker)
    monkeypatch.setattr(main.executor, "submit", lambda fn, *args: fn(*args))

    create_resp = client.post(
        "/api/jobs",
        files={"video": ("room.mp4", b"fake-mp4-bytes", "video/mp4")},
    )
    assert create_resp.status_code == 200
    job_id = create_resp.json()["job_id"]

    status_resp = client.get(f"/api/jobs/{job_id}")
    assert status_resp.status_code == 200
    job = status_resp.json()
    assert set(job.keys()) == EXPECTED_JOB_KEYS
    assert job["status"] == "failed"
    assert job["error"] == "Mocked worker failure"
    assert job["artifacts"] == {}

    _assert_error_detail(client.get(f"/api/jobs/{job_id}/model"), 409)


def test_malformed_uploads_return_errors_and_leave_no_temp_folders(client, data_dir, queued, monkeypatch):
    # Wrong multipart field name
    assert client.post("/api/jobs", files={"file": ("clip.mp4", b"data", "video/mp4")}).status_code == 422

    # Unsupported extension
    _assert_error_detail(
        client.post("/api/jobs", files={"video": ("clip.avi", b"data", "video/x-msvideo")}),
        415,
    )

    # Empty upload
    _assert_error_detail(
        client.post("/api/jobs", files={"video": ("clip.mp4", b"", "video/mp4")}),
        400,
    )

    # Oversized upload
    monkeypatch.setattr(main, "MAX_BYTES", 8)
    _assert_error_detail(
        client.post("/api/jobs", files={"video": ("clip.mp4", b"0123456789", "video/mp4")}),
        413,
    )

    # Unreadable video content
    def unreadable(path: Path):
        raise ValueError("The uploaded file is not a readable video.")

    monkeypatch.setattr(main, "MAX_BYTES", 250 * 1024 * 1024)
    monkeypatch.setattr(main, "probe_video", unreadable)
    _assert_error_detail(
        client.post("/api/jobs", files={"video": ("corrupt.mp4", b"not-a-video", "video/mp4")}),
        422,
    )

    assert queued == []
    assert list(data_dir.iterdir()) == []


def test_ffprobe_unavailable_returns_503_with_error_schema(client, data_dir, queued, monkeypatch):
    def missing_ffprobe(path: Path):
        raise FileNotFoundError("ffprobe not found")

    monkeypatch.setattr(main, "probe_video", missing_ffprobe)
    detail = _assert_error_detail(
        client.post("/api/jobs", files={"video": ("clip.mp4", b"bytes", "video/mp4")}),
        503,
    )
    assert "FFprobe" in detail
    assert queued == []
    assert list(data_dir.iterdir()) == []


def test_missing_jobs_and_unavailable_artifacts_return_expected_errors(client, make_job):
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}"), 404)
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}/frames/frame_00001.jpg"), 404)
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}/model"), 404)

    # Existing completed job whose frame and model files are missing on disk
    make_job(status="completed", artifacts={"model": "artifacts/reconstruction.glb"})
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}/frames/missing.jpg"), 404)
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}/frames/not-an-image.txt"), 400)
    _assert_error_detail(client.get(f"/api/jobs/{JOB_ID}/model"), 404)
