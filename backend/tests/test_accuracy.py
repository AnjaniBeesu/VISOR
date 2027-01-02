"""Accuracy metrics on shapes whose distances are known exactly."""

import json

import numpy as np
import pytest

from app import accuracy

o3d = pytest.importorskip("open3d")


def square(path, height=0.0, width=1.0, transform=None):
    """A flat width x 1 rectangle at z = height."""
    mesh = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector([(0, 0, height), (width, 0, height), (width, 1, height), (0, 1, height)]),
        o3d.utility.Vector3iVector([(0, 1, 2), (0, 2, 3)]),
    )
    if transform is not None:
        mesh.transform(transform)
    assert o3d.io.write_triangle_mesh(str(path), mesh)
    return path


def similarity(scale, angle, shift):
    matrix = np.eye(4)
    c, s = np.cos(angle), np.sin(angle)
    matrix[:3, :3] = scale * np.array([(c, -s, 0), (s, c, 0), (0, 0, 1)])
    matrix[:3, 3] = shift
    return matrix


def run(reconstruction, truth, **options):
    options.setdefault("samples", 20_000)
    options.setdefault("thresholds", [0.05, 0.2])
    return accuracy.evaluate(reconstruction, truth, **options)


def test_an_offset_surface_has_that_distance_in_both_directions(tmp_path):
    report = run(square(tmp_path / "r.ply", height=0.1), square(tmp_path / "t.ply"))

    for side in ("accuracy_distance", "completeness_distance"):
        assert report[side]["mean"] == pytest.approx(0.1, abs=1e-6)
    assert [row["f_score"] for row in report["thresholds"]] == [0.0, 1.0]


def test_a_missing_half_lowers_recall_but_not_precision(tmp_path):
    report = run(square(tmp_path / "r.ply", width=0.5), square(tmp_path / "t.ply"))
    row = report["thresholds"][0]

    assert row["precision"] == 1.0
    assert row["recall"] == pytest.approx(0.55, abs=0.02)  # half, plus the 0.05 margin


def test_extra_geometry_lowers_precision_but_not_recall(tmp_path):
    report = run(square(tmp_path / "r.ply", width=2.0), square(tmp_path / "t.ply"))
    row = report["thresholds"][0]

    assert row["recall"] == 1.0
    assert row["precision"] == pytest.approx(0.525, abs=0.02)


def test_correspondences_undo_an_arbitrary_frame_and_scale(tmp_path):
    moved = similarity(3.5, 0.7, (4, -2, 1))
    corners = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], float)
    source = corners @ moved[:3, :3].T + moved[:3, 3]

    report = run(square(tmp_path / "r.ply", transform=moved), square(tmp_path / "t.ply"),
                 pairs=np.hstack([source, corners]))

    assert report["accuracy_distance"]["p95"] < 1e-5
    assert report["completeness_distance"]["p95"] < 1e-5
    assert np.allclose(np.array(report["alignment"]["matrix"]) @ moved, np.eye(4), atol=1e-6)


def test_icp_removes_a_small_offset_without_rescaling(tmp_path):
    report = run(square(tmp_path / "r.ply", height=0.02), square(tmp_path / "t.ply"), icp_distance=0.1)

    assert report["accuracy_distance"]["mean"] < 1e-3
    matrix = np.array(report["alignment"]["matrix"])
    assert np.linalg.det(matrix[:3, :3]) == pytest.approx(1.0)


def test_point_cloud_ground_truth_uses_nearest_points(tmp_path):
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector([(0, 0, 0), (1, 0, 0)]))
    o3d.io.write_point_cloud(str(tmp_path / "t.ply"), cloud)
    o3d.io.write_point_cloud(str(tmp_path / "r.ply"), cloud.translate((0, 0, 0.3)))

    report = run(tmp_path / "r.ply", tmp_path / "t.ply")

    assert report["ground_truth"]["type"] == "point_cloud"
    assert report["accuracy_distance"]["mean"] == pytest.approx(0.3)


def test_the_same_seed_gives_the_same_report(tmp_path):
    files = square(tmp_path / "r.ply", width=0.5), square(tmp_path / "t.ply")
    assert run(*files) == run(*files)


@pytest.mark.parametrize("points", [
    [(0, 0, 0), (1, 0, 0)],
    [(0, 0, 0), (1, 0, 0), (2, 0, 0)],
])
def test_alignment_rejects_too_few_or_collinear_points(points):
    with pytest.raises(ValueError):
        accuracy.similarity_from_pairs(points, points)


@pytest.mark.parametrize("threshold", [0.0, -1.0])
def test_thresholds_must_be_positive(threshold):
    with pytest.raises(ValueError):
        accuracy.distance_metrics(np.zeros(2), np.zeros(2), [threshold])


def test_command_line_prints_the_report(tmp_path, capsys):
    square(tmp_path / "t.ply")
    (tmp_path / "pairs.csv").write_text("0,0,0,0,0,0\n1,0,0,1,0,0\n0,1,0,0,1,0\n")

    accuracy.main([str(tmp_path / "t.ply"), str(tmp_path / "t.ply"), "--thresholds", "0.1",
                   "--samples", "1000", "--correspondences", str(tmp_path / "pairs.csv")])

    report = json.loads(capsys.readouterr().out)
    assert report["thresholds"][0]["f_score"] == 1.0
    assert report["alignment"]["correspondences"] == 3


def test_command_line_reports_a_missing_file(tmp_path, capsys):
    with pytest.raises(SystemExit):
        accuracy.main([str(tmp_path / "no.ply"), str(tmp_path / "no.ply"), "--thresholds", "0.1"])
    assert "No such file" in capsys.readouterr().err


def test_a_point_cloud_input_leaves_the_output_as_json(tmp_path, capfd):
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector([(0, 0, 0), (1, 0, 0)]))
    o3d.io.write_point_cloud(str(tmp_path / "t.ply"), cloud)

    accuracy.main([str(tmp_path / "t.ply"), str(tmp_path / "t.ply"), "--thresholds", "0.1"])

    assert json.loads(capfd.readouterr().out)["thresholds"][0]["f_score"] == 1.0


def test_reads_the_glb_that_the_pipeline_exports(tmp_path):
    truth = square(tmp_path / "t.ply")
    mesh = o3d.io.read_triangle_mesh(str(truth))
    mesh.compute_vertex_normals()
    mesh.paint_uniform_color((0.5, 0.5, 0.5))
    # The same call as worker.build_glb.
    assert o3d.io.write_triangle_mesh(str(tmp_path / "r.glb"), mesh, write_vertex_colors=True, compressed=True)

    report = run(tmp_path / "r.glb", truth)

    assert report["reconstruction"]["type"] == "mesh"
    assert report["accuracy_distance"]["p95"] < 1e-6
    assert report["completeness_distance"]["p95"] < 1e-6
