"""Portable, bounded reconstruction input archives. No source video is included."""
from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

MAX_FRAMES = 180
MAX_FRAME_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 256 * 1024
FRAME_NAME = re.compile(r"frames/frame_[0-9]{5}\.(jpg|png)")
SOURCE_NAME = re.compile(r"frame_[0-9]{5}\.(jpg|png)")
PositiveInt = Annotated[int, Field(gt=0)]
PositiveFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class VideoMetadata(StrictModel):
    width: PositiveInt
    height: PositiveInt
    fps: PositiveFloat
    duration_seconds: PositiveFloat


class CameraMetadata(StrictModel):
    model: Literal["SIMPLE_PINHOLE", "PINHOLE", "SIMPLE_RADIAL", "RADIAL", "OPENCV"]
    # Intrinsics in COLMAP parameter order, in pixels.
    params: list[float]

    @model_validator(mode="after")
    def check_params(self):
        count = {"SIMPLE_PINHOLE": 3, "PINHOLE": 4, "SIMPLE_RADIAL": 4, "RADIAL": 5, "OPENCV": 8}
        if len(self.params) != count[self.model] or not all(math.isfinite(p) for p in self.params):
            raise ValueError("Invalid camera parameters for model")
        if self.params[0] <= 0 or (self.model in ("PINHOLE", "OPENCV") and self.params[1] <= 0):
            raise ValueError("Focal lengths must be positive")
        return self


class ReconstructionConfig(StrictModel):
    max_image_size: PositiveInt = 1600
    max_num_features: PositiveInt = 8192
    sequential_overlap: PositiveInt = 10


