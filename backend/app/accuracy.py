"""Geometric accuracy of a reconstruction against ground truth.

Run from ``backend``::

    python -m app.accuracy reconstruction.glb ground_truth.ply \
        --thresholds 0.01 0.02 0.05 --correspondences pairs.csv

The protocol, and what the numbers do and do not show, are described in
docs/ACCURACY_METRICS.md.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Sequence

import numpy as np

REPORT_VERSION = "1.0"


def similarity_from_pairs(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    """4x4 similarity (scale, rotation, translation) mapping source onto target.

    Least squares fit of Umeyama (1991). Needs three or more points that are
    not on one line.
    """
    source, target = np.asarray(source, float), np.asarray(target, float)
    if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 3 or len(source) < 3:
        raise ValueError("Alignment needs at least three matching 3D point pairs.")
    a, b = source - source.mean(0), target - target.mean(0)
    if np.linalg.matrix_rank(a, tol=1e-9 * max(np.abs(a).max(), 1)) < 2:
        raise ValueError("Alignment points must not lie on one line.")
    u, singular, vt = np.linalg.svd(b.T @ a)
    sign = np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))])
    rotation = u @ sign @ vt
    scale = float((singular * np.diag(sign)).sum() / (a ** 2).sum())
    matrix = np.eye(4)
    matrix[:3, :3] = scale * rotation
    matrix[:3, 3] = target.mean(0) - scale * rotation @ source.mean(0)
    return matrix


def _summary(distances: np.ndarray) -> dict[str, float]:
    return {
        "mean": float(distances.mean()),
        "median": float(np.median(distances)),
        "rmse": float(np.sqrt((distances ** 2).mean())),
        "p95": float(np.percentile(distances, 95)),
    }


def distance_metrics(to_truth: np.ndarray, to_reconstruction: np.ndarray,
                     thresholds: Sequence[float]) -> dict[str, Any]:
    """Metrics from the two one-sided distance sets.

    to_truth: one distance per reconstruction sample to the ground truth.
    to_reconstruction: one distance per ground truth sample to the reconstruction.
    """
    if not len(to_truth) or not len(to_reconstruction):
        raise ValueError("Both the reconstruction and the ground truth need samples.")
    rows = []
    for threshold in thresholds:
        if threshold <= 0:
            raise ValueError("Thresholds must be positive.")
        precision = float((to_truth <= threshold).mean())
        recall = float((to_reconstruction <= threshold).mean())
        total = precision + recall
        rows.append({"threshold": float(threshold), "precision": precision, "recall": recall,
                     "f_score": 2 * precision * recall / total if total else 0.0})
    return {
        "accuracy_distance": _summary(to_truth),
        "completeness_distance": _summary(to_reconstruction),
        "thresholds": rows,
    }


def _load(path: Path):
    """Returns (geometry, is_mesh)."""
    import open3d as o3d

    if not path.is_file():
        raise ValueError(f"No such file: {path}")
    if path.suffix.lower() in {".glb", ".gltf"}:
        # Open3D 0.19 cannot read back the GLB that it writes (worker.build_glb).
        import trimesh

        scene = trimesh.load(path, force="mesh")
        if not len(scene.faces):
            raise ValueError(f"No triangles could be read from {path}")
        return o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(scene.vertices),
                                         o3d.utility.Vector3iVector(scene.faces)), True
    # A point cloud file has no triangles. Open3D warns about that on stdout,
    # which would corrupt the JSON report.
    with o3d.utility.VerbosityContextManager(o3d.utility.VerbosityLevel.Error):
        mesh = o3d.io.read_triangle_mesh(str(path))
    if len(mesh.triangles):
        return mesh, True
    cloud = o3d.io.read_point_cloud(str(path))
    if cloud.is_empty():
        raise ValueError(f"No triangles or points could be read from {path}")
    return cloud, False


def _sample(geometry, is_mesh: bool, count: int) -> np.ndarray:
    """Area-uniform samples of a mesh. A point cloud is used as it is."""
    if is_mesh:
        geometry = geometry.sample_points_uniformly(number_of_points=count)
    return np.asarray(geometry.points)


def _distances(points: np.ndarray, geometry, is_mesh: bool) -> np.ndarray:
    """Distance from each point to a mesh surface, or to the nearest cloud point."""
    import open3d as o3d

    if is_mesh:
        scene = o3d.t.geometry.RaycastingScene()
        scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(geometry))
        return scene.compute_distance(o3d.core.Tensor(points.astype(np.float32))).numpy()
    query = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    return np.asarray(query.compute_point_cloud_distance(geometry))


def evaluate(reconstruction: Path, ground_truth: Path, thresholds: Sequence[float],
             pairs: np.ndarray | None = None, icp_distance: float | None = None,
             samples: int = 1_000_000, seed: int = 0) -> dict[str, Any]:
    """Aligns the reconstruction to the ground truth and measures both directions.

    pairs has one row per correspondence: reconstruction x,y,z then ground truth
    x,y,z. Without pairs the two files must already share a coordinate system.
    """
    import open3d as o3d

    o3d.utility.random.seed(seed)
    recon, recon_is_mesh = _load(Path(reconstruction))
    truth, truth_is_mesh = _load(Path(ground_truth))

    transform = np.eye(4)
    if pairs is not None:
        pairs = np.asarray(pairs, float)
        if pairs.ndim != 2 or pairs.shape[1] != 6:
            raise ValueError("Each correspondence needs six numbers.")
        transform = similarity_from_pairs(pairs[:, :3], pairs[:, 3:])
        recon.transform(transform)
    if icp_distance is not None:
        # Rigid refinement only, so that ICP cannot shrink the model to fit.
        refinement = o3d.pipelines.registration.registration_icp(
            o3d.geometry.PointCloud(o3d.utility.Vector3dVector(_sample(recon, recon_is_mesh, 100_000))),
            o3d.geometry.PointCloud(o3d.utility.Vector3dVector(_sample(truth, truth_is_mesh, 100_000))),
            icp_distance,
        ).transformation
        recon.transform(refinement)
        transform = refinement @ transform

    recon_points = _sample(recon, recon_is_mesh, samples)
    truth_points = _sample(truth, truth_is_mesh, samples)
    report = distance_metrics(_distances(recon_points, truth, truth_is_mesh),
                              _distances(truth_points, recon, recon_is_mesh), thresholds)
    return {
        "report_version": REPORT_VERSION,
        "reconstruction": {"file": Path(reconstruction).name, "samples": len(recon_points),
                           "type": "mesh" if recon_is_mesh else "point_cloud"},
        "ground_truth": {"file": Path(ground_truth).name, "samples": len(truth_points),
                         "type": "mesh" if truth_is_mesh else "point_cloud"},
        "units": "ground truth units",
        "seed": seed,
        "alignment": {"correspondences": 0 if pairs is None else len(pairs),
                      "icp_distance": icp_distance, "matrix": transform.tolist()},
        **report,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reconstruction", type=Path)
    parser.add_argument("ground_truth", type=Path)
    parser.add_argument("--thresholds", type=float, nargs="+", required=True,
                        help="distances in ground truth units")
    parser.add_argument("--correspondences", type=Path,
                        help="CSV without header: recon x,y,z,truth x,y,z")
    parser.add_argument("--icp-distance", type=float, help="refine the alignment with rigid ICP")
    parser.add_argument("--samples", type=int, default=1_000_000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        pairs = None
        if args.correspondences:
            pairs = np.loadtxt(args.correspondences, delimiter=",", ndmin=2)
        report = evaluate(args.reconstruction, args.ground_truth, args.thresholds, pairs,
                          args.icp_distance, args.samples, args.seed)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
