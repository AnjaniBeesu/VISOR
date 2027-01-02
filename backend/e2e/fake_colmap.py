"""FAKE COLMAP for the end-to-end tests. It reconstructs nothing.

Every model it writes is a fixed sphere, whatever the input images show.
"""

import math
import os
import sys
from pathlib import Path

RINGS, SEGMENTS = 12, 16


def sphere():
    vertices = [
        (math.sin(math.pi * r / RINGS) * math.cos(2 * math.pi * s / SEGMENTS),
         math.cos(math.pi * r / RINGS),
         math.sin(math.pi * r / RINGS) * math.sin(2 * math.pi * s / SEGMENTS))
        for r in range(RINGS + 1) for s in range(SEGMENTS)
    ]
    faces = []
    for r in range(RINGS):
        for s in range(SEGMENTS):
            a, b = r * SEGMENTS + s, r * SEGMENTS + (s + 1) % SEGMENTS
            faces += [(a, b, a + SEGMENTS), (b, b + SEGMENTS, a + SEGMENTS)]
    return vertices, faces


def write_ply(path, with_faces):
    vertices, faces = sphere()
    lines = ["ply", "format ascii 1.0", f"element vertex {len(vertices)}",
             "property float x", "property float y", "property float z"]
    if not with_faces:
        lines += ["property uchar red", "property uchar green", "property uchar blue"]
    else:
        lines += [f"element face {len(faces)}", "property list uchar int vertex_indices"]
    lines.append("end_header")
    lines += [f"{x} {y} {z}" + ("" if with_faces else " 200 120 40") for x, y, z in vertices]
    if with_faces:
        lines += [f"3 {a} {b} {c}" for a, b, c in faces]
    Path(path).write_text("\n".join(lines) + "\n")


def main(arguments):
    command = arguments[0]
    # Asked for its options, not to do work.
    if "-h" in arguments:
        return 0
    options = dict(zip(arguments[1::2], arguments[2::2]))
    with open(os.environ["FAKE_COLMAP_LOG"], "a") as log:
        log.write(command + "\n")
    if command == os.environ.get("FAKE_COLMAP_FAIL"):
        print("FAKE COLMAP: this command requires CUDA", file=sys.stderr)
        return 1
    if command == "feature_extractor":
        if not list(Path(options["--image_path"]).glob("*.jpg")):
            print("FAKE COLMAP: no input images", file=sys.stderr)
            return 1
        Path(options["--database_path"]).write_text("fake")
    elif command == "mapper":
        (Path(options["--output_path"]) / "0").mkdir(parents=True)
    elif command == "model_analyzer":
        print("Registered images: 20")
    elif command == "image_undistorter":
        Path(options["--output_path"]).mkdir(parents=True)
    elif command == "stereo_fusion":
        write_ply(options["--output_path"], with_faces=False)
    elif command == "poisson_mesher":
        write_ply(options["--output_path"], with_faces=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
