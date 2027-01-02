"""API behaviour: creating jobs, reading them and downloading their files."""

import json

import pytest

from app import main

from .conftest import JOB_ID

VIDEO = {"duration_seconds": 60.0, "width": 1280, "height": 720, "fps": 30.0}


def test_upload_saves_the_job_and_queues_it(client, data_dir, queued, monkeypatch):
    monkeypatch.setattr(main, "probe_video", lambda path: VIDEO)
    response = client.post("/api/jobs", files={"video": ("My Room.MOV", b"video data", "video/quicktime")})

    assert response.status_code == 200
    job_id = response.json()["job_id"]
    folder = data_dir / job_id
    assert (folder / "source.mov").read_bytes() == b"video data"
    assert queued == [(main.run_reconstruction, job_id, folder / "source.mov", folder, main.write_job)]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "queued"
    assert job["filename"] == "My Room.MOV"
    assert job["file_size_bytes"] == 10
    assert job["video"] == VIDEO
    assert job["error"] is None


def test_mp4_upload_saves_the_job_and_queues_it(
    client, data_dir, queued, monkeypatch
):
    monkeypatch.setattr(main, "probe_video", lambda path: VIDEO)

    video_content = b"sample mp4 video data"

    response = client.post(
        "/api/jobs",
        files={
            "video": (
                "My Room.mp4",
                video_content,
                "video/mp4",
            )
        },
    )

    assert response.status_code == 200

    job_id = response.json()["job_id"]
    folder = data_dir / job_id

    assert (folder / "source.mp4").read_bytes() == video_content

    assert queued == [
        (
            main.run_reconstruction,
            job_id,
            folder / "source.mp4",
            folder,
            main.write_job,
        )
    ]


def test_upload_without_a_file_is_rejected(client):
    assert client.post("/api/jobs").status_code == 422


def assert_job_not_found(client, job_id):
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/model").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/frames/frame_00001.jpg").status_code == 404


def test_unknown_jobs_return_404(client):
    assert_job_not_found(client, JOB_ID)


@pytest.mark.parametrize("job_id", ["short", JOB_ID.upper(), JOB_ID + "0"])
def test_malformed_job_ids_are_never_looked_up(client, data_dir, job_id):
    # The folder exists, so only the format check can reject the request.
    (data_dir / job_id).mkdir()
    (data_dir / job_id / "job.json").write_text("{}")
    assert_job_not_found(client, job_id)


def test_write_job_replaces_the_old_metadata(make_job):
    folder = make_job(progress=2)
    main.write_job(JOB_ID, {"job_id": JOB_ID, "progress": 50})

    assert json.loads((folder / "job.json").read_text()) == {"job_id": JOB_ID, "progress": 50}
    assert [path.name for path in folder.iterdir()] == ["job.json"]


def test_frame_download(client, make_job):
    frames = make_job() / "frames"
    frames.mkdir()
    (frames / "frame_00001.jpg").write_bytes(b"jpeg data")

    response = client.get(f"/api/jobs/{JOB_ID}/frames/frame_00001.jpg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == b"jpeg data"

    assert client.get(f"/api/jobs/{JOB_ID}/frames/frame_00002.jpg").status_code == 404


def test_only_jpg_frames_can_be_downloaded(client, make_job):
    folder = make_job()
    (folder / "frames").mkdir()
    (folder / "frames" / "notes.txt").write_text("private")
    assert client.get(f"/api/jobs/{JOB_ID}/frames/notes.txt").status_code == 400


def test_frame_names_cannot_leave_the_frames_folder(make_job):
    folder = make_job()
    (folder / "frames").mkdir()
    (folder / "secret.jpg").write_bytes(b"private")
    # Called directly, because the HTTP client and router tidy "../" away.
    with pytest.raises(main.HTTPException) as raised:
        main.get_frame(JOB_ID, "../secret.jpg")
    assert raised.value.status_code == 400


def test_model_download(client, make_job):
    folder = make_job(status="completed", artifacts={"model": "artifacts/reconstruction.glb"})
    url = f"/api/jobs/{JOB_ID}/model"
    assert client.get(url).status_code == 404  # finished, but the file is gone

    (folder / "artifacts").mkdir()
    (folder / "artifacts" / "reconstruction.glb").write_bytes(b"glb data")
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "model/gltf-binary"
    assert response.content == b"glb data"


@pytest.mark.parametrize("metadata", [
    {"status": "processing", "artifacts": {"model": "artifacts/reconstruction.glb"}},
    {"status": "failed", "artifacts": {}},
    {"status": "completed", "artifacts": {}},
])
def test_model_is_not_ready(client, make_job, metadata):
    make_job(**metadata)
    assert client.get(f"/api/jobs/{JOB_ID}/model").status_code == 409

def test_dense_point_cloud_download(client, make_job):
    folder = make_job(
        status="processing",
        artifacts={"dense_point_cloud": "dense/fused.ply"},
    )
    url = f"/api/jobs/{JOB_ID}/previews/dense-point-cloud"

    # Artifact metadata exists, but the file is missing.
    assert client.get(url).status_code == 404

    (folder / "dense").mkdir()
    (folder / "dense" / "fused.ply").write_bytes(b"ply data")

    response = client.get(url)
    assert response.status_code == 200
    assert response.content == b"ply data"


@pytest.mark.parametrize("metadata", [
    {"status": "processing", "artifacts": {}},
    {"status": "queued", "artifacts": {}},
])
def test_dense_point_cloud_is_not_ready(client, make_job, metadata):
    make_job(**metadata)
    response = client.get(
        f"/api/jobs/{JOB_ID}/previews/dense-point-cloud"
    )
    assert response.status_code == 409


def test_dense_point_cloud_unavailable_after_failure(client, make_job):
    make_job(status="failed", artifacts={})
    response = client.get(
        f"/api/jobs/{JOB_ID}/previews/dense-point-cloud"
    )
    assert response.status_code == 404
