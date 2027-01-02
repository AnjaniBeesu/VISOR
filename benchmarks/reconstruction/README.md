# Reconstruction benchmark dataset (v1)

VISOR-43 provides three original synthetic input videos for repeatable
preparation and reconstruction experiments, separate from the
[GLB sample gallery](../../docs/SAMPLE_GALLERY.md). These are not real captures.

## Capture conditions

All clips are 1280 × 720, 15 FPS, 32 seconds (480 frames), H.264 MP4 without audio.
The renderer projects three front-facing planes at nominal depths 8, 4 and
2.5 m with a 900-pixel focal length, fixed orientation, constant lighting,
integer pixel rounding and depth-dependent horizontal shifts. The translating
clips use the same 0.8 m lateral displacement.

| Sample | Variation | Intended experiment |
| --- | --- | --- |
| textured-translation | Seeded multi-scale textures, lateral motion | Feature extraction and parallax baseline |
| low-texture-translation | Uniform surfaces, identical motion | Low-feature stress test |
| stationary-control | Same textured geometry, zero motion | Duplicate filtering / insufficient viewpoints |

No measured geometry, calibrated poses or reference mesh are supplied;
ground_truth is null. Nominal parameters describe generation only.
Reconstruction success, even for the textured clip, is not established.

## Provenance and permitted use

The script generates original pixels using NumPy without downloaded assets,
people, logos, audio or third-party footage. The generator and original
samples are contributed under [Apache-2.0](../../LICENSE). Each manifest entry
records source, license and permitted use. Retain the license and applicable
notices when redistributing. FFmpeg and NumPy are installed separately.

## Reproduce locally

Use Python 3.11–3.13, an isolated environment, and FFmpeg with libx264 and
ffprobe on PATH. From the repository root:

```bash
python -m pip install numpy==2.3.5 jsonschema==4.26.0
python benchmarks/reconstruction/generate.py --output data/reconstruction-benchmark
cd benchmarks/reconstruction
python -m unittest -v test_dataset
```

The script streams frames to FFmpeg and refuses existing named clips.
Use a fresh output directory for repeats. The generated MP4s and
generated-metadata.json are stored in the ignored data/ directory, not Git.
The report records actual ffprobe metadata and SHA-256 hashes. The seed
fixes source images for the same NumPy version; encoded bytes may differ
across FFmpeg/libx264 builds. Record versions and generator commit.
The schema describes this synthetic v1 collection; review changes before
adding other dimensions or capture modes.

## Benchmark procedure

1. Generate clips and retain generated metadata alongside them.
2. Record VISOR commit, OS, CPU/GPU, Python, FFmpeg, COLMAP, Open3D and settings.
3. Submit each clip separately through the upload UI or POST /api/jobs.
   Record validation, extracted/retained frame counts, stage outcomes and
   timings, registered images/points if available, and failure reasons.
4. Compare repeated runs under identical settings. Record missing metrics
   as unavailable rather than zero. Keep intermediate artifacts separately.
5. Run dense reconstruction, mesh export and viewer verification only when
   compatible hardware is available. Explicitly record skipped stages.
   Do not report ground-truth accuracy without a reference.

## Initial dataset verification

Linux x86_64, Python 3.13.5, NumPy 2.3.5, jsonschema 4.26.0, FFmpeg 7.1.5:
five offline unittest cases and Python compilation passed. All three
clips encoded, decoded and matched the manifest's dimensions, frame rate,
frame count and duration in ffprobe. Output SHA-256 hashes were verified.

| Sample | Measured bytes |
| --- | ---: |
| textured-translation | 6118923 |
| low-texture-translation | 85067 |
| stationary-control | 490539 |

All are below the 250 MB upload cap. These checks verify dataset preparation,
not the upload endpoint, frame filtering, COLMAP, dense reconstruction,
mesh generation or viewer. Those pipeline checks were not run: repository
cloning was unavailable and no reconstruction GPU run was attempted.
