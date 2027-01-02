# Google Colab Reconstruction Workflow (Manual)

This guide explains how to run VISOR's dense 3D reconstruction pipeline in **Google Colab** instead of requiring a local NVIDIA CUDA GPU.

## Zero-cost policy & runtime expectations

- **Zero-cost only:** Do **not** purchase Colab Pro, Colab Pro+, or pay-as-you-go compute units for VISOR.
- **Free GPU availability is not guaranteed:** Google Colab allocates free GPU runtimes (such as T4) dynamically and may deny or revoke GPU access at any time.
- **Session duration is not guaranteed:** Free Colab sessions have finite lifetimes and idle timeouts, and can disconnect mid-run.
- **No silent sparse fallback:** If no CUDA GPU is available, stop after preflight or sparse SfM experiments—never label a sparse point cloud as a completed dense reconstruction.

## Prerequisites

- A Google account for Google Colab (free tier).
- A walkthrough video meeting VISOR's input rules:
  - Format: `.mp4` or `.mov`
  - Duration: `30–120` seconds
  - Resolution: at least `720p` on the shorter edge
  - Frame rate: `15–60` FPS
  - Size: `<= 250 MB`
- (Optional) A VISOR `job_id` (32-character lowercase hex) if you want to import the result back into an existing VISOR job.

## Step-by-step workflow

1. **Open the notebook**
   - Upload or open `colab/VISOR_Colab_Reconstruction.ipynb` in Google Colab.
2. **Select a free GPU runtime (if available)**
   - In Colab: **Runtime → Change runtime type → T4 GPU**.
3. **Install dependencies & run preflight checks (Cells 1A & 1B)**
   - Installs `colmap`, `ffmpeg`, `open3d`, `opencv-python-headless`, and `numpy`.
   - Cell 1B (`check_preflight()`) verifies `nvidia-smi`, active GPU memory, `colmap`, `ffmpeg`, `ffprobe`, `colmap patch_match_stereo --help`, and Python imports.
   - If any check fails (for example, no GPU allocated or COLMAP missing CUDA PatchMatch support), the cell stops with an actionable error message.
4. **Configure workspace & input video (Cells 2A & 2B)**
   - Set `USE_GOOGLE_DRIVE = True` (recommended) to persist `state.json` and intermediate COLMAP outputs in Google Drive across session disconnects.
   - Optionally enter your VISOR `JOB_ID` (32-char hex); otherwise a standalone ID is generated.
   - Upload a video via Colab's file picker or set `VIDEO_PATH` to a file on Drive, then validate duration, resolution, FPS, and file size.
5. **Extract frames & run COLMAP stages (Cells 3 & 4)**
   - Extracts frames at 2 FPS and filters blurry/duplicate frames (`20–180` frames).
   - Runs `feature_extractor`, `sequential_matcher`, `mapper`, `image_undistorter`, `patch_match_stereo`, `stereo_fusion`, and `poisson_mesher`.
   - Each completed stage is recorded in `state.json`. If Colab disconnects, reconnect to a GPU runtime and re-run from Cell 1B—completed stages are skipped automatically when using persistent storage.
6. **Export GLB & package output (Cell 5)**
   - Transfers vertex colors from `fused.ply`, computes normals, simplifies meshes above 180,000 triangles, and exports `artifacts/reconstruction.glb`.
   - Packages `manifest.json` and `reconstruction.glb` into `artifacts/visor-output.zip` and triggers a browser download.
7. **Load the output into VISOR**
   - Upload `visor-output.zip` to your VISOR API job (`POST /api/jobs/{job_id}/output`) or inspect `reconstruction.glb` directly in a glTF/GLB viewer.

## Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| `No NVIDIA GPU detected (nvidia-smi not found)` | Runtime is CPU-only or free GPU quota unavailable | Switch to **T4 GPU** in Runtime settings, or wait and retry later (do not use paid plans). |
| `nvidia-smi failed to report an active GPU` | GPU runtime disconnected or reclaimed | Reconnect runtime and re-run preflight. |
| `COLMAP 'patch_match_stereo' is unavailable` | Installed COLMAP binary lacks CUDA support | Verify Colab CUDA/COLMAP build or use a CUDA-enabled COLMAP package. |
| Session disconnects during `patch_match_stereo` | Free Colab session timeout or memory limit | Enable `USE_GOOGLE_DRIVE = True` in Cell 2A so checkpoints in `state.json` are preserved, then reconnect and re-run. |
