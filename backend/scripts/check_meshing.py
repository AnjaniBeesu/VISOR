"""Run the meshing and GLB export stages on a synthetic point cloud.

Dense reconstruction needs CUDA. This checks the two stages after it without one,
using COLMAP's Poisson mesher and the worker's GLB export on a sphere that is
generated here. It says nothing about dense reconstruction.

The sphere has far fewer points than a dense cloud. With the default settings,
which the worker uses, the mesher trims all of it away, so trimming is turned off
and the octree depth lowered here.

    python scripts/check_meshing.py output_folder      # inside the backend container
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.worker import build_glb, run  # noqa: E402


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    points = rng.normal(size=(20000, 3))
    points /= np.linalg.norm(points, axis=1, keepdims=True)
    colors = ((points + 1) * 127).astype(int)
    fused, mesh, glb = folder / "fused.ply", folder / "meshed-poisson.ply", folder / "reconstruction.glb"
    header = ["ply", "format ascii 1.0", f"element vertex {len(points)}"]
    header += [f"property float {name}" for name in ("x", "y", "z", "nx", "ny", "nz")]
    header += [f"property uchar {name}" for name in ("red", "green", "blue")]
    rows = [" ".join(map(str, [*p, *p, *c])) for p, c in zip(points.tolist(), colors.tolist())]
    fused.write_text("\n".join(header + ["end_header"] + rows) + "\n")

    run(["colmap", "poisson_mesher", "--input_path", str(fused), "--output_path", str(mesh),
         "--PoissonMeshing.trim", "0", "--PoissonMeshing.depth", "8"], timeout=3600)
    print("stats:", build_glb(fused, mesh, glb))
    print("GLB:", glb, glb.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
