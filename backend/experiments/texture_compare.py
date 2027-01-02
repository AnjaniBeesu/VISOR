"""Compares ways of colouring a reconstructed mesh from its source images.

Inputs are a mesh and an undistorted COLMAP workspace (``image_undistorter``
output with a text model in ``sparse/``). Every eighth view is held out: it is
never used for colour, and each method is scored by how closely its render from
that view matches the photograph. Run from ``backend``::

    python -m experiments.texture_compare mesh.ply dense_dir points.ply out_dir

The results and their limits are in docs/TEXTURE_RECONSTRUCTION.md.
"""

from __future__ import annotations

import argparse
import json
import resource
import time
from pathlib import Path

import cv2
import numpy as np
import open3d as o3d
import trimesh
import xatlas
from PIL import Image

from app.worker import build_glb

HOLD_OUT = 8


def rotation_from_quaternion(w, x, y, z):
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def read_views(dense):
    """(image, K, R, t) for every registered view of the text model."""
    def rows(name):
        return [line for line in (dense / "sparse" / name).read_text().splitlines() if not line.startswith("#")]

    cameras = {}
    for fields in (line.split() for line in rows("cameras.txt") if line):
        assert fields[1] == "PINHOLE", "Run colmap image_undistorter first."
        fx, fy, cx, cy = map(float, fields[4:8])
        cameras[fields[0]] = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]])
    views = []
    for line in rows("images.txt")[::2]:
        fields = line.split()
        values = list(map(float, fields[1:8]))
        image = cv2.cvtColor(cv2.imread(str(dense / "images" / fields[9])), cv2.COLOR_BGR2RGB)
        views.append((fields[9], image, cameras[fields[8]],
                      rotation_from_quaternion(*values[:4]), np.array(values[4:])))
    return [view[1:] for view in sorted(views, key=lambda view: view[0])]


def scene_of(vertices, faces):
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.core.Tensor(vertices.astype(np.float32)),
                        o3d.core.Tensor(faces.astype(np.uint32)))
    return scene


def sample_views(scene, points, normals, views):
    """For each view yields (colour, weight) at the surface points.

    The weight is zero where the point is outside the image, faces away or is
    hidden, and otherwise cos(view angle)^2 / distance^2.
    """
    for image, K, R, t in views:
        centre = -R.T @ t
        camera = points @ R.T + t
        with np.errstate(divide="ignore", invalid="ignore"):
            pixel = camera @ K.T
            pixel = pixel[:, :2] / pixel[:, 2:]
        to_camera = centre - points
        distance = np.linalg.norm(to_camera, axis=1)
        cosine = np.abs((to_camera * normals).sum(1)) / distance
        inside = ((camera[:, 2] > 0) & (pixel[:, 0] >= 0) & (pixel[:, 0] < image.shape[1] - 1)
                  & (pixel[:, 1] >= 0) & (pixel[:, 1] < image.shape[0] - 1) & (cosine > 0.15))
        candidates = np.flatnonzero(inside)
        # Occlusion: a ray from the camera must reach the point itself first.
        rays = np.hstack([np.broadcast_to(centre, (len(candidates), 3)),
                          points[candidates] - centre]).astype(np.float32)
        hit = scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        seen = candidates[hit > 1 - 2e-3]
        colour, weight = np.zeros((len(points), 3), np.float32), np.zeros(len(points), np.float32)
        maps = (pixel[seen] - 0.5).astype(np.float32)
        for j in range(0, len(seen), 30000):  # cv2.remap size limit
            part = maps[j:j + 30000]
            colour[seen[j:j + 30000]] = cv2.remap(image, part[None, :, 0], part[None, :, 1], cv2.INTER_LINEAR)[0]
        weight[seen] = cosine[seen] ** 2 / distance[seen] ** 2
        yield colour, weight


def blend(scene, points, normals, views):
    total, weights = np.zeros((len(points), 3)), np.zeros(len(points))
    for colour, weight in sample_views(scene, points, normals, views):
        total += colour * weight[:, None]
        weights += weight
    return total / np.maximum(weights, 1e-12)[:, None], weights > 0


def unwrap(vertices, faces):
    atlas = xatlas.Atlas()
    atlas.add_mesh(vertices.astype(np.float32), faces.astype(np.uint32))
    options = xatlas.PackOptions()
    options.padding, options.resolution, options.bilinear = 4, 2048, True
    atlas.generate(pack_options=options)
    mapping, new_faces, uvs = atlas[0]
    return vertices[mapping], new_faces.astype(np.int64), uvs


def texels(faces, uvs, size):
    """For each covered texel: its flat index, face and barycentric weights."""
    flat = np.column_stack([uvs, np.zeros(len(uvs))])
    xs, ys = np.meshgrid((np.arange(size) + 0.5) / size, (np.arange(size) + 0.5) / size)
    rays = np.stack([xs, ys, np.ones_like(xs), 0 * xs, 0 * xs, -np.ones_like(xs)], -1).reshape(-1, 6)
    hit = scene_of(flat, faces).cast_rays(o3d.core.Tensor(rays.astype(np.float32)))
    covered = np.flatnonzero(np.isfinite(hit["t_hit"].numpy()))
    u, v = hit["primitive_uvs"].numpy()[covered].T
    return covered, hit["primitive_ids"].numpy()[covered], np.column_stack([1 - u - v, u, v])


