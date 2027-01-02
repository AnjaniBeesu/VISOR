"""Versioned reconstruction quality report, built from a job's recorded metadata.

A metric is either measured or unavailable. Unavailable metrics carry a null
value and a reason; they are never replaced by zero or by an estimate.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from .worker import STAGES

# Bump the major number when a field is removed or changes meaning, and the
# minor number when a field is added.
SCHEMA_VERSION = "1.0"

FRAME_METRICS = (
    "extracted", "rejected_unreadable", "rejected_blurry",
    "rejected_duplicate", "dropped_by_limit", "used",
)
SPARSE_METRICS = (
    "cameras", "registered_images", "points", "observations",
    "mean_track_length", "mean_observations_per_image", "mean_reprojection_error_px",
)
MODEL_METRICS = ("fused_points", "vertices", "triangles")


class Metric(BaseModel):
    status: Literal["measured", "unavailable"]
    value: int | float | None = None
    reason: str | None = None


class StageReport(BaseModel):
    name: str
    status: Literal["completed", "failed", "running", "not_run", "unknown"]
    started_at: str | None = None
    duration_seconds: Metric


class ReportWarning(BaseModel):
    code: Literal[
        "no_recorded_metrics", "job_not_finished", "job_failed", "stage_failed",
        "stage_incomplete", "stage_not_run", "statistics_unavailable", "unregistered_frames",
    ]
    message: str
    stage: str | None = None


class ReconstructionReport(BaseModel):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    job_id: str
    job_status: str
    processing_duration_seconds: Metric
    stages: list[StageReport]
    frames: dict[str, Metric]
    sparse_reconstruction: dict[str, Metric]
    model: dict[str, Metric]
    warnings: list[ReportWarning]


def _metric(value: Any, reason: str) -> Metric:
    if value is None:
        return Metric(status="unavailable", reason=reason)
    return Metric(status="measured", value=value)


def build_report(job: dict[str, Any]) -> ReconstructionReport:
    status = job.get("status", "unknown")
    finished = status in {"completed", "failed"}
    recorded = job.get("metrics")
    warnings: list[ReportWarning] = []

    def warn(code: str, message: str, stage: str | None = None) -> None:
        warnings.append(ReportWarning(code=code, message=message, stage=stage))

    if status == "failed":
        warn("job_failed", "The reconstruction failed. The job's 'error' field has the details.")
    elif not finished:
        warn("job_not_finished", f"The job is {status}, so this report is incomplete.")
    # A finished job with no records predates metric collection, so which of
    # its stages ran is unknown.
    unrecorded = recorded is None and finished
    if unrecorded:
        warn("no_recorded_metrics", "No metrics were recorded for this job.")
    recorded = recorded or {}

    stages = []
    for name in STAGES:
        record = recorded.get("stages", {}).get(name)
        if record is None:
            state = "unknown" if unrecorded else "not_run"
            reason = "No timing was recorded." if unrecorded else "The stage has not run."
            record = {}
        else:
            state = record["status"]
            reason = "The stage has not finished."
        stages.append(StageReport(
            name=name, status=state, started_at=record.get("started_at"),
            duration_seconds=_metric(record.get("duration_seconds"), reason),
        ))
        if state == "failed":
            warn("stage_failed", f"Stage '{name}' failed.", name)
        elif state == "running":
            warn("stage_incomplete", f"Stage '{name}' has not finished.", name)
        elif state == "not_run":
            warn("stage_not_run", f"Stage '{name}' has not run.", name)
    states = {stage.name: stage.status for stage in stages}

    def section(key: str, names: tuple[str, ...], stage: str, reason: str) -> dict[str, Metric]:
        values = recorded.get(key, {})
        if states[stage] != "completed":
            reason = f"Stage '{stage}' has no completed result."
        return {name: _metric(values.get(name), reason) for name in names}

    frames = section("frames", FRAME_METRICS, "frame_extraction", "Frame filtering did not record this count.")
    sparse = section("sparse", SPARSE_METRICS, "sparse_mapping", "COLMAP model_analyzer did not report this value.")
    model = section("model", MODEL_METRICS, "glb_export", "Open3D did not report this value.")

    if states["sparse_mapping"] == "completed" and any(m.value is None for m in sparse.values()):
        warn("statistics_unavailable", "Some COLMAP sparse statistics are unavailable.", "sparse_mapping")
    if states["glb_export"] == "completed" and any(m.value is None for m in model.values()):
        warn("statistics_unavailable", "Some Open3D model statistics are unavailable.", "glb_export")
    used, registered = frames["used"].value, sparse["registered_images"].value
    if used is not None and registered is not None and registered < used:
        warn("unregistered_frames",
             f"COLMAP registered {registered} of {used} frames in the selected model.", "sparse_mapping")

    return ReconstructionReport(
        job_id=job["job_id"],
        job_status=status,
        processing_duration_seconds=_metric(
            recorded.get("duration_seconds"),
            "Processing has not finished." if not finished else "No duration was recorded.",
        ),
        stages=stages,
        frames=frames,
        sparse_reconstruction=sparse,
        model=model,
        warnings=warnings,
    )
