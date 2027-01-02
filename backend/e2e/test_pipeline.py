"""Upload, processing, job status and artifact retrieval.

Real: the API, FFprobe, FFmpeg, frame filtering and Open3D's GLB export.
Fake: every COLMAP step, including dense reconstruction (see fake_colmap.py).
"""

import json
import struct
import time

import pytest

from .conftest import make_video
from .fake_colmap import sphere

COLMAP_STEPS = [
    "feature_extractor", "sequential_matcher", "mapper", "model_analyzer",
    "image_undistorter", "patch_match_stereo", "stereo_fusion", "poisson_mesher",
]


def upload(client, path):
    with path.open("rb") as video:
        return client.post("/api/jobs", files={"video": (path.name, video, "video/mp4")})


def finished_job(client, job_id, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.2)
    pytest.fail(f"Job {job_id} did not finish in {timeout} seconds.")


def glb_json(content):
    magic, version, length = struct.unpack_from("<4sII", content)
    assert (magic, version, length) == (b"glTF", 2, len(content))
    size = struct.unpack_from("<I", content, 12)[0]
    return json.loads(content[20:20 + size])


def test_a_video_goes_from_upload_to_a_glb(client, video, fake_colmap):
    response = upload(client, video)
    assert response.status_code == 200, response.text
    job = finished_job(client, response.json()["job_id"])

    assert job["status"] == "completed", job["error"]
    assert job["progress"] == 100
    assert job["video"] == {"duration_seconds": 31.0, "width": 1280, "height": 720, "fps": 15.0}
    assert fake_colmap.read_text().split() == COLMAP_STEPS

    # Two frames are extracted per second of video.
    assert 20 <= len(job["frames"]) <= 62
    frame = client.get(f"/api/jobs/{job['job_id']}/frames/{job['frames'][0]}")
    assert frame.status_code == 200
    assert frame.content.startswith(b"\xff\xd8\xff")

    vertices, faces = sphere()
    stats = job["artifacts"]["stats"]
    assert stats["points"] == len(vertices)
    assert stats["triangles"] == len(faces)

    model = client.get(f"/api/jobs/{job['job_id']}/model")
    assert model.status_code == 200
    assert model.headers["content-type"] == "model/gltf-binary"
    assert glb_json(model.content)["meshes"]


def test_a_failed_dense_step_fails_the_job_without_a_model(client, video, fake_colmap, monkeypatch):
    monkeypatch.setenv("FAKE_COLMAP_FAIL", "patch_match_stereo")

    job = finished_job(client, upload(client, video).json()["job_id"])

    assert job["status"] == "failed"
    assert "requires CUDA" in job["error"]
    assert fake_colmap.read_text().split()[-1] == "patch_match_stereo"
    assert client.get(f"/api/jobs/{job['job_id']}/model").status_code == 409


def test_a_video_that_is_too_short_creates_no_job(client, tmp_path):
    response = upload(client, make_video(tmp_path / "short.mp4", seconds=5))

    assert response.status_code == 422
    assert "between 30 and 120 seconds" in response.json()["detail"]
    assert list((tmp_path / "jobs").iterdir()) == []
