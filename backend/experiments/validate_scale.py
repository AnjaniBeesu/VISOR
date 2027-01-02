"""Checks app.scale on a synthetic scene whose dimensions are known exactly.

A textured room corner with two boxes is rendered, reconstructed with real
COLMAP sparse SfM (CPU), and box corners are triangulated from simulated clicks
with 0 to 5 px of noise. Scale is then estimated from some of the known distances and
checked on the others. Run from ``backend``::

    python -m experiments.validate_scale /tmp/scale-check

With COLMAP only available in Docker (written for COLMAP 4 option names)::

    python -m experiments.validate_scale /tmp/scale-check --colmap \
      "docker run --rm -u $(id -u):$(id -g) -v /tmp/scale-check:/tmp/scale-check colmap/colmap:latest colmap"
"""

from __future__ import annotations

import argparse
import itertools
import json
import shlex
import subprocess
from pathlib import Path

import cv2
import numpy as np

from app.scale import estimate_scale

WIDTH, HEIGHT, FOCAL, FRAMES = 1280, 720, 1000.0, 72
K = np.array([[FOCAL, 0, WIDTH / 2], [0, FOCAL, HEIGHT / 2], [0, 0, 1]])


def box(cx, cy, width, depth, height):
    """Five visible faces of a box on the floor, each as (origin, edge_u, edge_v) in metres."""
    x0, x1, y0, y1 = cx - width / 2, cx + width / 2, cy - depth / 2, cy + depth / 2
    return [
        ((x0, y0, height), (width, 0, 0), (0, 0, -height)),
        ((x1, y0, height), (0, depth, 0), (0, 0, -height)),
        ((x0, y1, height), (0, -depth, 0), (0, 0, -height)),
        ((x1, y1, height), (-width, 0, 0), (0, 0, -height)),
        ((x0, y1, height), (width, 0, 0), (0, -depth, 0)),
    ]


QUADS = [
    ((-2, 2, 0), (4, 0, 0), (0, -4, 0)),  # floor, z is up
    ((-2, 2, 2), (4, 0, 0), (0, 0, -2)),  # back wall
    *box(-0.5, 0.3, 0.8, 0.5, 0.6),
    *box(0.7, 0.1, 0.4, 0.4, 1.0),
]

CORNERS = {
    "a_top_front_left": (-0.9, 0.05, 0.6), "a_top_front_right": (-0.1, 0.05, 0.6),
    "a_top_back_left": (-0.9, 0.55, 0.6), "a_bottom_front_left": (-0.9, 0.05, 0.0),
    "b_top_front_left": (0.5, -0.1, 1.0), "b_top_front_right": (0.9, -0.1, 1.0),
    "b_bottom_front_left": (0.5, -0.1, 0.0),
}

# Distances that a person could measure with a tape.
MEASURED = [
    ("a_top_front_left", "a_top_front_right"),
    ("a_top_front_left", "a_bottom_front_left"),
    ("a_top_front_left", "a_top_back_left"),
    ("b_top_front_left", "b_top_front_right"),
    ("b_top_front_left", "b_bottom_front_left"),
    ("a_top_front_right", "b_top_front_left"),
]


