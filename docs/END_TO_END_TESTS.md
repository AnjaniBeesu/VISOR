# End-to-end tests

## Running them

Needs Python 3.10 to 3.12 and FFmpeg with FFprobe on `PATH`. No COLMAP, Docker or GPU.

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest e2e
```

They are kept out of the default `python -m pytest` run, which needs no external tools.

## Test input and expected output

The video is generated during the run from FFmpeg's `testsrc2` test pattern, scrolled so that consecutive frames differ: 31 seconds, 1280×720, 15 fps, H.264 in MP4. Nothing is committed and there is no third-party footage.

| Case | Expected |
|---|---|
| Valid video | Job `completed`, progress 100, 20 to 62 frames, each served as JPEG, model downloads as a binary glTF with a mesh |
| Dense step fails | Job `failed` with the tool's message, model request returns 409 |
| 5 second video | Upload returns 422 and no job folder is left behind |

## What is real and what is not

| Stage | In these tests | Needs for a real run |
|---|---|---|
| Upload, job status, frame and model retrieval | real | CPU |
| FFprobe validation, FFmpeg frame extraction, frame filtering | real | CPU |
| Feature extraction, matching, sparse mapping, undistortion | **fake** | COLMAP, CPU is enough |
| Dense stereo (`patch_match_stereo`) | **fake** | COLMAP built with CUDA and an NVIDIA GPU |
| Stereo fusion, Poisson meshing | **fake** | Output of dense stereo |
| Open3D GLB export | real, on a fake sphere | CPU |

The fake is `backend/e2e/fake_colmap.py`. It writes the same sphere whatever the video shows.

**Passing these tests does not show that VISOR can reconstruct anything.** They check that the API and the worker connect the stages and report the result. No real dense reconstruction on a GPU has been recorded for this procedure, so the complete dense pipeline must not be reported as passing on the strength of it.

## Recorded run

Linux, AMD Ryzen 5 5600H, 7.1 GiB RAM, no NVIDIA GPU, Python 3.12.3, FFmpeg 6.1.1: 3 passed.
