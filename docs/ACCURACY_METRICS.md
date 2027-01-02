# Reconstruction accuracy metrics

What VISOR can measure about a reconstruction, what data each measurement needs, and a protocol for reporting it.

## 1. Accuracy is not appearance

A model can look convincing and be the wrong shape: colour hides flat or bulging surfaces, and Poisson meshing fills holes with smooth surface that was never observed. A noisy model can also be dimensionally close. Accuracy claims must come from a comparison with independent measurements. Screenshots, viewer demos, rendering similarity (PSNR, SSIM) and user preference describe appearance and must be reported as such.

## 2. Metrics with ground truth

Let R be samples of the reconstruction, G samples of the ground truth, and t a distance threshold.

| Metric | Definition | Answers | Weakness |
|---|---|---|---|
| Point-to-surface distance (accuracy) | Distance from each R sample to the ground truth surface: mean, median, RMSE, 95th percentile | How far is what was built from reality? | Ignores missing parts. Mean and RMSE are dominated by outliers. |
| Completeness distance | The same from each G sample to the reconstruction | How far is reality from what was built? | Ignores extra geometry. |
| Precision at t | Fraction of R within t of the ground truth | How much of the model is right? | Depends on t. A tiny, correct patch scores 1. |
| Recall (completeness) at t | Fraction of G within t of the reconstruction | How much of the scene is covered? | Depends on t. Surface spread everywhere scores 1. |
| F-score at t | Harmonic mean of precision and recall | One number for ranking | Hides which side is failing. Always report both inputs. |
| Chamfer distance | Sum or mean of the two mean distances | Common in learning papers | Definitions differ (squared or not, sum or mean). |
| Hausdorff distance | Largest nearest-neighbour distance | Worst case | One stray point decides it. |

Public benchmarks use the threshold metrics. [ETH3D](https://www.eth3d.net/high_res_multi_view) calls them accuracy, completeness and F1 and evaluates at 1, 2, 5, 10, 20 and 50 cm. [Tanks and Temples](https://www.tanksandtemples.org/tutorial/) calls them precision, recall and F-score, after aligning the reconstruction to the scan. Note that "accuracy" is a fraction in ETH3D and a distance in many papers, so state which one is meant.

**Recommended:** report precision, recall and F-score at two or three thresholds chosen for the use case before running, with the median and 95th percentile of both distances. Do not report Chamfer or Hausdorff alone.

## 3. Without dense ground truth

| What can be measured | Needs | Says | Does not say |
|---|---|---|---|
| Error on known distances | A few distances measured with a tape or laser measure | Dimensional error at those places | Anything about the rest of the surface |
| Registered frames / extracted frames | COLMAP sparse model | How much of the video was usable for pose estimation | Whether the poses are right |
| Mean reprojection error (pixels) | `colmap model_analyzer` | How consistent points and cameras are with the images | Metric accuracy. A distorted model can have a low error. |
| Mean track length, point count | `colmap model_analyzer` | How well points are supported | Accuracy |
| Agreement between two captures of one scene | Two videos, then section 4 with one as the reference | Repeatability | Errors that both captures share |
| Held-out view similarity (PSNR, SSIM) | Frames kept out of texturing or colouring | Appearance | Geometry |
| Connected components, holes, watertightness | The mesh | Obvious defects | Accuracy |

None of these may be reported as "accuracy" except the first, and that one only for the distances that were checked.

## 4. Protocol

### Data requirements

1. **Ground truth** from an instrument independent of the input video, such as a laser scan or structured light scan. Its error should be several times smaller than the smallest threshold.
2. A mesh, or a dense point cloud. For a cloud, the spacing must be well below the smallest threshold, or distances come out too large.
3. **Crop both models to the same region.** Background in the reconstruction that the scan does not contain counts against precision; scanned areas that the video never saw count against recall. The script does not crop: crop first, and record how.
4. **Alignment.** VISOR output has an arbitrary origin, rotation and scale. Pick at least three well spread, non-collinear points that can be identified in both models (more is better) and list them in a CSV, one pair per line: `recon_x,recon_y,recon_z,truth_x,truth_y,truth_z`.

This alignment includes scale, so the result measures shape only. To measure the scale that VISOR estimates (see issue #67), scale the model first and check known distances separately.

### Run

```bash
cd backend
pip install -r requirements.txt
python -m app.accuracy reconstruction.glb ground_truth.ply \
    --correspondences pairs.csv --icp-distance 0.05 \
    --thresholds 0.01 0.02 0.05 --samples 1000000 > accuracy.json
```

The script scales, rotates and translates the reconstruction from the picked pairs, optionally refines with rigid ICP (no rescaling), samples meshes uniformly by area (a point cloud is used as it is), and measures point-to-triangle distance against meshes or nearest-point distance against clouds, using Open3D. GLB and glTF files are read with trimesh (MIT licence), because Open3D 0.19 cannot read back the GLB that the pipeline writes with it. Distances and thresholds are in ground truth units.

### Record with every result

The JSON report (versioned; it includes the alignment matrix, sample counts and seed), plus: VISOR commit, COLMAP version, input video or dataset, the ground truth instrument and its stated error, the crop, the thresholds, and who picked the correspondences. Manual picking and ICP both change the result, so compare methods only under the same procedure and the same thresholds.

## 5. Public datasets with ground truth

| Dataset | Ground truth | Terms |
|---|---|---|
| [ETH3D](https://www.eth3d.net/datasets) | Laser scans; indoor and outdoor scenes, including video-like sequences | No licence text on the dataset page; check before use |
| [Tanks and Temples](https://www.tanksandtemples.org/license/) | Laser scans; input is video, closest to VISOR's case | The licence page names CC BY 4.0 and also limits use to non-commercial research |
| [DTU MVS](https://roboimagedata.compute.dtu.dk/?page_id=36) | Structured light scans of tabletop objects | Described as freely available, citation requested; no named licence on the page |

No dataset is included in this repository. A first benchmark would be one Tanks and Temples training scene, once dense reconstruction runs on suitable hardware.

## 6. Compute cost

Evaluation runs on the CPU. Measured on an AMD Ryzen 5 5600H, Zorin OS 18.2, Python 3.12.3, Open3D 0.19.0, with a synthetic 180 000 triangle reconstruction (the pipeline's triangle cap), a 360 000 triangle ground truth mesh and a 2 000 000 point ground truth cloud, three runs each:

| Samples per side | Ground truth | Wall time | Peak memory |
|---|---|---|---|
| 100 000 | mesh | 2.1-2.2 s | 0.36 GB |
| 100 000 | cloud | 4.2-4.4 s | 0.48 GB |
| 1 000 000 | mesh | 3.1-6.1 s | 0.45 GB |
| 1 000 000 | cloud | 6.2-7.7 s | 0.51 GB |

These times exclude reconstruction itself, which is far more expensive and needs a CUDA GPU for the dense stage, and exclude cropping and picking correspondences by hand. Real laser scans have far more points than this and will need more memory; downsample them to a spacing well below the smallest threshold.

## 7. Limitations

- The script and this protocol have been tested on synthetic shapes only. No VISOR dense reconstruction has been compared with a real scan.
- No occlusion or visibility handling. ETH3D's own evaluation tool accounts for unobserved space; use it for numbers comparable with that benchmark.
- Area-uniform sampling weights large surfaces most. Small details barely move the scores.
- A similarity alignment cannot correct bending or drift, which is intended, but a poor choice of correspondences looks like reconstruction error.
- Thresholds that are meaningful for a room are not meaningful for a building or a desk object.
