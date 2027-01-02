import json
import zipfile

import pytest

from app.input_package import PackageError, create_package, extract_package, validate_package

VIDEO = {"width": 1280, "height": 720, "fps": 30.0, "duration_seconds": 45.0}
CAMERA = {"model": "SIMPLE_PINHOLE", "params": [900.0, 640.0, 360.0]}
JPEG = b"\xff\xd8\xfftest-frame"


@pytest.fixture
def prepared(tmp_path):
    frames = tmp_path / "frames"
    frames.mkdir()
    (frames / "frame_00012.jpg").write_bytes(JPEG)
    return tmp_path


def build(job, **overrides):
    args = dict(job_dir=job, selected_frames=["frame_00012.jpg"], video=VIDEO,
                camera=CAMERA, config={}, destination=job / "input.zip")
    args.update(overrides)
    return create_package(**args)


def test_roundtrip(prepared):
    manifest = build(prepared)
    assert validate_package(prepared / "input.zip") == manifest
    assert extract_package(prepared / "input.zip", prepared / "out") == manifest
    assert (prepared / "out/frames/frame_00001.jpg").read_bytes() == JPEG
    with zipfile.ZipFile(prepared / "input.zip") as archive:
        assert set(archive.namelist()) == {"manifest.json", "frames/frame_00001.jpg"}
    with pytest.raises(PackageError):
        extract_package(prepared / "input.zip", prepared / "out")
    with pytest.raises(FileExistsError):
        build(prepared)


@pytest.mark.parametrize("names", [["frame_00013.jpg"], ["../source.mp4"],
                                    ["frame_00012.jpg"] * 2, []])
def test_missing_or_unsafe_selection(prepared, names):
    with pytest.raises(PackageError):
        build(prepared, selected_frames=names)
    assert not (prepared / "input.zip").exists()


@pytest.mark.parametrize("overrides", [
    {"video": {**VIDEO, "fps": -1}},
    {"video": {**VIDEO, "source": "/private/source.mp4"}},
    {"camera": {"model": "SIMPLE_PINHOLE", "params": [1.0]}},
    {"config": {"token": "secret"}},
    {"config": {"max_image_size": 0}},
])
def test_invalid_metadata(prepared, overrides):
    with pytest.raises(PackageError):
        build(prepared, **overrides)


def rewrite(src, dest, transform):
    with zipfile.ZipFile(src) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    transform(members)
    with zipfile.ZipFile(dest, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)


@pytest.mark.parametrize("damage", ["missing", "hash", "metadata", "traversal", "extra", "version"])
def test_reject_damaged_archives(prepared, damage):
    build(prepared)
    def corrupt(members):
        frame = "frames/frame_00001.jpg"
        if damage == "missing":
            del members[frame]
        elif damage == "hash":
            members[frame] = JPEG[:-1] + b"x"
        elif damage == "metadata":
            members["manifest.json"] = b"{bad"
        elif damage == "traversal":
            members["../escape.jpg"] = JPEG
        elif damage == "extra":
            members["source.mp4"] = b"private"
        else:
            data = json.loads(members["manifest.json"])
            data["version"] = 2
            members["manifest.json"] = json.dumps(data).encode()
    bad = prepared / "bad.zip"
    rewrite(prepared / "input.zip", bad, corrupt)
    with pytest.raises(PackageError):
        validate_package(bad)
    with pytest.raises(PackageError):
        extract_package(bad, prepared / "out")
    assert not (prepared / "out").exists()


def test_corrupt_zip(prepared):
    bad = prepared / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(PackageError):
        validate_package(bad)


def test_symlink_frame(prepared):
    (prepared / "frames/frame_00013.jpg").symlink_to(prepared / "frames/frame_00012.jpg")
    with pytest.raises(PackageError):
        build(prepared, selected_frames=["frame_00013.jpg"])
