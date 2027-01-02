"""Output package format definition, validation, and safe extraction for VISOR."""

from __future__ import annotations

import hashlib
import json
import re
import struct
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

PACKAGE_SCHEMA_VERSION = 1
MANIFEST_FILENAME = "manifest.json"
DEFAULT_MODEL_FILENAME = "reconstruction.glb"
MAX_PACKAGE_BYTES = 250 * 1024 * 1024
MAX_GLB_BYTES = 250 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
CHUNK_SIZE = 1024 * 1024

GLB_MAGIC = b"glTF"
GLB_VERSION = 2
GLB_HEADER_SIZE = 12

_HEX32_RE = re.compile(r"[a-f0-9]{32}")
_HEX64_RE = re.compile(r"[a-f0-9]{64}")


class OutputPackageError(Exception):
    """Raised when a reconstruction output package fails validation."""

    def __init__(self, detail: str, status_code: int = 422) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_glb_header(header: bytes, actual_size: int) -> None:
    """Verify the 12-byte glTF binary (GLB) header and declared total length."""
    if len(header) < GLB_HEADER_SIZE:
        raise OutputPackageError("Model file is too small to be a valid GLB.", status_code=422)

    magic, version, declared_length = struct.unpack("<4sII", header[:GLB_HEADER_SIZE])
    if magic != GLB_MAGIC:
        raise OutputPackageError(
            "Model file is not a valid binary GLB (invalid glTF magic header).",
            status_code=415,
        )
    if version != GLB_VERSION:
        raise OutputPackageError(
            f"Unsupported GLB version {version}. Expected glTF 2.0.",
            status_code=422,
        )
    if declared_length != actual_size:
        raise OutputPackageError(
            "GLB file is incomplete or corrupted (declared length does not match file size).",
            status_code=422,
        )