class FrameEntry(StrictModel):
    path: str
    size_bytes: Annotated[int, Field(gt=0, le=MAX_FRAME_BYTES)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class PackageManifest(StrictModel):
    version: Literal[1]
    video: VideoMetadata
    camera: CameraMetadata
    config: ReconstructionConfig
    frames: Annotated[list[FrameEntry], Field(min_length=1, max_length=MAX_FRAMES)]

    @model_validator(mode="after")
    def check_frames(self):
        paths = [f.path for f in self.frames]
        if len(set(paths)) != len(paths) or not all(FRAME_NAME.fullmatch(p) for p in paths):
            raise ValueError("Frame paths must be unique, safe package-relative paths")
        if sum(f.size_bytes for f in self.frames) > MAX_TOTAL_BYTES:
            raise ValueError("Package exceeds size limit")
        return self


class PackageError(ValueError):
    """Invalid or incomplete reconstruction input."""


def _image_signature(data: bytes, suffix: str) -> bool:
    return data.startswith(b"\xff\xd8\xff") if suffix == ".jpg" else data.startswith(b"\x89PNG\r\n\x1a\n")


def create_package(job_dir: Path, selected_frames: list[str], video: dict, camera: dict,
                   config: dict, destination: Path) -> PackageManifest:
    """Package explicitly selected frames from job_dir/frames into a new ZIP."""
    if not 1 <= len(selected_frames) <= MAX_FRAMES or len(set(selected_frames)) != len(selected_frames):
        raise PackageError("Select between 1 and 180 distinct frames")
    entries, contents = [], []
    total = 0
    if (job_dir / "frames").is_symlink():
        raise PackageError("Frame directory must not be a symlink")
    root = (job_dir / "frames").resolve()
    for i, name in enumerate(selected_frames, 1):
        if not isinstance(name, str) or not SOURCE_NAME.fullmatch(name):
            raise PackageError("Invalid selected frame name")
        path = root / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != root:
            raise PackageError(f"Missing or unsafe frame: {name}")
        if path.stat().st_size > MAX_FRAME_BYTES:
            raise PackageError("Frame exceeds size limit")
        with path.open("rb") as stream:
            data = stream.read(MAX_FRAME_BYTES + 1)
        total += len(data)
        if not data or len(data) > MAX_FRAME_BYTES or total > MAX_TOTAL_BYTES:
            raise PackageError("Invalid frame size or package exceeds size limit")
        if not _image_signature(data, path.suffix):
            raise PackageError(f"Invalid image signature: {name}")
        member = f"frames/frame_{i:05d}{path.suffix}"
        entries.append(FrameEntry(path=member, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
        contents.append((member, data))
    try:
        manifest = PackageManifest(version=1, video=video, camera=camera, config=config, frames=entries)
    except ValidationError as exc:
        raise PackageError("Invalid package metadata") from exc
    destination = Path(destination)
    # Exclusive creation prevents overwriting an existing archive.
    with destination.open("xb") as output:
        try:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("manifest.json", manifest.model_dump_json(indent=2))
                for name, data in contents:
                    archive.writestr(name, data)
        except Exception:
            output.close()
            destination.unlink(missing_ok=True)
            raise
    return manifest


def _read_package(path: Path, output_dir: Path | None = None) -> PackageManifest:
    try:
        if Path(path).stat().st_size > MAX_TOTAL_BYTES + MAX_MANIFEST_BYTES + 1024 * 1024:
            raise PackageError("Archive exceeds size limit")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            names = [m.filename for m in members]
            if len(members) > MAX_FRAMES + 1 or len(set(names)) != len(names):
                raise PackageError("Too many or duplicate archive entries")
            if "manifest.json" not in names:
                raise PackageError("Missing manifest.json")
            for m in members:
                if (m.filename != "manifest.json" and not FRAME_NAME.fullmatch(m.filename)) or m.is_dir():
                    raise PackageError("Unsafe or unexpected archive path")
                mode = m.external_attr >> 16
                if m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise PackageError("Unsupported compression method")
                if stat.S_ISLNK(mode) or m.flag_bits & 1:
                    raise PackageError("Links and encrypted entries are not supported")
                limit = MAX_MANIFEST_BYTES if m.filename == "manifest.json" else MAX_FRAME_BYTES
                if m.file_size > limit:
                    raise PackageError("Archive entry exceeds size limit")
            if sum(m.file_size for m in members) > MAX_TOTAL_BYTES + MAX_MANIFEST_BYTES:
                raise PackageError("Archive exceeds size limit")
            manifest = PackageManifest.model_validate_json(archive.read("manifest.json"))
            if set(names) != {"manifest.json", *(f.path for f in manifest.frames)}:
                raise PackageError("Missing or unexpected frame files")
            for frame in manifest.frames:
                info = archive.getinfo(frame.path)
                if info.file_size != frame.size_bytes:
                    raise PackageError(f"Size mismatch: {frame.path}")
                data = archive.read(frame.path)
                if hashlib.sha256(data).hexdigest() != frame.sha256:
                    raise PackageError(f"Checksum mismatch: {frame.path}")
                if not _image_signature(data, Path(frame.path).suffix):
                    raise PackageError(f"Invalid image signature: {frame.path}")
                if output_dir is not None:
                    target = output_dir / frame.path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
            if output_dir is not None:
                (output_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
            return manifest
    except PackageError:
        raise
    except (zipfile.BadZipFile, ValidationError, KeyError, RuntimeError, OSError, EOFError, ValueError, NotImplementedError, zlib.error) as exc:
        raise PackageError("Invalid or unreadable reconstruction package") from exc


def validate_package(path: Path) -> PackageManifest:
    """Validate the manifest, archive members, sizes, signatures and hashes."""
    return _read_package(path)


def extract_package(path: Path, destination: Path) -> PackageManifest:
    """Validate while extracting to a new directory. Never overwrite existing data."""
    destination = Path(destination)
    if destination.exists():
        raise PackageError("Extraction destination already exists")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / "package"
        staged.mkdir()
        manifest = _read_package(path, staged)
        staged.rename(destination)
    return manifest
