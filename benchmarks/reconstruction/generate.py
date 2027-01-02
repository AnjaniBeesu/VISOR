"""Generate original synthetic benchmark videos without external assets or GPU."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent


def texture(width, height, rng, textured):
    base = np.full((height, width, 3), 145, dtype=np.uint8)
    if textured:
        for scale in (8, 24, 64):
            grid = rng.integers(25, 230, (height // scale + 1, width // scale + 1, 3), dtype=np.uint8)
            pattern = grid.repeat(scale, axis=0).repeat(scale, axis=1)[:height, :width]
            base = ((base.astype(np.uint16) + pattern) // 2).astype(np.uint8)
    return base


def frames(sample):
    """Project three fixed-depth planes under horizontal camera translation."""
    width, height = sample["width"], sample["height"]
    count = sample["fps"] * sample["duration_seconds"]
    rng = np.random.default_rng(sample["seed"])
    textured = sample["texture"] == "textured"
    background = texture(width + 400, height, rng, textured)
    planes = [
        (texture(340, 300, rng, textured), 250, 170, 4.0, (85, 112, 155)),
        (texture(240, 210, rng, textured), 760, 350, 2.5, (170, 90, 65)),
    ]
    if not textured:
        for image, _, _, _, color in planes:
            image[:] = color
    for index in range(count):
        camera_x = sample["translation_m"] * (index / max(count - 1, 1) - 0.5)
        # Pinhole projection, f=900 pixels, rounded to integer pixels.
        offset = round(900 * camera_x / 8.0)
        frame = background[:, 200 + offset:200 + offset + width].copy()
        for image, x, y, depth, _ in planes:
            left = x - round(900 * camera_x / depth)
            h, w = image.shape[:2]
            frame[y:y + h, left:left + w] = image
        yield frame


def generate(sample, output_dir):
    path = output_dir / sample["filename"]
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite {path}")
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-f", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f'{sample["width"]}x{sample["height"]}',
        "-r", str(sample["fps"]), "-i", "-", "-an", "-c:v", "libx264",
        "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-threads", "2", "-movflags", "+faststart", str(path),
    ]
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
            for frame in frames(sample):
                process.stdin.write(frame.tobytes())
            process.stdin.close()
            if process.wait():
                raise RuntimeError("FFmpeg encoding failed")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def probe(path):
    result = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height,avg_frame_rate,nb_frames,codec_name:format=duration,size",
        "-of", "json", str(path),
    ], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    report = []
    for sample in manifest["samples"]:
        path = generate(sample, args.output)
        report.append({"filename": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                       "probe": probe(path)})
    (args.output / "generated-metadata.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