def validate_manifest(raw_manifest: bytes, expected_job_id: str) -> dict[str, Any]:
    """Parse and validate output package manifest metadata against the target job."""
    try:
        manifest = json.loads(raw_manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OutputPackageError("Output manifest is not valid UTF-8 JSON.", status_code=422) from exc

    if not isinstance(manifest, dict):
        raise OutputPackageError("Output manifest must be a JSON object.", status_code=422)

    if manifest.get("schema_version") != PACKAGE_SCHEMA_VERSION or isinstance(
        manifest.get("schema_version"), bool
    ):
        raise OutputPackageError(
            f"Unsupported output package schema_version. Expected {PACKAGE_SCHEMA_VERSION}.",
            status_code=422,
        )

    job_id = manifest.get("job_id")
    if not isinstance(job_id, str) or not _HEX32_RE.fullmatch(job_id):
        raise OutputPackageError("Output manifest has an invalid job_id.", status_code=422)
    if job_id != expected_job_id:
        raise OutputPackageError(
            f"Output package belongs to job '{job_id}', not '{expected_job_id}'.",
            status_code=422,
        )

    model_file = manifest.get("model_file")
    if (
        not isinstance(model_file, str)
        or not model_file
        or PurePosixPath(model_file).name != model_file
        or "\\" in model_file
        or model_file.startswith(".")
        or not model_file.lower().endswith(".glb")
    ):
        raise OutputPackageError(
            "Output manifest 'model_file' must be a safe top-level .glb filename.",
            status_code=422,
        )

    sha256 = manifest.get("sha256")
    if not isinstance(sha256, str) or not _HEX64_RE.fullmatch(sha256):
        raise OutputPackageError(
            "Output manifest 'sha256' must be a 64-character lowercase hex digest.",
            status_code=422,
        )

    size_bytes = manifest.get("size_bytes")
    if not _is_int(size_bytes) or size_bytes <= 0:
        raise OutputPackageError(
            "Output manifest 'size_bytes' must be a positive integer.",
            status_code=422,
        )
    if size_bytes > MAX_GLB_BYTES:
        raise OutputPackageError(
            f"Output model exceeds the {MAX_GLB_BYTES // (1024 * 1024)} MB limit.",
            status_code=413,
        )

    stats = manifest.get("stats")
    if stats is not None:
        if not isinstance(stats, dict):
            raise OutputPackageError("Output manifest 'stats' must be an object.", status_code=422)
        for key in ("vertices", "triangles", "points"):
            if key in stats and (not _is_int(stats[key]) or stats[key] < 0):
                raise OutputPackageError(
                    f"Output manifest 'stats.{key}' must be a non-negative integer.",
                    status_code=422,
                )

    source = manifest.get("source")
    if source is not None and (not isinstance(source, str) or not source.strip()):
        raise OutputPackageError("Output manifest 'source' must be a non-empty string.", status_code=422)

    return manifest


def _validate_zip_entry_name(name: str) -> None:
    if name.startswith("/") or "\\" in name or ".." in PurePosixPath(name).parts:
        raise OutputPackageError(
            f"Output package contains an unsafe archive path: '{name}'.",
            status_code=422,
        )


def inspect_and_extract_package(
    package_path: Path,
    expected_job_id: str,
    staging_dir: Path,
) -> dict[str, Any]:
    """Validate an output ZIP package and stage its verified GLB model."""
    package_hasher = hashlib.sha256()
    with package_path.open("rb") as pkg_file:
        while chunk := pkg_file.read(CHUNK_SIZE):
            package_hasher.update(chunk)
    package_sha256 = package_hasher.hexdigest()

    try:
        archive = zipfile.ZipFile(package_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise OutputPackageError(
            "Output package is not a valid ZIP archive or the transfer was incomplete.",
            status_code=422,
        ) from exc

    with archive:
        entries: dict[str, zipfile.ZipInfo] = {}
        for info in archive.infolist():
            _validate_zip_entry_name(info.filename)
            if not info.is_dir():
                entries[info.filename] = info

        if MANIFEST_FILENAME not in entries:
            raise OutputPackageError(
                "Output package is missing manifest.json.",
                status_code=422,
            )

        manifest_info = entries[MANIFEST_FILENAME]
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise OutputPackageError(
                "Output package manifest.json exceeds the maximum allowed size.",
                status_code=422,
            )

        try:
            raw_manifest = archive.read(MANIFEST_FILENAME)
        except (zipfile.BadZipFile, EOFError, zlib.error, RuntimeError) as exc:
            raise OutputPackageError(
                "Could not read manifest.json from output package (archive may be incomplete or corrupted).",
                status_code=422,
            ) from exc

        manifest = validate_manifest(raw_manifest, expected_job_id)
        model_file = manifest["model_file"]

        if model_file not in entries:
            raise OutputPackageError(
                f"Output package is missing declared model file '{model_file}'.",
                status_code=422,
            )

        model_info = entries[model_file]
        if model_info.file_size <= 0:
            raise OutputPackageError("Model file inside output package is empty.", status_code=422)
        if model_info.file_size > MAX_GLB_BYTES:
            raise OutputPackageError(
                f"Output model exceeds the {MAX_GLB_BYTES // (1024 * 1024)} MB limit.",
                status_code=413,
            )
        if model_info.file_size != manifest["size_bytes"]:
            raise OutputPackageError(
                "Model size does not match manifest size_bytes (transfer may be incomplete).",
                status_code=422,
            )

        staged_model_path = staging_dir / "reconstruction.glb.tmp"
        model_hasher = hashlib.sha256()
        actual_size = 0
        header = bytearray()

        try:
            with archive.open(model_file, "r") as src, staged_model_path.open("wb") as dst:
                while chunk := src.read(CHUNK_SIZE):
                    actual_size += len(chunk)
                    if actual_size > MAX_GLB_BYTES:
                        raise OutputPackageError(
                            f"Output model exceeds the {MAX_GLB_BYTES // (1024 * 1024)} MB limit.",
                            status_code=413,
                        )
                    if len(header) < GLB_HEADER_SIZE:
                        needed = GLB_HEADER_SIZE - len(header)
                        header.extend(chunk[:needed])
                    model_hasher.update(chunk)
                    dst.write(chunk)
        except OutputPackageError:
            raise
        except (zipfile.BadZipFile, EOFError, zlib.error, RuntimeError, OSError) as exc:
            raise OutputPackageError(
                "Output package model stream is corrupted or incomplete.",
                status_code=422,
            ) from exc

        if actual_size != manifest["size_bytes"]:
            raise OutputPackageError(
                "Extracted model size does not match manifest size_bytes.",
                status_code=422,
            )

        model_sha256 = model_hasher.hexdigest()
        if model_sha256 != manifest["sha256"]:
            raise OutputPackageError(
                "Model integrity check failed (SHA-256 mismatch).",
                status_code=422,
            )

        validate_glb_header(bytes(header), actual_size)

    return {
        "manifest": manifest,
        "model_tmp_path": staged_model_path,
        "model_sha256": model_sha256,
        "package_sha256": package_sha256,
        "size_bytes": actual_size,
    }


def build_output_package(
    glb_path: Path,
    job_id: str,
    output_zip_path: Path,
    *,
    source: str = "colab",
    stats: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Package a GLB file and generated manifest.json into a VISOR output ZIP."""
    if not _HEX32_RE.fullmatch(job_id):
        raise ValueError("job_id must be a 32-character lowercase hex string.")
    if not glb_path.is_file():
        raise FileNotFoundError(f"GLB file not found: {glb_path}")

    glb_bytes = glb_path.read_bytes()
    validate_glb_header(glb_bytes[:GLB_HEADER_SIZE], len(glb_bytes))

    manifest: dict[str, Any] = {
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "job_id": job_id,
        "model_file": DEFAULT_MODEL_FILENAME,
        "sha256": hashlib.sha256(glb_bytes).hexdigest(),
        "size_bytes": len(glb_bytes),
        "source": source,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if stats is not None:
        manifest["stats"] = stats

    output_zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_FILENAME, json.dumps(manifest, indent=2))
        archive.writestr(DEFAULT_MODEL_FILENAME, glb_bytes)

    return manifest
