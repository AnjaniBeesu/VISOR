"""Video validation: reading FFprobe output and applying the upload limits."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from app import main

VALID = {"duration_seconds": 60.0, "width": 1280, "height": 720, "fps": 30.0}


def ffprobe_returns(monkeypatch, output, returncode=0):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        stdout = output if isinstance(output, str) else json.dumps(output)
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(main.subprocess, "run", run)
    return commands


def upload(client, name="walkthrough.mp4", content=b"video data"):
    return client.post("/api/jobs", files={"video": (name, content, "video/mp4")})


# probe_video


def test_probe_reads_the_video_details(monkeypatch, tmp_path):
    commands = ffprobe_returns(monkeypatch, {
        "streams": [{"width": 1920, "height": 1080, "avg_frame_rate": "30000/1001"}],
        "format": {
            "duration": "45.678",
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
        },
    })
    video = tmp_path / "source.mp4"

    assert main.probe_video(video) == {"duration_seconds": 45.68, "width": 1920, "height": 1080, "fps": 29.97}
    assert commands[0][0] == "ffprobe"
    assert commands[0][-1] == str(video)


def test_probe_treats_an_unknown_frame_rate_as_zero(monkeypatch, tmp_path):
    ffprobe_returns(monkeypatch, {
        "streams": [{"width": 1920, "height": 1080, "avg_frame_rate": "0/0"}],
        "format": {
            "duration": "45",
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
        },
    })
    assert main.probe_video(tmp_path / "source.mp4")["fps"] == 0


@pytest.mark.parametrize("stream, format_data", [
    (
        {"width": 0, "height": 1080, "avg_frame_rate": "30/1"},
        {"duration": "45", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
    ),
    (
        {"width": 1920, "height": -1, "avg_frame_rate": "30/1"},
        {"duration": "45", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
    ),
    (
        {"width": 1920, "height": 1080, "avg_frame_rate": "bad-rate"},
        {"duration": "45", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
    ),
    (
        {"width": 1920, "height": 1080, "avg_frame_rate": "30/1"},
        {"duration": "nan", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
    ),
    (
        {"width": 1920, "height": 1080, "avg_frame_rate": "30/1"},
        {"duration": "45", "format_name": "avi"},
    ),
])
def test_probe_rejects_invalid_video_metadata(
    monkeypatch, tmp_path, stream, format_data
):
    ffprobe_returns(monkeypatch, {
        "streams": [stream],
        "format": format_data,
    })

    with pytest.raises(ValueError):
        main.probe_video(tmp_path / "source.mp4")


def test_probe_rejects_a_file_ffprobe_cannot_read(monkeypatch, tmp_path):
    ffprobe_returns(monkeypatch, "", returncode=1)
    with pytest.raises(ValueError, match="not a readable video"):
        main.probe_video(tmp_path / "source.mp4")


def test_probe_rejects_a_file_without_a_video_stream(monkeypatch, tmp_path):
    ffprobe_returns(monkeypatch, {"streams": [], "format": {"duration": "45"}})
    with pytest.raises(ValueError, match="No video stream"):
        main.probe_video(tmp_path / "source.mp4")


# Limits applied to an upload


@pytest.mark.parametrize("changes", [
    {"duration_seconds": 30.0},
    {"duration_seconds": 120.0},
    {"width": 720, "height": 1280},  # portrait
    {"fps": 15.0},
    {"fps": 60.0},
])
def test_accepts_videos_on_the_limits(client, queued, monkeypatch, changes):
    monkeypatch.setattr(main, "probe_video", lambda path: {**VALID, **changes})
    assert upload(client).status_code == 200
    assert len(queued) == 1


@pytest.mark.parametrize("changes, message", [
    ({"duration_seconds": 29.99}, "between 30 and 120 seconds"),
    ({"duration_seconds": 120.01}, "between 30 and 120 seconds"),
    ({"width": 1280, "height": 719}, "at least 720p"),
    ({"width": 719, "height": 1280}, "at least 720p"),
    ({"fps": 14.99}, "between 15 and 60 FPS"),
    ({"fps": 60.01}, "between 15 and 60 FPS"),
])
def test_rejects_videos_outside_the_limits(client, data_dir, queued, monkeypatch, changes, message):
    monkeypatch.setattr(main, "probe_video", lambda path: {**VALID, **changes})
    response = upload(client)

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert queued == []
    assert list(data_dir.iterdir()) == []


@pytest.mark.parametrize("name", ["notes.txt", "clip.avi", "mp4"])
def test_rejects_other_file_types(client, data_dir, name):
    response = upload(client, name=name)
    assert response.status_code == 415
    assert list(data_dir.iterdir()) == []


def test_rejects_an_empty_file(client, data_dir):
    response = upload(client, content=b"")
    assert response.status_code == 400
    assert list(data_dir.iterdir()) == []


def test_rejects_a_file_over_the_size_limit(client, data_dir, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "probe_video", lambda path: VALID)

    assert upload(client, content=b"x" * 10).status_code == 200
    accepted = list(data_dir.iterdir())

    response = upload(client, content=b"x" * 11)
    assert response.status_code == 413
    assert list(data_dir.iterdir()) == accepted


@pytest.mark.parametrize("error", [
    subprocess.TimeoutExpired("ffprobe", 30),
    json.JSONDecodeError("Expecting value", "", 0),
])
def test_rejects_the_video_when_ffprobe_gives_no_answer(client, data_dir, queued, monkeypatch, error):
    def fail(path):
        raise error

    monkeypatch.setattr(main, "probe_video", fail)
    assert upload(client).status_code == 422
    assert queued == []
    assert list(data_dir.iterdir()) == []
