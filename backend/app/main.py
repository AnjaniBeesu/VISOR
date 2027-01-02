from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .output_package import MAX_PACKAGE_BYTES, OutputPackageError, inspect_and_extract_package
from .worker import run_reconstruction

DATA_DIR = Path(os.getenv("VISOR_DATA_DIR", "/data/jobs"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MAX_BYTES = 250 * 1024 * 1024
MIN_SECONDS = 30.0
MAX_SECONDS = 120.0
ALLOWED_EXTENSIONS = {".mp4", ".mov"}
executor = ThreadPoolExecutor(max_workers=int(os.getenv("VISOR_WORKERS", "1")))

app = FastAPI(title="VISOR Reconstruction API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("VISOR_CORS_ORIGINS", "*").split(","),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class JobCreateResponse(BaseModel):
    job_id: str
    status: str
    message: str


class OutputImportResponse(BaseModel):
    job_id: str
    status: str
    duplicate: bool
    message: str
    artifacts: dict[str, Any]


def read_job(job_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(status_code=404, detail="Reconstruction job not found.")
    folder = DATA_DIR / job_id
    metadata = folder / "job.json"
    if not metadata.exists():
        raise HTTPException(status_code=404, detail="Reconstruction job not found.")
    return json.loads(metadata.read_text())


def write_job(job_id: str, data: dict[str, Any]) -> None:
    folder = DATA_DIR / job_id
    temp = folder / "job.json.tmp"
    temp.write_text(json.dumps(data, indent=2))
    temp.replace(folder / "job.json")


def probe_video(path: Path) -> dict[str, Any]:
    command = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate:"
        "format=duration,format_name",
        "-of", "json", str(path),
    ]

    result = subprocess.run(command, capture_output=True, text=True, timeout=30)

    if result.returncode != 0:
        raise ValueError("The uploaded file is not a readable video.")

    try:
        data = json.loads(result.stdout)

        if not isinstance(data, dict):
            raise ValueError("Invalid video metadata.")

        streams = data.get("streams")
        if not isinstance(streams, list) or not streams:
            raise ValueError("No video stream was found.")

        stream = streams[0]
        format_data = data.get("format")

        if not isinstance(stream, dict) or not isinstance(format_data, dict):
            raise ValueError("Video metadata is incomplete.")

        format_name = format_data.get("format_name", "")
        supported_formats = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}

        if not isinstance(format_name, str):
            raise ValueError("Video container information is invalid.")

        if not supported_formats.intersection(format_name.split(",")):
            raise ValueError("The uploaded file must contain an MP4 or MOV video.")

        duration = float(format_data["duration"])
        width = int(stream["width"])
        height = int(stream["height"])

        rate = stream.get("avg_frame_rate") or stream.get("r_frame_rate", "0/1")
        numerator, denominator = rate.split("/")
        numerator = float(numerator)
        denominator = float(denominator)
        fps = numerator / denominator if denominator != 0 else 0.0

    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("FFprobe returned incomplete or invalid video metadata.") from exc

    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video duration is invalid.")

    if width <= 0 or height <= 0:
        raise ValueError("Video dimensions are invalid.")

    if not math.isfinite(fps) or fps < 0:
        raise ValueError("Video frame rate is invalid.")

    return {
        "duration_seconds": round(duration, 2),
        "width": width,
        "height": height,
        "fps": round(fps, 2),
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "engine": "COLMAP + OpenCV + Open3D",
        "colmap_available": shutil.which("colmap") is not None,
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "ffprobe_available": shutil.which("ffprobe") is not None,
    }


@app.post("/api/jobs", response_model=JobCreateResponse)
async def create_job(video: UploadFile = File(...)) -> JobCreateResponse:
    filename = Path(video.filename or "upload.mp4")
    if filename.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload an MP4 or MOV video.")
    job_id = uuid.uuid4().hex
    folder = DATA_DIR / job_id
    folder.mkdir(parents=True)
    input_path = folder / f"source{filename.suffix.lower()}"
    size = 0
    try:
        with input_path.open("wb") as output:
            while chunk := await video.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(status_code=413, detail="Video exceeds the 250 MB limit.")
                output.write(chunk)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        await video.close()

    if size == 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        metadata = probe_video(input_path)
    except OSError as exc:
        # FFprobe is a server dependency. If it cannot be launched, this is
        # an infrastructure problem rather than an invalid uploaded video.
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(
            status_code=503,
            detail="Video validation is unavailable because FFprobe could not be started.",
        ) from exc
    except (ValueError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    duration = metadata["duration_seconds"]
    if duration < MIN_SECONDS or duration > MAX_SECONDS:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=422, detail=f"Video duration must be between 30 and 120 seconds. Detected {duration:.1f}s.")
    if min(metadata["width"], metadata["height"]) < 720:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Video resolution must be at least 720p.")
    if metadata["fps"] < 15 or metadata["fps"] > 60:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Video frame rate must be between 15 and 60 FPS.")

    job = {
        "job_id": job_id, "status": "queued", "progress": 2,
        "stage": "Queued for reconstruction", "message": "Video validated. Waiting for a reconstruction worker.",
        "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "filename": filename.name, "file_size_bytes": size, "video": metadata,
        "frames": [], "artifacts": {}, "error": None,
    }
    write_job(job_id, job)
    executor.submit(run_reconstruction, job_id, input_path, folder, write_job)
    return JobCreateResponse(job_id=job_id, status="queued", message="Video accepted and reconstruction queued.")


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    return read_job(job_id)


@app.get("/api/jobs/{job_id}/frames/{frame_name}")
def get_frame(job_id: str, frame_name: str) -> FileResponse:
    read_job(job_id)
    if Path(frame_name).name != frame_name or not frame_name.endswith(".jpg"):
        raise HTTPException(status_code=400, detail="Invalid frame name.")
    path = DATA_DIR / job_id / "frames" / frame_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Frame not found.")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/model")
def get_model(job_id: str) -> FileResponse:
    job = read_job(job_id)
    model_path = job.get("artifacts", {}).get("model")
    if job.get("status") != "completed" or not model_path:
        raise HTTPException(status_code=409, detail="The 3D model is not ready yet.")
    path = DATA_DIR / job_id / model_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Model artifact is missing.")
    return FileResponse(path, media_type="model/gltf-binary", filename="visor-reconstruction.glb")


@app.post("/api/jobs/{job_id}/output", response_model=OutputImportResponse)
async def import_job_output(job_id: str, package: UploadFile = File(...)) -> OutputImportResponse:
    job = read_job(job_id)
    if job.get("status") == "processing":
        await package.close()
        raise HTTPException(
            status_code=409,
            detail="Cannot import output while local reconstruction is actively processing.",
        )

    filename = Path(package.filename or "output.zip")
    if filename.suffix.lower() != ".zip":
        await package.close()
        raise HTTPException(status_code=415, detail="Upload a .zip reconstruction output package.")

    folder = DATA_DIR / job_id
    staging_dir = Path(tempfile.mkdtemp(prefix=".import-", dir=folder))
    package_path = staging_dir / "package.zip"
    size = 0

    try:
        with package_path.open("wb") as output:
            while chunk := await package.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_PACKAGE_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Output package exceeds the {MAX_PACKAGE_BYTES // (1024 * 1024)} MB limit.",
                    )
                output.write(chunk)

        if size == 0:
            raise HTTPException(status_code=400, detail="The uploaded output package is empty.")

        try:
            result = inspect_and_extract_package(package_path, job_id, staging_dir)
        except OutputPackageError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        existing_artifacts = job.get("artifacts") or {}
        existing_model = existing_artifacts.get("model")
        if (
            job.get("status") == "completed"
            and existing_model
            and (folder / existing_model).is_file()
        ):
            if existing_artifacts.get("model_sha256") == result["model_sha256"]:
                return OutputImportResponse(
                    job_id=job_id,
                    status="completed",
                    duplicate=True,
                    message="Output package was already imported for this job.",
                    artifacts=existing_artifacts,
                )
            raise HTTPException(
                status_code=409,
                detail="This job already has a different completed 3D model.",
            )

        artifacts_dir = folder / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        os.replace(result["model_tmp_path"], artifacts_dir / "reconstruction.glb")

        manifest_tmp = artifacts_dir / "manifest.json.tmp"
        manifest_tmp.write_text(json.dumps(result["manifest"], indent=2))
        manifest_tmp.replace(artifacts_dir / "manifest.json")

        updated_artifacts: dict[str, Any] = {
            **existing_artifacts,
            "model": "artifacts/reconstruction.glb",
            "manifest": "artifacts/manifest.json",
            "model_sha256": result["model_sha256"],
            "package_sha256": result["package_sha256"],
            "size_bytes": result["size_bytes"],
            "source": result["manifest"].get("source", "external"),
        }
        if result["manifest"].get("stats") is not None:
            updated_artifacts["stats"] = result["manifest"]["stats"]

        updated_job = {
            **job,
            "status": "completed",
            "progress": 100,
            "stage": "Reconstruction complete",
            "message": "Reconstruction output imported and ready to explore.",
            "error": None,
            "artifacts": updated_artifacts,
        }
        write_job(job_id, updated_job)

        return OutputImportResponse(
            job_id=job_id,
            status="completed",
            duplicate=False,
            message="Reconstruction output imported successfully.",
            artifacts=updated_artifacts,
        )
    finally:
        await package.close()
        shutil.rmtree(staging_dir, ignore_errors=True)
