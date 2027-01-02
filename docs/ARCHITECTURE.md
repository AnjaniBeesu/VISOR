# VISOR Architecture

## 1. Overview

VISOR is an experimental video-to-3D reconstruction application. Its intended flow is:

`Video input → validation → frame extraction and filtering → Structure-from-Motion → dense reconstruction → mesh processing → GLB export → browser viewer`.

The repository currently contains a Vite/Three.js frontend and a FastAPI reconstruction API. The dense pipeline is compute-intensive and currently runs in the API worker; the planned Google Colab hand-off is not implemented.

## 2. High-level components

| Component | Technology | Responsibility |
|---|---|---|
| Browser application | Vite, JavaScript | User interface, video upload and job status display |
| 3D viewer | Three.js, GLTFLoader, OrbitControls | Load and interact with completed GLB files |
| API | FastAPI, Uvicorn | Accept uploads, validate videos, create jobs and expose job status/artifacts |
| Video inspection | FFmpeg / ffprobe | Read video metadata and extract frames |
| Frame filtering | OpenCV, NumPy | Reject blurry and near-duplicate frames |
| Sparse reconstruction | COLMAP | Feature extraction, sequential matching and camera/scene estimation |
| Dense reconstruction | COLMAP | Image undistortion, PatchMatch stereo and stereo fusion |
| Surface processing | COLMAP, Open3D | Poisson meshing, vertex colour processing and geometry reduction |
| Packaging | Docker Compose | Build and run the API container locally |

## 3. Request and processing flow

1. The browser sends a video as multipart field `video` to `POST /api/jobs`.
2. The API accepts MP4 and MOV extensions, streams the upload to a per-job directory and enforces a 250 MB limit.
3. The API uses ffprobe to inspect duration, resolution and frame rate. The current validation rules require 30–120 seconds, at least 720 pixels on the shorter image dimension, and 15–60 FPS.
4. The API creates job metadata and submits the reconstruction worker to a local thread pool.
5. The worker extracts frames with FFmpeg, then uses OpenCV to reject unreadable, blurry and near-duplicate frames. To compare each grayscale thumbnail with the last one kept, it subtracts the median pixel difference before measuring the mean absolute difference. This prevents a uniform brightness change from counting as a new view. At least 20 usable frames are required, and the set is capped at 180.
6. COLMAP performs SIFT feature extraction, sequential matching and sparse mapping.
7. COLMAP undistorts images, computes dense depth maps using PatchMatch stereo, fuses depth maps and generates a Poisson mesh.
8. Open3D processes the mesh, transfers point-cloud colours to vertices where available, computes normals and simplifies large meshes.
9. The worker exports a GLB file and writes final job metadata.
10. The browser polls job status, displays extracted frame previews and loads the completed GLB with Three.js.

## 4. API surface

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | API and executable availability check |
| POST | `/api/jobs` | Upload and queue a video reconstruction job |
| GET | `/api/jobs/{job_id}` | Read job status, progress, frames, artifacts and error |
| GET | `/api/jobs/{job_id}/report` | Read the versioned reconstruction quality report |
| GET | `/api/jobs/{job_id}/frames/{frame_name}` | Retrieve an extracted JPEG frame |
| GET | `/api/jobs/{job_id}/model` | Download the completed GLB model |

The API currently stores job metadata and artifacts on local disk under `VISOR_DATA_DIR`. This is suitable for local experiments, not a horizontally scaled or multi-user production deployment.

## 5. Reconstruction quality report

`GET /api/jobs/{job_id}/report` is built from the job's metadata and can be read at any time, including while a job runs or after it fails. The schema is defined in [`backend/app/report.py`](../backend/app/report.py) and appears in the API's `/openapi.json`.

`schema_version` is currently `1.0`. The major number changes when a field is removed or changes meaning; the minor number changes when a field is added.

| Field | Contents |
|---|---|
| `job_id`, `job_status` | The job the report describes |
| `processing_duration_seconds` | Worker time from start to completion or failure; excludes time spent queued |
| `stages` | Status (`completed`, `failed`, `running`, `not_run` or `unknown`), start time and duration of each pipeline stage |
| `frames` | Frames extracted, rejected (unreadable, blurry, duplicate), dropped by the 180-frame limit and used |
| `sparse_reconstruction` | `colmap model_analyzer` statistics for the selected sparse model |
| `model` | Open3D counts: fused points, and vertices and triangles of the exported mesh |
| `warnings` | `code`, `message` and, where relevant, `stage` |

Every metric has the form `{"status": "measured", "value": 42, "reason": null}` or `{"status": "unavailable", "value": null, "reason": "..."}`. A measured zero is a real zero. Missing values are never estimated or filled in.

Jobs finished before metrics were recorded report their stages as `unknown`. A job interrupted by a server restart stays `processing`, so its report shows the last stage as `running` with no duration. The report describes what the pipeline did; it does not measure geometric accuracy.

## 6. Configuration

See [Environment Configuration](ENVIRONMENT.md) and [.env.example](../.env.example).

- `VITE_API_BASE_URL`: frontend API base URL; Vite exposes this variable to browser code.
- `VISOR_DATA_DIR`: backend directory for job data; defaults to `/data/jobs`.
- `VISOR_WORKERS`: local worker thread-pool size; defaults to `1`.
- `VISOR_CORS_ORIGINS`: comma-separated allowed browser origins. The current Compose file sets a wildcard; deployments should restrict this to trusted origins.

## 7. Compute and hardware boundary

COLMAP feature extraction and matching are configured to use CPU SIFT in the current worker. Dense PatchMatch stereo is invoked without a CPU fallback configuration and the Docker image/build must provide compatible CUDA support and an NVIDIA GPU. The repository's current Docker Compose configuration does not configure GPU device access. Therefore, a successful API build or health check does not demonstrate that dense reconstruction can complete on a given machine.

The intended future architecture separates lightweight local preparation from optional remote GPU reconstruction. A manually started Google Colab workflow is a proposal only; the notebook, transfer mechanism and automated hand-off are not implemented.

## 8. Current limitations and trust boundaries

- Uploaded files are untrusted input. The API has basic extension, size and media metadata checks but is not hardened for public multi-user exposure.
- Job data is stored on local disk; there is no user authentication, tenant isolation or retention policy.
- Worker execution is in-process and is not durable across container restarts.
- The API has no production queue, rate limiting or resource quota system.
- Dense reconstruction requires compatible compute and may fail when CUDA is unavailable.
- Monocular video reconstruction has scale ambiguity; output dimensions are not guaranteed to be metrically accurate.
- Dynamic objects, reflective surfaces, low-texture areas and rapid camera movement can reduce reconstruction quality.
- The browser viewer loads completed GLB artifacts; it does not itself perform reconstruction.

## 9. Architecture change guidelines

When changing a component, document:
- Its inputs and outputs.
- Runtime and hardware assumptions.
- Failure modes and user-visible errors.
- Tests or reproducible validation steps.
- Any changes to API routes, environment variables or artifact formats.

Do not describe a planned component as implemented until the code exists and has been tested.
