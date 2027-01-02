"""Reconstruction steps, with COLMAP and Open3D replaced by stand-ins."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import main, worker

from .conftest import JOB_ID

COLMAP_STAGES = [
    "feature_extractor", "sequential_matcher", "mapper", "image_undistorter",
    "patch_match_stereo", "stereo_fusion", "poisson_mesher",
]


# run and update


def test_run_accepts_a_successful_command(monkeypatch):
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert worker.run(["colmap", "mapper"]) is None


@pytest.mark.parametrize("stdout, stderr, expected", [
    ("progress", "out of memory", "out of memory"),
    ("only on stdout", "", "only on stdout"),
])
def test_run_reports_why_a_command_failed(monkeypatch, stdout, stderr, expected):
    monkeypatch.setattr(
        worker.subprocess, "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout=stdout, stderr=stderr),
    )
    with pytest.raises(RuntimeError, match="Command failed: colmap mapper") as raised:
        worker.run(["colmap", "mapper"])
    assert expected in str(raised.value)


def test_update_keeps_the_other_fields(make_job):
    folder = make_job(progress=5, filename="room.mp4")
    worker.update(JOB_ID, folder, main.write_job, progress=20)
    assert main.read_job(JOB_ID) == {
        "job_id": JOB_ID, "status": "queued", "progress": 20, "filename": "room.mp4",
    }


# run_reconstruction


@pytest.fixture
def pipeline(make_job, monkeypatch):
    """A job whose external steps all succeed. Tests change one step to fail."""
    folder = make_job(progress=2, error=None)
    stages: list[str] = []
    state = SimpleNamespace(folder=folder, stages=stages, fail_at=None)

    def run(command, **kwargs):
        assert command[0] == "colmap"
        stages.append(command[1])
        if command[1] == state.fail_at:
            raise RuntimeError(f"{command[1]} broke")

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(worker, "extract_frames", lambda video, frames: [Path("frame_00001.jpg"), Path("frame_00002.jpg")])
    monkeypatch.setattr(worker.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(worker, "select_best_sparse_model", lambda sparse: sparse / "0")
    monkeypatch.setattr(worker, "build_glb", lambda *paths: {"vertices": 3, "triangles": 1, "points": 9})

    def start():
        state.snapshots = []

        def record_write(job_id, data):
            main.write_job(job_id, data)
            state.snapshots.append(json.loads((folder / "job.json").read_text()))

        worker.run_reconstruction(
            JOB_ID, folder / "source.mp4", folder, record_write
        )
        return json.loads((folder / "job.json").read_text())

    state.start = start
    return state


def test_reconstruction_runs_every_stage_in_order(pipeline):
    job = pipeline.start()
    preview_update = next(
        snapshot for snapshot in pipeline.snapshots
        if snapshot.get("stage") == "Generating surface mesh"
    )
    assert preview_update["artifacts"]["dense_point_cloud"] == "dense/fused.ply"

    assert pipeline.stages == COLMAP_STAGES
    assert job["status"] == "completed"
    assert job["progress"] == 100
    assert job["frames"] == ["frame_00001.jpg", "frame_00002.jpg"]
    assert job["artifacts"]["model"] == "artifacts/reconstruction.glb"
    assert job["artifacts"]["stats"] == {"vertices": 3, "triangles": 1, "points": 9}
    assert job["error"] is None


@pytest.mark.parametrize("stage", COLMAP_STAGES)
def test_a_failed_stage_stops_the_job(pipeline, stage):
    pipeline.fail_at = stage
    job = pipeline.start()

    assert pipeline.stages[-1] == stage
    assert job["status"] == "failed"
    assert job["error"] == f"{stage} broke"
    assert "model" not in job.get("artifacts", {})
    if stage == "poisson_mesher":
        assert job["artifacts"]["dense_point_cloud"] == "dense/fused.ply"
    else:
        assert "dense_point_cloud" not in job.get("artifacts", {})

def test_unusable_video_fails_before_colmap(pipeline, monkeypatch):
    def fail(video, frames):
        raise RuntimeError("Not enough frames")

    monkeypatch.setattr(worker, "extract_frames", fail)
    job = pipeline.start()
    assert pipeline.stages == []
    assert (job["status"], job["error"]) == ("failed", "Not enough frames")


def test_missing_colmap_is_reported(pipeline, monkeypatch):
    monkeypatch.setattr(worker.shutil, "which", lambda name: None)
    job = pipeline.start()
    assert pipeline.stages == []
    assert job["status"] == "failed"
    assert "COLMAP is not installed" in job["error"]


# build_glb


class FakeMesh:
    def __init__(self, triangles):
        self.vertices = [(0, 0, 0), (1, 1, 1)]
        self.triangles = range(triangles)
        self.vertex_colors = None

    def is_empty(self):
        return len(self.triangles) == 0

    def compute_vertex_normals(self):
        pass

    def simplify_quadric_decimation(self, target):
        return FakeMesh(target)


@pytest.fixture
def open3d(monkeypatch):
    """Stands in for Open3D. The cloud has a red and a blue point."""
    cloud = SimpleNamespace(
        points=[(0, 0, 0), (1, 1, 1)], colors=[(1, 0, 0), (0, 0, 1)],
        is_empty=lambda: False, has_colors=lambda: True,
    )
    fake = SimpleNamespace(mesh=FakeMesh(100), saved=[], can_write=True)

    def write(path, mesh, **options):
        fake.saved.append((Path(path), mesh))
        return fake.can_write

    def nearest(vertex, count):
        return 1, [int(vertex[0])], [0.0]

    fake.io = SimpleNamespace(
        read_point_cloud=lambda path: cloud,
        read_triangle_mesh=lambda path: fake.mesh,
        write_triangle_mesh=write,
    )
    fake.geometry = SimpleNamespace(KDTreeFlann=lambda cloud: SimpleNamespace(search_knn_vector_3d=nearest))
    fake.utility = SimpleNamespace(Vector3dVector=np.asarray)
    monkeypatch.setitem(sys.modules, "open3d", fake)
    return fake


def build(tmp_path):
    return worker.build_glb(tmp_path / "fused.ply", tmp_path / "mesh.ply", tmp_path / "artifacts" / "scene.glb")


def test_glb_export_takes_colours_from_the_nearest_points(open3d, tmp_path):
    assert build(tmp_path) == {"vertices": 2, "triangles": 100, "points": 2}
    path, mesh = open3d.saved[0]
    assert path == tmp_path / "artifacts" / "scene.glb"
    assert path.parent.is_dir()
    assert mesh.vertex_colors.tolist() == [[1, 0, 0], [0, 0, 1]]


def test_large_meshes_are_simplified(open3d, tmp_path):
    open3d.mesh = FakeMesh(180_001)
    assert build(tmp_path)["triangles"] == 180_000


@pytest.mark.parametrize("triangles", [0, 99])
def test_incomplete_meshes_are_not_exported(open3d, tmp_path, triangles):
    open3d.mesh = FakeMesh(triangles)
    with pytest.raises(RuntimeError, match="incomplete surface"):
        build(tmp_path)
    assert open3d.saved == []


def test_a_failed_export_is_reported(open3d, tmp_path):
    open3d.can_write = False
    with pytest.raises(RuntimeError, match="Could not export"):
        build(tmp_path)
