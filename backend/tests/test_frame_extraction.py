"""Frame filtering, with FFmpeg replaced by small generated images."""

import cv2
import numpy as np
import pytest

from app import worker

rng = np.random.default_rng(0)


def sharp():
    """Random noise: sharp, and different every time."""
    return rng.integers(0, 256, (36, 64), dtype=np.uint8)


BLURRED = np.full((36, 64), 128, dtype=np.uint8)


@pytest.fixture
def extract(monkeypatch, tmp_path):
    """Runs extract_frames as if FFmpeg had written the given images."""

    def run_with(images):
        def ffmpeg(command, **kwargs):
            assert command[0] == "ffmpeg"
            for number, image in enumerate(images, start=1):
                path = command[-1] % number
                if image is None:
                    with open(path, "wb") as file:
                        file.write(b"not an image")
                else:
                    cv2.imwrite(path, image)

        monkeypatch.setattr(worker, "run", ffmpeg)
        return worker.extract_frames(tmp_path / "source.mp4", tmp_path / "frames")

    run_with.frames_dir = tmp_path / "frames"
    return run_with


def names(paths):
    return sorted(path.name for path in paths)


def test_keeps_sharp_distinct_frames(extract):
    kept = extract([sharp() for _ in range(20)])
    assert names(kept) == [f"frame_{n:05d}.jpg" for n in range(1, 21)]


def test_drops_blurred_repeated_and_unreadable_frames(extract):
    repeated = sharp()
    kept = extract([repeated, repeated, BLURRED, None] + [sharp() for _ in range(19)])

    dropped = {"frame_00002.jpg", "frame_00003.jpg", "frame_00004.jpg"}
    assert len(kept) == 20
    assert dropped.isdisjoint(names(kept))
    # COLMAP reads the whole folder, so dropped frames must be deleted too.
    assert names(extract.frames_dir.iterdir()) == names(kept)


def test_too_few_extracted_frames(extract):
    with pytest.raises(RuntimeError, match="Not enough frames"):
        extract([sharp() for _ in range(19)])


def test_too_few_usable_frames(extract):
    with pytest.raises(RuntimeError, match="Too few usable frames"):
        extract([sharp() for _ in range(19)] + [BLURRED] * 5)


def test_long_videos_are_thinned_to_180_frames(extract):
    kept = extract([sharp() for _ in range(200)])

    assert len(kept) == 180
    assert kept == sorted(kept)
    assert kept[0].name == "frame_00001.jpg"
    assert kept[-1].name == "frame_00200.jpg"
    assert names(extract.frames_dir.iterdir()) == names(kept)


def test_reused_directory_does_not_keep_stale_frames(extract):
    kept = extract([sharp() for _ in range(30)])
    assert len(kept) == 30

    second_kept = extract([sharp() for _ in range(20)])
    assert len(second_kept) == 20
    actual_kept = names(second_kept)
    expected_kept = [f"frame_{n:05d}.jpg" for n in range(1, 21)]
    assert actual_kept == expected_kept
    assert names(extract.frames_dir.iterdir()) == expected_kept


def test_reused_directory_rejects_insufficient_frames(extract):
    kept = extract([sharp() for _ in range(30)])
    assert len(kept) == 30

    with pytest.raises(RuntimeError, match="Not enough frames"):
        extract([sharp() for _ in range(15)])
