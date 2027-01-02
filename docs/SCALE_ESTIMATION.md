# Scale estimation

**A VISOR model has no real-world scale until someone supplies a measurement.** Until then its dimensions are in arbitrary "model units" and must not be shown as metres, centimetres or feet. This matters for the GLB export: glTF defines its linear unit as the metre, so other software will read model units as metres.

## 1. Monocular scale ambiguity

Multiply every 3D point and every camera position by the same positive number and each image stays exactly the same. Structure-from-Motion on ordinary video therefore recovers shape and camera motion only up to that number. COLMAP picks it arbitrarily during initialisation, so it can differ between runs and between videos of one room. More frames, higher resolution or a better mesh do not remove the ambiguity. Only information from outside the images does.

## 2. Approaches

| Approach | Extra input | Strengths | Weaknesses | Decision |
|---|---|---|---|---|
| Known distance | Two points picked in the model and the measured distance between them | Works for any video and any phone; no detector, no new dependency; checkable with a second distance | Manual; accuracy limited by picking and measuring | **Prototyped** |
| Reference object or printed marker of known size (ArUco, A4 sheet, ruler) | The object in the video | Can be automatic, and OpenCV has ArUco detection | The user must prepare the scene before recording; a small object gives a short baseline, so pixel errors weigh more; detecting "a door" or "a person" and assuming its size is guessing | Not implemented. A marker detector could later produce the same references as manual picking. |
| Camera metadata: focal length | Container or EXIF tags | Helps calibration | Focal length does not fix scale | Not a scale source |
| Camera metadata: GPS | Per-frame positions | Automatic outdoors | Typically metres of error, so useless at room size and unavailable indoors. The pipeline feeds COLMAP frames extracted with FFmpeg and reads no positions. | Rejected for now |
| Camera metadata: IMU, ARKit/ARCore poses, LiDAR or stereo depth | A capture app that records them in sync with the video | Metric without user measurements | An MP4/MOV upload does not carry these in a portable form; needs a different capture path | Out of scope |
| Learned monocular metric depth | A trained model | No user input | A prediction, not a measurement; large new dependency, model licences, errors that are hard to bound | Rejected |

## 3. Using the prototype

1. Measure one or, better, two or three distances in the real scene. Choose long ones, in different directions, between sharp corners.
2. Open the model (`dense/meshed-poisson.ply`, `dense/fused.ply` or the GLB) in MeshLab or CloudCompare and read the coordinates of both ends of each distance.
3. Write them to a JSON file:

```json
[
  {"a": [0.12, -0.40, 2.31], "b": [1.05, -0.41, 2.28], "distance": 80, "unit": "cm"},
  {"a": [0.12, -0.40, 2.31], "b": [0.13, 0.29, 2.30], "distance": 0.6, "unit": "m"}
]
```

4. Run:

```bash
cd backend
python -m app.scale references.json
```

## 4. Units and confidence

The result is always in metres (`"units": "metre"`). Inputs may be `m`, `cm`, `mm`, `in` or `ft`. Multiply model coordinates by `metres_per_model_unit` to get metres; the model file itself is not modified.

The scale is the geometric mean of the scales given by the individual references. `references[].relative_residual` is how far the scaled model distance is from each measurement.

| `confidence` | Meaning | How to label dimensions |
|---|---|---|
| no result | No reference supplied | Unknown scale, model units only |
| `unverified` | One reference; nothing checks it | Estimated, unchecked |
| `consistent` | Two or more references, each within `tolerance` (default 2 %) of the estimate | Estimated from known distances, with the residual |
| `inconsistent` | Some reference disagrees by more than `tolerance` | Uncertain; re-pick or re-measure before using it |

`consistent` means the references agree with each other. It is not a guarantee of accuracy: a tape read in the wrong unit for every reference, or drift elsewhere in the model, is not detected. No label here means "survey grade".

## 5. Assumptions

- The model has one global scale. Drift or bending in a long capture breaks this; references far apart then disagree.
- Real distances are much more precise than the picked points.
- Picked points correspond to the measured points. Meshing rounds sharp corners, which biases picks.
- The scene did not change between recording and measuring.

## 6. Validation

**Validated on synthetic data only.** No physical scene has been measured, and the dense mesh path has not been used (it needs a CUDA GPU).

`backend/experiments/validate_scale.py` renders a textured scene with exactly known dimensions (a floor, a wall and two boxes; 72 frames at 1280x720 on a 100 degree arc), reconstructs it with real COLMAP sparse SfM, and triangulates box corners from simulated clicks in up to six frames with Gaussian pixel noise, using the camera poses COLMAP estimated. For each set of one, two or three of six known distances it estimates the scale and measures the error on the distances that were not used.

```bash
cd backend
python -m experiments.validate_scale /tmp/scale-check --colmap \
  "docker run --rm -u $(id -u):$(id -g) -v /tmp/scale-check:/tmp/scale-check colmap/colmap:latest colmap"
```

Measured on an AMD Ryzen 5 5600H with COLMAP 4.3.0.dev0 (CPU, Docker), 72 of 72 frames registered. Error on held-out distances over 20 noise draws:

| Click noise (pixels) | 1 reference: median / max | 2 references: median / max | 3 references: median / max | 3 references flagged `inconsistent` |
|---|---|---|---|---|
| 0 | 0.02 % / 0.06 % | 0.02 % / 0.06 % | 0.02 % / 0.05 % | 0 of 400 |
| 1 | 0.49 % / 2.81 % | 0.45 % / 2.56 % | 0.41 % / 2.45 % | 0 of 400 |
| 3 | 1.45 % / 8.92 % | 1.31 % / 7.71 % | 1.19 % / 7.40 % | 69 of 400 |
| 5 | 2.40 % / 15.64 % | 2.17 % / 12.79 % | 1.96 % / 12.30 % | 210 of 400 |

With one of three references deliberately 10 % too long, the result was `inconsistent` in 1200 of 1200 cases at 0, 1 and 3 px and 1191 of 1200 at 5 px.

What this does not cover: real lens distortion, rolling shutter, motion blur, exposure changes, low texture, tape measurement error, picking on a mesh instead of in images, and drift over large scenes. Real errors are likely to be larger than this table.

The next validation step is a physical one: record a room, measure at least four distances, scale from two and report the error on the others.