def bake(vertices, faces, uvs, views, size, best_view):
    """Texture atlas, row 0 at v = 0. Either one view per face or a weighted blend."""
    covered, face, bary = texels(faces, uvs, size)
    corners = vertices[faces]
    points = (corners[face] * bary[:, :, None]).sum(1)
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1), 1e-12)[:, None]
    scene = scene_of(vertices, faces)
    if best_view:
        # Score each view per face by the summed texel weight, then take every
        # texel of the face from the winner.
        best, colour = np.zeros(len(faces)), np.zeros((len(points), 3))
        for sampled, weight in sample_views(scene, points, normals[face], views):
            score = np.bincount(face, weights=weight, minlength=len(faces))
            better = score > best
            best[better] = score[better]
            update = better[face] & (weight > 0)
            colour[update] = sampled[update]
        seen = colour.any(1)
    else:
        colour, seen = blend(scene, points, normals[face], views)
    texture, filled = np.zeros((size * size, 3), np.uint8), np.zeros(size * size, np.uint8)
    texture[covered[seen]] = np.clip(colour[seen] + 0.5, 0, 255).astype(np.uint8)
    filled[covered[seen]] = 1
    texture, filled = texture.reshape(size, size, 3), filled.reshape(size, size)
    # Grow colour into the gutter so that filtering does not pick up black.
    for _ in range(4):
        grown = cv2.dilate(texture, np.ones((3, 3), np.uint8))
        texture[filled == 0] = grown[filled == 0]
        filled = cv2.dilate(filled, np.ones((3, 3), np.uint8))
    return texture


def score(vertices, faces, views, colours_at):
    """Mean PSNR over held-out views, on the pixels the mesh covers."""
    scene = scene_of(vertices, faces)
    values, coverage = [], []
    for image, K, R, t in views:
        height, width = image.shape[:2]
        xs, ys = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
        directions = np.stack([xs, ys, np.ones_like(xs)], -1).reshape(-1, 3) @ np.linalg.inv(K).T @ R
        rays = np.hstack([np.broadcast_to(-R.T @ t, directions.shape), directions])
        hit = scene.cast_rays(o3d.core.Tensor(rays.astype(np.float32)))
        mask = np.isfinite(hit["t_hit"].numpy())
        u, v = hit["primitive_uvs"].numpy()[mask].T
        rendered = colours_at(hit["primitive_ids"].numpy()[mask], np.column_stack([1 - u - v, u, v]))
        error = ((rendered - image.reshape(-1, 3)[mask].astype(float)) ** 2).mean()
        values.append(10 * np.log10(255 ** 2 / error))
        coverage.append(mask.mean())
    return float(np.mean(values)), float(np.mean(coverage))


def vertex_sampler(faces, colours):
    return lambda face, bary: (colours[faces[face]] * bary[:, :, None]).sum(1)


def texture_sampler(face_uvs, texture):
    def sample(face, bary):
        uv = (face_uvs[face] * bary[:, :, None]).sum(1)
        x = (uv[:, 0] * texture.shape[1] - 0.5).astype(np.float32)
        y = (uv[:, 1] * texture.shape[0] - 0.5).astype(np.float32)
        parts = [cv2.remap(texture, x[None, j:j + 30000], y[None, j:j + 30000], cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)[0] for j in range(0, len(x), 30000)]
        return np.concatenate(parts).astype(float)
    return sample


def save_textured(path, vertices, faces, uvs, texture):
    """GLB with an embedded JPEG. texture row 0 is v = 0; glTF images start at the top."""
    image = Image.fromarray(texture[::-1])
    image.format = "JPEG"  # trimesh embeds the texture in this format
    material = trimesh.visual.material.PBRMaterial(baseColorTexture=image, metallicFactor=0.0,
                                                   roughnessFactor=1.0, doubleSided=True)
    visual = trimesh.visual.TextureVisuals(uv=uvs, material=material)
    trimesh.Trimesh(vertices, faces, visual=visual, process=False).export(path)


def open3d_albedo(mesh, views, size):
    """Open3D's own UV atlas and image projection. Returns per-corner UVs and texture."""
    tensor = o3d.t.geometry.TriangleMesh.from_legacy(mesh)
    tensor.compute_uvatlas(size=size)
    images = [o3d.t.geometry.Image(o3d.core.Tensor(np.ascontiguousarray(v[0]))) for v in views]
    intrinsics = [o3d.core.Tensor(v[1]) for v in views]
    extrinsics = []
    for _, _, R, t in views:
        matrix = np.eye(4)
        matrix[:3, :3], matrix[:3, 3] = R, t
        extrinsics.append(o3d.core.Tensor(matrix))
    albedo = tensor.project_images_to_albedo(images, intrinsics, extrinsics, size, False)
    return (np.asarray(tensor.vertex.positions.numpy()), tensor.triangle.indices.numpy(),
            tensor.triangle.texture_uvs.numpy(), albedo.as_tensor().numpy())