def texture(width, height, rng):
    """A busy random pattern, so that SIFT has features everywhere."""
    w, h = int(width * 400), int(height * 400)
    image = cv2.resize(rng.integers(40, 216, (h // 12 + 1, w // 12 + 1, 3), dtype=np.uint8), (w, h),
                       interpolation=cv2.INTER_CUBIC)
    for _ in range(int(width * height * 500)):
        centre = (int(rng.integers(w)), int(rng.integers(h)))
        colour = tuple(int(c) for c in rng.integers(0, 256, 3))
        cv2.circle(image, centre, int(rng.integers(3, 14)), colour, -1 if rng.random() < 0.6 else 2)
    return image


def pose(index):
    """World-to-camera rotation and translation along a 100 degree arc."""
    t = index / (FRAMES - 1)
    angle = np.radians(-50 + 100 * t)
    centre = np.array([3.2 * np.sin(angle), -3.2 * np.cos(angle), 1.5 + 0.25 * np.sin(4 * np.pi * t)])
    forward = np.array([0, 0.1, 0.4]) - centre
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, (0, 0, 1))
    right /= np.linalg.norm(right)
    rotation = np.array([right, np.cross(forward, right), forward])
    return rotation, -rotation @ centre


def cast(origin, directions):
    """Nearest quad hit by each ray: (ray parameter, quad index, u, v)."""
    count = len(directions)
    best, index = np.full(count, np.inf), np.full(count, -1)
    u_out, v_out = np.zeros(count), np.zeros(count)
    for number, (corner, edge_u, edge_v) in enumerate(QUADS):
        corner, edge_u, edge_v = (np.array(x, float) for x in (corner, edge_u, edge_v))
        normal = np.cross(edge_u, edge_v)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (corner - origin) @ normal / (directions @ normal)
            offset = origin + t[:, None] * directions - corner
            u, v = offset @ edge_u / (edge_u @ edge_u), offset @ edge_v / (edge_v @ edge_v)
        hit = (t > 1e-6) & (t < best) & (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
        best[hit], index[hit], u_out[hit], v_out[hit] = t[hit], number, u[hit], v[hit]
    return best, index, u_out, v_out


def render(frames_dir):
    frames_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    textures = [texture(np.linalg.norm(u), np.linalg.norm(v), rng) for _, u, v in QUADS]
    xs, ys = np.meshgrid(np.arange(WIDTH) + 0.5, np.arange(HEIGHT) + 0.5)
    rays = np.stack([xs, ys, np.ones_like(xs)], -1).reshape(-1, 3) @ np.linalg.inv(K).T
    for i in range(FRAMES):
        rotation, translation = pose(i)
        _, index, u, v = cast(-rotation.T @ translation, rays @ rotation)
        frame = np.full((WIDTH * HEIGHT, 3), 30, np.uint8)
        for number, image in enumerate(textures):
            mask = index == number
            if not mask.any():
                continue
            map_x = (u[mask] * (image.shape[1] - 1)).astype(np.float32)[None]
            map_y = (v[mask] * (image.shape[0] - 1)).astype(np.float32)[None]
            # cv2.remap limits each side of the maps to 32767 pixels.
            parts = [cv2.remap(image, map_x[:, j:j + 30000], map_y[:, j:j + 30000], cv2.INTER_LINEAR)[0]
                     for j in range(0, map_x.shape[1], 30000)]
            frame[mask] = np.concatenate(parts)
        cv2.imwrite(str(frames_dir / f"frame_{i:05d}.jpg"), frame.reshape(HEIGHT, WIDTH, 3))


def reconstruct(work, colmap):
    def run(*args):
        subprocess.run([*colmap, *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    database, frames, sparse = str(work / "database.db"), str(work / "frames"), work / "sparse"
    sparse.mkdir(exist_ok=True)
    run("feature_extractor", "--database_path", database, "--image_path", frames,
        "--ImageReader.single_camera", "1", "--FeatureExtraction.use_gpu", "0",
        "--SiftExtraction.max_num_features", "8192")
    run("sequential_matcher", "--database_path", database, "--SequentialMatching.overlap", "10",
        "--FeatureMatching.use_gpu", "0")
    run("mapper", "--database_path", database, "--image_path", frames, "--output_path", str(sparse))
    run("model_converter", "--input_path", str(sparse / "0"), "--output_path", str(sparse / "0"),
        "--output_type", "TXT")
    return sparse / "0"


def rotation_from_quaternion(w, x, y, z):
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def read_model(folder):
    """The SIMPLE_RADIAL camera and {frame index: (3x4 pose)} from a text model."""
    cameras = [line.split() for line in (folder / "cameras.txt").read_text().splitlines()
               if line and not line.startswith("#")]
    assert len(cameras) == 1 and cameras[0][1] == "SIMPLE_RADIAL", cameras
    focal, cx, cy, k = map(float, cameras[0][4:8])
    matrix = np.array([[focal, 0, cx], [0, focal, cy], [0, 0, 1]])
    lines = [line for line in (folder / "images.txt").read_text().splitlines() if not line.startswith("#")]
    poses = {}
    for line in lines[::2]:
        fields = line.split()
        values = list(map(float, fields[1:8]))
        rotation = rotation_from_quaternion(*values[:4])
        poses[int(Path(fields[9]).stem.split("_")[1])] = np.column_stack([rotation, values[4:]])
    return matrix, np.array([k, 0, 0, 0]), poses


def clicks(point, rng, noise, count=6):
    """Where a person would click the corner: frames that see it, plus pixel noise."""
    seen = []
    for i in range(FRAMES):
        rotation, translation = pose(i)
        origin = -rotation.T @ translation
        t, _, _, _ = cast(origin, (point - origin)[None])
        pixel = K @ (rotation @ point + translation)
        pixel = pixel[:2] / pixel[2]
        if t[0] > 1 - 1e-4 and 0 <= pixel[0] < WIDTH and 0 <= pixel[1] < HEIGHT:
            seen.append((i, pixel))
    assert len(seen) >= 2, point
    chosen = [seen[j] for j in np.linspace(0, len(seen) - 1, min(count, len(seen))).astype(int)]
    return [(i, pixel + rng.normal(0, noise, 2)) for i, pixel in chosen]


def triangulate(observations, camera, distortion, poses):
    rows = []
    for index, pixel in observations:
        if index not in poses:
            continue
        x, y = cv2.undistortPoints(np.array([[pixel]], float), camera, distortion)[0, 0]
        p = poses[index]
        rows += [x * p[2] - p[0], y * p[2] - p[1]]
    assert len(rows) >= 4
    point = np.linalg.svd(np.array(rows))[2][-1]
    return point[:3] / point[3]


def evaluate(model_points):
    truth = [float(np.linalg.norm(np.subtract(CORNERS[a], CORNERS[b]))) for a, b in MEASURED]
    refs = [{"a": model_points[a].tolist(), "b": model_points[b].tolist(), "distance": d, "unit": "m"}
            for (a, b), d in zip(MEASURED, truth)]
    rows = {}
    for count in (1, 2, 3):
        errors, flags = [], []
        for chosen in itertools.combinations(range(len(refs)), count):
            result = estimate_scale([refs[i] for i in chosen])
            flags.append(result["confidence"])
            for i in set(range(len(refs))) - set(chosen):
                length = np.linalg.norm(np.subtract(refs[i]["a"], refs[i]["b"]))
                errors.append(abs(length * result["metres_per_model_unit"] / truth[i] - 1))
        rows[count] = {"held_out_checks": len(errors), "median_error_percent": 100 * float(np.median(errors)),
                       "max_error_percent": 100 * float(max(errors)),
                       "confidence": {f: flags.count(f) for f in sorted(set(flags))}}
    # One tape reading typed 10 % too long, next to two correct ones.
    wrong = [estimate_scale([{**refs[i], "distance": truth[i] * (1.1 if i == bad else 1)} for i in chosen])
             for chosen in itertools.combinations(range(len(refs)), 3) for bad in chosen]
    return rows, sum(r["confidence"] == "inconsistent" for r in wrong), len(wrong)


def sweep(camera, distortion, poses, noise, trials=20):
    """Repeats the evaluation with fresh click noise."""
    runs = []
    for seed in range(trials):
        rng = np.random.default_rng(seed)
        points = {name: triangulate(clicks(np.array(p, float), rng, noise), camera, distortion, poses)
                  for name, p in CORNERS.items()}
        runs.append(evaluate(points))
    table = {}
    for count in (1, 2, 3):
        rows = [run[0][count] for run in runs]
        table[count] = {
            "median_error_percent": round(float(np.median([r["median_error_percent"] for r in rows])), 2),
            "max_error_percent": round(max(r["max_error_percent"] for r in rows), 2),
            "confidence": {name: sum(r["confidence"].get(name, 0) for r in rows)
                           for name in sorted(set().union(*(r["confidence"] for r in rows)))},
        }
    flagged = f"{sum(run[1] for run in runs)}/{sum(run[2] for run in runs)}"
    return {"by_reference_count": table, "wrong_reference_flagged": flagged}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work", type=Path, help="empty folder for frames and the COLMAP model")
    parser.add_argument("--colmap", default="colmap", help="command that runs COLMAP")
    args = parser.parse_args()
    work = args.work.resolve()
    render(work / "frames")
    camera, distortion, poses = read_model(reconstruct(work, shlex.split(args.colmap)))
    print(json.dumps({
        "registered_frames": f"{len(poses)}/{FRAMES}",
        "estimated_focal_px": round(float(camera[0, 0]), 1), "true_focal_px": FOCAL,
        "by_click_noise_px": {noise: sweep(camera, distortion, poses, noise) for noise in (0, 1, 3, 5)},
    }, indent=2))


if __name__ == "__main__":
    main()
