# System Requirements

VISOR has two distinct runtime areas: the browser frontend and the reconstruction API. Requirements depend on which stages you intend to run. The figures below are practical guidance, not a guarantee that a particular video will reconstruct successfully.

## 1. Frontend development

| Item | Minimum practical setup | Recommended |
|---|---|---|
| Operating system | Windows, macOS or Linux with a supported Node.js runtime | Current 64-bit OS |
| Node.js | Node.js 18+ | Current Node.js LTS |
| Package manager | npm | npm bundled with Node.js |
| Memory | 4 GB available for frontend development | 8 GB or more |
| Browser | Recent Chromium, Firefox or Safari with WebGL | Recent Chrome, Edge or Firefox with WebGL |

Commands:

```bash
npm install
npm run dev
npm run build
```

The frontend uses Vite and Three.js. A compatible browser with WebGL support is needed to render interactive 3D content.

## 2. Backend and video preparation

| Item | Requirement / guidance |
|---|---|
| Python | Python 3 in the range supported by the pinned backend dependencies and base container image |
| Container runtime | Docker Engine or Docker Desktop with Docker Compose |
| FFmpeg | Required for video probing and frame extraction; installed in the backend Docker image |
| OpenCV | Installed from `backend/requirements.txt` |
| Open3D | Installed from `backend/requirements.txt` |
| Disk | Allow space for the source video, extracted frames, COLMAP database, point clouds, mesh and GLB output |
| RAM | 8 GB can be restrictive; use short/small experiments and avoid concurrent jobs |

The repository's backend dependencies are pinned in `backend/requirements.txt`. The Docker image is based on `colmap/colmap:latest`; because this tag can change over time, the exact operating-system and Python environment may change when the image is rebuilt. For reproducible releases, the base image should eventually be pinned to a tested version or digest.

## 3. Reconstruction hardware

### CPU-only systems

CPU-only machines can be used for:
- Frontend development.
- API and upload integration.
- Video metadata validation.
- Frame extraction and filtering.
- COLMAP feature extraction and matching as configured in the current worker.
- Small experiments that fit available memory.

CPU-only capability does not mean the current dense reconstruction pipeline can complete.

### Dense reconstruction with COLMAP

The current worker invokes COLMAP PatchMatch stereo for dense depth estimation. This stage expects a CUDA-enabled COLMAP build and a compatible NVIDIA GPU. An integrated GPU such as Intel Iris Xe does not provide the CUDA environment required by this workflow.

The repository does not currently define a verified minimum NVIDIA GPU model or VRAM amount. Requirements depend on image dimensions, number of frames and reconstruction settings. Do not publish a specific GPU/VRAM minimum until it has been benchmarked.

### Current development target

The project has been developed with a laptop in the following class:

- Intel Core i5 CPU.
- Intel Iris Xe integrated graphics.
- 8 GB system RAM.
- No NVIDIA CUDA GPU.

This is suitable for frontend work and lightweight preparation/integration experiments, but not for the current CUDA-based dense stereo stage.

## 4. Input video requirements

The API currently enforces these upload rules:

| Property | Current accepted range |
|---|---|
| Container / extension | MP4 or MOV |
| Duration | 30–120 seconds |
| File size | Maximum 250 MB |
| Resolution | At least 720 pixels on the shorter image dimension |
| Frame rate | 15–60 FPS |

Meeting these checks does not guarantee a successful reconstruction. Results also depend on scene texture, lighting, camera motion, overlap, motion blur, reflective surfaces and dynamic objects.

## 5. Optional Google Colab workflow

A manually started Google Colab GPU runtime is the intended zero-cost option for dense reconstruction when a free GPU is offered. It is not implemented as an automated VISOR integration yet, and free GPU access is not guaranteed. A disconnected session can interrupt processing.

Do not assume Colab is a persistent backend or promise a processing time based on it.

## 6. Verify your environment

Useful checks:

```bash
node --version
npm --version
docker --version
docker compose version
```

After starting the API, inspect:

```text
http://localhost:8000/api/health
```

The health endpoint checks whether the API can find COLMAP, FFmpeg and FFprobe. Hardware checks run separately on demand.

### Local capability report

Run the following in the same Python environment as the worker. It prints JSON without starting the API, uploading a video or running reconstruction.

```bash
cd backend
python -m app.capabilities
```

For a running Compose service, use `docker compose exec visor-api python -m app.capabilities` from the project root. A GPU visible on the host may be hidden inside the container.

| Field | Meaning |
|---|---|
| `system` | OS, CPU architecture, logical CPU count and available memory in bytes. Memory uses Linux `MemAvailable` from `/proc/meminfo` and may reflect host memory rather than a container limit. Unavailable fields are `null`. |
| `tools` | Whether FFmpeg and FFprobe respond to `-version` and COLMAP responds to `-h`. For `cv2`, `numpy` and `open3d`, checks whether Python can locate each module without loading it. |
| `gpu.nvidia_smi_count` | Number of GPUs listed by `nvidia-smi`, or `null` when the utility is unavailable or the result is unknown. |
| `gpu.cuda_available` | Whether the CUDA driver initializes and enumerates a device in a separate process. A missing driver or zero devices gives `false`. A failed or inconclusive probe gives `null`. |
| `colmap.cuda_build` | CUDA support reported in the COLMAP build banner. An unrecognized banner gives `null`. |
| `colmap.missing_commands` | Worker commands absent from the COLMAP help listing. An empty list means all were found. An unavailable listing gives `null`. |

Each key in `stages` checks its own prerequisites, assuming the inputs for that stage already exist.

| Stage | Checks |
|---|---|
| `video_preparation` | FFprobe, FFmpeg, OpenCV and NumPy |
| `sparse_reconstruction` | COLMAP feature extraction, sequential matching, mapping and model analysis |
| `dense_stereo` | A visible CUDA device, a CUDA-enabled COLMAP build, image undistortion, PatchMatch stereo and fusion |
| `mesh_export` | COLMAP Poisson meshing, Open3D and NumPy |

A stage returns `true` when all listed checks pass, `false` when a prerequisite is missing and `null` when a check is inconclusive and none failed. Each subprocess has a five-second timeout. For example, a CPU-only machine can report `sparse_reconstruction: true` and `dense_stereo: false`. The worker still runs the entire pipeline. These checks cannot establish driver compatibility with a specific build, sufficient memory for a video or reconstruction quality.

For the full component and compute flow, see [Architecture](ARCHITECTURE.md). For environment variables, see [Environment Configuration](ENVIRONMENT.md).
