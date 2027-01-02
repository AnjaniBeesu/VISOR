"""Writes an oriented, coloured point cloud from a COLMAP text model.

A stand-in for ``dense/fused.ply`` on machines without a CUDA GPU, so that
``colmap poisson_mesher`` can build a mesh from sparse points. Run from
``backend``::

    python -m experiments.sparse_points dense/sparse points.ply
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import open3d as o3d

from experiments.texture_compare import rotation_from_quaternion


def main(model: Path, output: Path) -> None:
    def rows(name):
        return [line for line in (model / name).read_text().splitlines() if not line.startswith("#")]

    centres = {}
    for line in rows("images.txt")[::2]:
        fields = line.split()
        values = list(map(float, fields[1:8]))
        centres[fields[0]] = -rotation_from_quaternion(*values[:4]).T @ values[4:]
    fields = [line.split() for line in rows("points3D.txt") if line]
    points = np.array([f[1:4] for f in fields], float)
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    cloud.colors = o3d.utility.Vector3dVector(np.array([f[4:7] for f in fields], float) / 255)
    cloud.estimate_normals(o3d.geometry.KDTreeSearchParamKNN(30))
    # Point each normal towards the first camera that observed the point.
    normals = np.asarray(cloud.normals)
    towards = np.array([centres[f[8]] for f in fields]) - points
    normals[(normals * towards).sum(1) < 0] *= -1
    o3d.io.write_point_cloud(str(output), cloud)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
