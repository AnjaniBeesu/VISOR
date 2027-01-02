# Texture reconstruction

An investigation of ways to improve the appearance of VISOR meshes: UV generation, texture baking and view selection.

**Status:** experiment only. The reconstruction pipeline is unchanged and still exports vertex colours. **No mesh from VISOR's dense stage was tested**, because that stage needs a CUDA GPU; the meshes here were built from sparse points.

## 1. Where colour comes from today

`build_glb` gives each mesh vertex the colour of the nearest point in the fused point cloud. Detail is limited by vertex spacing, and the source photographs are not used directly. A texture atlas stores colour in an image instead, so detail no longer depends on triangle count. That needs UV coordinates, a choice of photograph for each part of the surface, and baking.

## 2. Methods compared

| Method | UV generation | View selection |
|---|---|---|
| `current` | none | nearest point colour (the pipeline's own `build_glb`) |
| `vertex_blend` | none | each vertex averages every view that sees it |
| `best_view` | [xatlas](https://github.com/jpcy/xatlas) | one view per triangle, the one with the best angle and distance |
| `blend` | xatlas | each texel averages every view that sees it, weighted by cos(angle)² / distance² |
| `open3d` | Open3D `compute_uvatlas` (UVAtlas) | Open3D `project_images_to_albedo` |
| `colmap` | built into `colmap mesh_texturer` | COLMAP's per-face selection with colour correction |

The visibility test in the scripts casts a ray from each camera to the surface point, so hidden surfaces receive no colour from that camera.

## 3. Test setup

- **Data:** the [South Building](https://colmap.github.io/datasets.html) photo set (128 real photographs and a COLMAP sparse model), provided by Christopher Zach. The download page names no licence, so the images and any model made from them are not in this repository.
- **Images:** undistorted by COLMAP to a maximum of 1600 px, as the pipeline does.
- **Mesh:** `colmap poisson_mesher` (depth 10, trim 7) on the 61 514 sparse points: 36 556 triangles. A second version with each triangle split into four (146 224 triangles, same shape) shows the effect of vertex density.
- **Held-out views:** every eighth image (16 of 128) was not used for colour. The score is the PSNR between the render and that photograph over the pixels the mesh covers (82 % of the image). The mesh and the sparse point colours (`current`) come from all 128 images, which slightly favours those.
- **Machine:** AMD Ryzen 5 5600H, 7.1 GiB RAM, no NVIDIA GPU. COLMAP 4.3.0.dev0 in Docker, Open3D 0.19.0, xatlas 0.0.11, trimesh 5.2.6. Texture size 2048 except where stated.

## 4. Results

36 556 triangles:

| Method | PSNR (dB) | GLB size | Time | Peak memory |
|---|---|---|---|---|
| `current` | 13.34 | 1.2 MB | 0.1 s | 1.7 GB |
| `vertex_blend` | 16.47 | 1.2 MB | 0.5 s | 1.7 GB |
| `best_view` | 15.79 | 1.9 MB | 192 s | 1.8 GB |
| `blend` | 17.66 | 1.7 MB | 132 s | 1.6 GB |
| `open3d` | 7.99 | 1.0 MB | 234 s | 5.2 GB |
| `colmap` (8192 x 4892 atlas) | 15.58 | 7.0 MB | 14 s, including container start | not measured |

146 224 triangles:

| Method | PSNR (dB) | GLB size | Time |
|---|---|---|---|
| `current` | 13.25 | 5.9 MB | 0.4 s |
| `vertex_blend` | 16.95 | 5.9 MB | 2.6 s |
| `best_view` | 15.79 | 4.8 MB | 100 s |
| `blend` | 17.64 | 4.6 MB | 144 s |
| `colmap` (8192 x 5434 atlas) | 15.69 | 10.4 MB | 14 s, including container start |
| `open3d` | not run | | |

Times are single runs on a machine that was not otherwise idle; treat them as rough. The memory figure for the script includes loading all images.

## 5. Findings

- Using the photographs helps without any UV work: `vertex_blend` is 3.1 dB above the current colouring at almost no cost and with the same file layout.
- The weighted atlas (`blend`) scored highest on both meshes, 1.2 dB over `vertex_blend` on the coarse one and 0.7 dB on the dense one. Its score does not depend on triangle count.
- One view per triangle (`best_view`, `colmap`) scored lower than blending. The likely reason is that a single photograph projected onto inaccurate geometry shifts detail and makes seams, which averaging softens. This was not isolated. PSNR also favours blur, so a sharper single-view texture can score lower while looking better.
- Open3D's `project_images_to_albedo` produced a much darker texture than the photographs (about half of the atlas near black) and needed 5.2 GB. The cause was not investigated. It is not recommended.
- All absolute scores are low. The sparse mesh is a rough shape with holes, so no texturing method can match the photographs well.

## 6. GLB and viewer compatibility

Each of the six GLB files from the 36 556 triangle mesh was loaded by the unmodified VISOR frontend (Vite dev server, Three.js `GLTFLoader`) in headless Chrome 159 with software WebGL, with the API responses stubbed. All six produced a rendered canvas with the model visible. This checks loading, not speed or appearance on real GPUs or phones.

The scripts embed the atlas as a JPEG with one UV per vertex, so vertices on seams are duplicated. The COLMAP output is a PLY plus a PNG atlas (38 MB at 36 556 triangles) and has to be converted; its 8192 px width is more than some mobile GPUs accept.

## 7. Dependency licences

| Dependency | Licence | Used |
|---|---|---|
| COLMAP (`mesh_texturer`) | BSD 3-Clause; its dependencies have their own licences | Experiment; already used by the pipeline |
| Open3D | MIT | Experiment; already used by the pipeline |
| UVAtlas (inside Open3D) | MIT | Experiment |
| xatlas and xatlas-python | MIT | Experiment only |
| trimesh | MIT | Experiment only |
| [OpenMVS](https://github.com/cdcseacave/openMVS) | AGPL-3.0 | Not tested; the licence is a poor fit for this Apache-2.0 project |
| [mvs-texturing](https://github.com/nmoehrle/mvs-texturing) | BSD 3-Clause | Not tested; needs a separate C++ build |

## 8. Recommendation and next steps

1. Repeat this comparison on a mesh from the dense stage, on a CUDA machine. That result should decide.
2. If the ranking holds, colouring vertices from the photographs is the cheapest improvement, and a blended atlas is the next one at the cost of a new dependency and minutes of CPU time.
3. Before adopting an atlas: speed up visibility testing, which dominates the time, and handle exposure differences between frames.

## 9. Reproducing

Run from `backend`, with an empty work folder `$W` and the extracted dataset in `$W/south-building`:

```bash
pip install -r requirements.txt -r experiments/requirements.txt
C="docker run --rm -u $(id -u):$(id -g) -v $W:$W colmap/colmap:latest colmap"

$C image_undistorter --image_path $W/south-building/images \
  --input_path $W/south-building/sparse --output_path $W/dense --max_image_size 1600
$C model_converter --input_path $W/dense/sparse --output_path $W/dense/sparse --output_type TXT
python -m experiments.sparse_points $W/dense/sparse $W/points.ply
$C poisson_mesher --input_path $W/points.ply --output_path $W/mesh.ply \
  --PoissonMeshing.depth 10 --PoissonMeshing.trim 7

# COLMAP texturing from the training views only
python -c "import sys; rows=[l for l in open(sys.argv[1]) if not l.startswith('#')][::2]; print(*sorted(l.split()[9] for l in rows)[::8], sep='\n')" \
  $W/dense/sparse/images.txt > $W/held_out.txt
mkdir -p $W/train/sparse $W/colmap_textured
cp -r $W/dense/images $W/dense/stereo $W/train/
$C image_deleter --input_path $W/dense/sparse --output_path $W/train/sparse \
  --image_names_path $W/held_out.txt
$C mesh_texturer --workspace_path $W/train --input_path $W/mesh.ply \
  --output_path $W/colmap_textured --output_type TXT

for method in current vertex_blend best_view blend open3d colmap; do
  python -m experiments.texture_compare $W/mesh.ply $W/dense $W/points.ply $W/out \
    --method $method --colmap-textured $W/colmap_textured
done
```