def read_colmap_textured(folder):
    """The ASCII PLY and atlas written by ``colmap mesh_texturer --output_type TXT``."""
    lines = (folder / "mesh.ply").read_text().splitlines()
    header = lines.index("end_header")
    counts = {line.split()[1]: int(line.split()[2]) for line in lines[:header] if line.startswith("element")}
    body = lines[header + 1:]
    vertices = np.array([line.split()[:3] for line in body[:counts["vertex"]]], float)
    rows = np.array([line.split() for line in body[counts["vertex"]:]], float)
    faces, face_uvs = rows[:, 1:4].astype(np.int64), rows[:, 5:11].reshape(-1, 3, 2)
    atlas = cv2.cvtColor(cv2.imread(str(folder / "texture.png")), cv2.COLOR_BGR2RGB)
    return vertices, faces, face_uvs, atlas[::-1].copy()  # row 0 at v = 0


def split_seams(vertices, faces, face_uvs):
    """glTF stores one UV per vertex, so vertices on UV seams are duplicated."""
    corners = np.hstack([vertices[faces].reshape(-1, 3), face_uvs.reshape(-1, 2)])
    merged, index = np.unique(corners, axis=0, return_inverse=True)
    return merged[:, :3], index.reshape(-1, 3), merged[:, 3:]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mesh", type=Path)
    parser.add_argument("dense", type=Path)
    parser.add_argument("points", type=Path, help="coloured point cloud used by the current export")
    parser.add_argument("out", type=Path)
    parser.add_argument("--texture-size", type=int, default=2048)
    parser.add_argument("--method", required=True,
                        choices=["current", "vertex_blend", "best_view", "blend", "open3d", "colmap"])
    parser.add_argument("--colmap-textured", type=Path,
                        help="colmap mesh_texturer output made from the training views only")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    views = read_views(args.dense)
    test = views[::HOLD_OUT]
    train = [view for i, view in enumerate(views) if i % HOLD_OUT]
    mesh = o3d.io.read_triangle_mesh(str(args.mesh))
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    glb = args.out / f"{args.method}.glb"
    started = time.perf_counter()
    result = {"method": args.method, "views_used": len(train), "views_held_out": len(test)}

    if args.method == "current":
        build_glb(args.points, args.mesh, glb)
        seconds = time.perf_counter() - started
        exported = trimesh.load(glb, force="mesh")
        vertices, faces = np.asarray(exported.vertices), np.asarray(exported.faces)
        # Use the float colours that build_glb computes; trimesh rounds them on load.
        colours = np.asarray(exported.visual.vertex_colors, float)[:, :3]
        sampler = vertex_sampler(faces, colours)
    elif args.method == "vertex_blend":
        mesh.compute_vertex_normals()
        colours, seen = blend(scene_of(vertices, faces), vertices + 0.0,
                              np.asarray(mesh.vertex_normals), train)
        colours[~seen] = 140
        mesh.vertex_colors = o3d.utility.Vector3dVector(colours / 255)
        o3d.io.write_triangle_mesh(str(glb), mesh, write_vertex_colors=True)
        seconds = time.perf_counter() - started
        sampler = vertex_sampler(faces, colours)
    elif args.method == "open3d":
        vertices, faces, face_uvs, texture = open3d_albedo(mesh, train, args.texture_size)
        # Open3D's albedo has row 0 at v = 1; flip it to this script's convention.
        texture = texture[::-1].copy()
        save_textured(glb, *split_seams(vertices, faces, face_uvs), texture)
        seconds = time.perf_counter() - started
        sampler = texture_sampler(face_uvs, texture)
    elif args.method == "colmap":
        vertices, faces, face_uvs, texture = read_colmap_textured(args.colmap_textured)
        save_textured(glb, *split_seams(vertices, faces, face_uvs), texture)
        seconds = None  # timed around the colmap command
        sampler = texture_sampler(face_uvs, texture)
        result["atlas_size"] = [texture.shape[1], texture.shape[0]]
    else:
        vertices, faces, uvs = unwrap(vertices, faces)
        texture = bake(vertices, faces, uvs, train, args.texture_size, args.method == "best_view")
        save_textured(glb, vertices, faces, uvs, texture)
        seconds = time.perf_counter() - started
        sampler = texture_sampler(uvs[faces], texture)

    psnr, coverage = score(vertices, faces, test, sampler)
    result |= {
        "psnr_db": round(psnr, 2), "pixel_coverage": round(coverage, 3),
        "glb_megabytes": round(glb.stat().st_size / 1e6, 2), "seconds": None if seconds is None else round(seconds, 1),
        "peak_memory_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2),
        "vertices": len(vertices), "triangles": len(faces),
    }
    print(json.dumps(result))


if __name__ == "__main__":
    main()
