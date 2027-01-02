# Pipeline verification

A run of the whole pipeline on a machine without an NVIDIA GPU. **Dense reconstruction did not run, so the pipeline from video to GLB is not verified.**

## Environment

Zorin OS 18.2, AMD Ryzen 5 5600H, 7.1 GiB RAM, no NVIDIA GPU. Image built from `backend/Dockerfile` (`colmap/colmap:latest`, COLMAP 4.3.0.dev0 with CUDA), limited to 4 CPUs and 5 GB of memory.

## Reproducing it

```bash
docker build -t visor-backend backend
docker run --rm -d --name visor-verify --cpus 4 --memory 5g -p 127.0.0.1:8000:8000 visor-backend
cd backend
python scripts/make_walkthrough.py walkthrough.mp4     # needs FFmpeg, NumPy, OpenCV
python scripts/verify_pipeline.py walkthrough.mp4
docker stop visor-verify
```

The video is rendered by the script: a textured room with three boxes, 36 seconds, 1280×720, 15 fps. It is synthetic, so results on real footage can differ.

## Recorded run

72 frames were extracted and all were used.

| Stage | Result | Started at (s) | Took about (s) |
|---|---|---|---|
| Upload, validation, frame extraction | completed | 0 | 3 |
| Feature extraction | completed | 3 | 48 |
| Feature matching | completed | 51 | 83 |
| Sparse mapping | completed | 134 | 297 |
| Image undistortion | completed | 431 | 2 |
| Dense stereo | **failed: no CUDA GPU** | 433 | 4 |
| Stereo fusion | **not run** | | |
| Poisson meshing of a reconstruction | **not run** | | |
| GLB export of a reconstruction | **not run** | | |

Sparse model from `colmap model_analyzer`: 1 camera, 72 registered images, 30238 points, 658235 observations, mean track length 21.77, mean reprojection error 0.361 px.

## Meshing, export and viewer, checked separately

`scripts/check_meshing.py` gives COLMAP's Poisson mesher and the worker's GLB export a synthetic sphere. Run it inside the image, from the repository root:

```bash
docker run --rm -v "$PWD/backend:/work" visor-backend sh -c 'cd /work && python scripts/check_meshing.py mesh'
```

It produced 63612 vertices and 127220 triangles in a 4.1 MB GLB, and that file showed as a coloured sphere in the browser viewer (headless Chrome with software WebGL). This says nothing about dense reconstruction.

## Integration failures found

| # | Failure | Reproduce | State |
|---|---|---|---|
| 1 | COLMAP 4 rejects `--SiftExtraction.use_gpu`, so every job failed at feature extraction | `python -m pytest tests/test_colmap_options.py`, or run the steps above on `main` | fixed |
| 2 | A job that fails for lack of CUDA tells the user to record a steadier video | `npx vitest run tests/frontend/job-status.test.js` | fixed |
| 3 | The exported GLB has no material. glTF's default material is fully metallic, so vertex colours look darker in the viewer | open a GLB from `check_meshing.py` | not changed |
| 4 | With the worker's default meshing settings, a sparse synthetic cloud of 20,000 points is trimmed to an empty mesh | remove the `--PoissonMeshing` options in `check_meshing.py` | not changed; not shown to affect dense clouds |
