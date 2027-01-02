"""Render a synthetic walkthrough video of a textured room, for pipeline tests.

    python scripts/make_walkthrough.py walkthrough.mp4

Everything in the video is generated here, so it can be shared without licensing
concerns. It needs FFmpeg, NumPy and OpenCV.
"""

from __future__ import annotations

import subprocess
import sys

import cv2
import numpy as np

WIDTH, HEIGHT, FPS, SECONDS, FOCAL = 1280, 720, 15, 36, 900.0


def texture(seed: int) -> np.ndarray:
    """Noise at several scales with random shapes, so that features are distinct."""
    rng = np.random.default_rng(seed)
    image = np.zeros((800, 1200, 3), np.float32)
    for cells, weight in ((6, 0.35), (30, 0.3), (150, 0.35)):
        noise = rng.uniform(0, 255, (cells * 2 // 3 + 1, cells, 3)).astype(np.float32)
        image += weight * cv2.resize(noise, (1200, 800), interpolation=cv2.INTER_CUBIC)
    image = np.clip(image, 0, 255).astype(np.uint8)
    for _ in range(140):
        x, y = int(rng.integers(0, 1200)), int(rng.integers(0, 800))
        color = tuple(int(c) for c in rng.integers(0, 256, 3))
        if rng.integers(2):
            cv2.circle(image, (x, y), int(rng.integers(6, 40)), color, int(rng.choice([-1, 4])))
        else:
            cv2.rectangle(image, (x, y), (x + int(rng.integers(10, 90)), y + int(rng.integers(10, 70))), color, -1)
    return image


def quad(origin, right, down) -> np.ndarray:
    o, r, d = (np.array(v, np.float64) for v in (origin, right, down))
    return np.array([o, o + r, o + r + d, o + d])


def scene() -> list[tuple[np.ndarray, np.ndarray]]:
    surfaces = [
        quad((-7, -3.5, 9), (14, 0, 0), (0, 5, 0)),    # back wall
        quad((-7, 1.5, 9), (14, 0, 0), (0, 0, -5)),    # floor
        quad((-7, -3.5, 4), (0, 0, 5), (0, 5, 0)),    # left wall
        quad((7, -3.5, 9), (0, 0, -5), (0, 5, 0)),     # right wall
    ]
    for x, z, width, height in ((-2.8, 5.5, 1.6, 2.0), (0.4, 6.5, 1.4, 1.2), (2.2, 5.0, 1.2, 1.6)):
        top = 1.5 - height
        surfaces += [
            quad((x, top, z), (width, 0, 0), (0, height, 0)),
            quad((x, top, z + 1), (0, 0, -1), (0, height, 0)),
            quad((x + width, top, z), (0, 0, 1), (0, height, 0)),
            quad((x, top, z + 1), (width, 0, 0), (0, 0, -1)),
        ]
    return [(corners, texture(seed)) for seed, corners in enumerate(surfaces)]


def render(surfaces, t: float) -> np.ndarray:
    position = np.array([2.6 * np.sin(2 * np.pi * t), -0.3 + 0.25 * np.sin(4 * np.pi * t),
                         0.9 * (1 - np.cos(4 * np.pi * t)) / 2])
    yaw = np.arctan2(-position[0], 7.0)
    c, s = np.cos(yaw), np.sin(yaw)
    rotation = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])
    frame = np.full((HEIGHT, WIDTH, 3), 30, np.uint8)
    # Farthest surfaces first, so that nearer ones cover them.
    for corners, image in sorted(surfaces, key=lambda s_: -np.linalg.norm(s_[0].mean(axis=0) - position)):
        camera = (corners - position) @ rotation.T
        if camera[:, 2].min() < 0.2:
            continue
        screen = camera[:, :2] / camera[:, 2:] * FOCAL + (WIDTH / 2, HEIGHT / 2)
        h, w = image.shape[:2]
        transform = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]), np.float32(screen))
        warped = cv2.warpPerspective(image, transform, (WIDTH, HEIGHT), flags=cv2.INTER_LINEAR)
        mask = np.zeros((HEIGHT, WIDTH), np.uint8)
        cv2.fillConvexPoly(mask, np.int32(np.round(screen)), 255)
        frame[mask > 0] = warped[mask > 0]
    return frame


def main(output: str) -> None:
    surfaces = scene()
    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "20",
         "-pix_fmt", "yuv420p", output],
        stdin=subprocess.PIPE,
    )
    total = FPS * SECONDS
    for index in range(total):
        encoder.stdin.write(render(surfaces, index / total).tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise SystemExit("FFmpeg could not write the video.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "walkthrough.mp4")
