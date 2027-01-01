"""The reconstruction quality report, for finished, failed and interrupted jobs."""

import json
from types import SimpleNamespace

import pytest

from app import main, worker
from app.report import build_report

from .conftest import JOB_ID
from .test_reconstruction import COLMAP_STAGES, pipeline  # noqa: F401 - shared fixture

URL = f"/api/jobs/{JOB_ID}/report"

# Laid out like COLMAP's model_analyzer output, including its log prefix.
ANALYZER_OUTPUT = """\
I20270101 10:00:00.000000 1 model.cc:440] Cameras: 1
I20270101 10:00:00.000000 1 model.cc:442] Images: 24
I20270101 10:00:00.000000 1 model.cc:444] Registered images: 22
I20270101 10:00:00.000000 1 model.cc:447] Points: 5120
I20270101 10:00:00.000000 1 model.cc:448] Observations: 20480
I20270101 10:00:00.000000 1 model.cc:450] Mean track length: 4.000000
I20270101 10:00:00.000000 1 model.cc:452] Mean observations per image: 930.909091
I20270101 10:00:00.000000 1 model.cc:454] Mean reprojection error: 0.612345px
"""


def values(section):
    return {name: metric.value for name, metric in section.items()}


def codes(report):
    return {warning.code for warning in report.warnings}


def analyzer(monkeypatch, output, returncode=0):
    result = SimpleNamespace(returncode=returncode, stdout="", stderr=output)
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **k: result)


def fake_extract(video, frames_dir, counts):
    counts.update(extracted=30, rejected_unreadable=0, rejected_blurry=4,
                  rejected_duplicate=2, dropped_by_limit=0, used=24)
    return [frames_dir / f"frame_{n:05d}.jpg" for n in range(24)]


@pytest.fixture
def measured(pipeline, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "extract_frames", fake_extract)
    analyzer(monkeypatch, ANALYZER_OUTPUT)
    return pipeline


def test_model_analyzer_statistics_are_parsed(monkeypatch, tmp_path):
    analyzer(monkeypatch, ANALYZER_OUTPUT)
    assert worker.sparse_model_statistics(tmp_path) == {
        "cameras": 1, "registered_images": 22, "points": 5120, "observations": 20480,
        "mean_track_length": 4.0, "mean_observations_per_image": 930.909091,
        "mean_reprojection_error_px": 0.612345,
    }


@pytest.mark.parametrize("output, returncode", [("", 0), (ANALYZER_OUTPUT, 1)])
def test_missing_analyzer_statistics_are_left_out(monkeypatch, tmp_path, output, returncode):
    analyzer(monkeypatch, output, returncode)
    assert worker.sparse_model_statistics(tmp_path) == {}


def test_report_of_a_completed_job(measured):
    report = build_report(measured.start())

    assert report.schema_version == "1.0"
    assert [stage.name for stage in report.stages] == list(worker.STAGES)
    assert {stage.status for stage in report.stages} == {"completed"}
    assert all(stage.duration_seconds.status == "measured" for stage in report.stages)
    assert report.processing_duration_seconds.status == "measured"
    assert values(report.frames)["rejected_blurry"] == 4
    assert report.frames["dropped_by_limit"].status == "measured"  # a real zero
    assert report.frames["dropped_by_limit"].value == 0
    assert values(report.sparse_reconstruction)["registered_images"] == 22
    assert values(report.model) == {"fused_points": 9, "vertices": 3, "triangles": 1}
    assert codes(report) == {"unregistered_frames"}


@pytest.mark.parametrize("failing, command", list(zip(worker.STAGES[1:-1], COLMAP_STAGES)))
def test_report_of_a_failed_stage(measured, failing, command):
    measured.fail_at = command
    report = build_report(measured.start())

    position = worker.STAGES.index(failing)
    assert [stage.status for stage in report.stages] == (
        ["completed"] * position + ["failed"] + ["not_run"] * (len(worker.STAGES) - position - 1)
    )
    assert report.stages[position].duration_seconds.status == "measured"
    assert all(stage.duration_seconds.value is None for stage in report.stages[position + 1:])
    assert {"job_failed", "stage_failed", "stage_not_run"} <= codes(report)
    assert set(values(report.model).values()) == {None}
    if failing in ("feature_extraction", "feature_matching", "sparse_mapping"):
        assert set(values(report.sparse_reconstruction).values()) == {None}


def test_frame_counts_survive_a_rejected_video(pipeline, monkeypatch):  # noqa: F811
    def too_few(video, frames_dir, counts):
        counts["extracted"] = 7
        raise RuntimeError("Not enough frames")

    monkeypatch.setattr(worker, "extract_frames", too_few)
    report = build_report(pipeline.start())

    assert report.frames["extracted"].value == 7
    assert report.frames["used"].status == "unavailable"
    assert report.stages[0].status == "failed"


def test_statistics_colmap_did_not_give_are_not_invented(measured, monkeypatch):
    analyzer(monkeypatch, "", returncode=1)
    report = build_report(measured.start())

    assert report.job_status == "completed"
    assert set(values(report.sparse_reconstruction).values()) == {None}
    assert "statistics_unavailable" in codes(report)


def test_an_unread_point_cloud_is_not_reported_as_zero_points(measured, monkeypatch):
    monkeypatch.setattr(worker, "build_glb", lambda *paths: {"vertices": 3, "triangles": 1, "points": 0})
    report = build_report(measured.start())

    assert report.model["fused_points"].status == "unavailable"
    assert report.model["vertices"].value == 3
    assert "statistics_unavailable" in codes(report)


def test_report_while_a_stage_is_running(client, measured, monkeypatch):
    seen = []

    def run(command, **kwargs):
        if command[1] == "patch_match_stereo":
            seen.append(client.get(URL).json())

    monkeypatch.setattr(main, "DATA_DIR", measured.folder.parent)
    monkeypatch.setattr(worker, "run", run)
    measured.start()

    stages = {stage["name"]: stage for stage in seen[0]["stages"]}
    assert stages["dense_stereo"]["status"] == "running"
    assert stages["dense_stereo"]["duration_seconds"]["value"] is None
    assert stages["stereo_fusion"]["status"] == "not_run"
    assert seen[0]["processing_duration_seconds"]["status"] == "unavailable"
    assert {"job_not_finished", "stage_incomplete"} <= {w["code"] for w in seen[0]["warnings"]}


def test_report_of_a_queued_job(client, make_job):
    make_job()
    report = client.get(URL).json()

    assert report["schema_version"] == "1.0"
    assert {stage["status"] for stage in report["stages"]} == {"not_run"}
    assert report["frames"]["extracted"] == {
        "status": "unavailable", "value": None,
        "reason": "Stage 'frame_extraction' has no completed result.",
    }
    assert "job_not_finished" in {w["code"] for w in report["warnings"]}


@pytest.mark.parametrize("status", ["completed", "failed"])
def test_jobs_from_before_metrics_were_recorded(client, make_job, status):
    make_job(status=status)
    report = client.get(URL).json()

    assert {stage["status"] for stage in report["stages"]} == {"unknown"}
    codes_seen = {w["code"] for w in report["warnings"]}
    assert "no_recorded_metrics" in codes_seen
    assert "stage_not_run" not in codes_seen


def test_report_for_an_unknown_job(client):
    assert client.get(URL).status_code == 404
