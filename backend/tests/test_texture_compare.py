"""Texture baking on a flat square with a known picture in front of it."""

import numpy as np
import pytest

pytest.importorskip("xatlas")
trimesh = pytest.importorskip("trimesh")
pytest.importorskip("open3d")

from experiments import texture_compare as texture  # noqa: E402

# A camera at z = 2 looking straight down at the square [-1, 1] x [-1, 1].
K = np.array([[200.0, 0, 100], [0, 200.0, 100], [0, 0, 1]])
R = np.diag([1.0, -1.0, -1.0])
T = np.array([0.0, 0.0, 2.0])

VERTICES = np.array([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], float)
FACES = np.array([(0, 1, 2), (0, 2, 3)])


def picture():
    """Four coloured quarters, so that a flipped or mirrored texture shows up."""
    image = np.zeros((200, 200, 3), np.uint8)
    image[:100, :100], image[:100, 100:] = (200, 0, 0), (0, 200, 0)
    image[100:, :100], image[100:, 100:] = (0, 0, 200), (200, 200, 0)
    return image


VIEWS = [(picture(), K, R, T)]


@pytest.mark.parametrize("best_view", [False, True])
def test_a_baked_texture_reproduces_the_photograph(best_view):
    vertices, faces, uvs = texture.unwrap(VERTICES, FACES)
    atlas = texture.bake(vertices, faces, uvs, VIEWS, 256, best_view)

    psnr, coverage = texture.score(vertices, faces, VIEWS, texture.texture_sampler(uvs[faces], atlas))

    assert psnr > 25
    assert coverage == pytest.approx(1.0, abs=0.02)


def test_the_exported_glb_keeps_the_texture_the_right_way_up(tmp_path):
    vertices, faces, uvs = texture.unwrap(VERTICES, FACES)
    atlas = texture.bake(vertices, faces, uvs, VIEWS, 256, False)
    texture.save_textured(tmp_path / "square.glb", vertices, faces, uvs, atlas)

    mesh = trimesh.load(tmp_path / "square.glb", force="mesh", process=False)
    image = np.asarray(mesh.visual.material.baseColorTexture.convert("RGB"))
    sampler = texture.texture_sampler(np.asarray(mesh.visual.uv)[mesh.faces], image[::-1].copy())

    assert texture.score(np.asarray(mesh.vertices), np.asarray(mesh.faces), VIEWS, sampler)[0] > 25


def test_hidden_points_get_no_colour():
    wall = np.vstack([VERTICES, VERTICES * 0.25 + (0, 0, 1)])
    faces = np.vstack([FACES, FACES + 4])
    points = np.array([(0.0, 0.0, 0.0), (0.8, 0.8, 0.0)])
    normals = np.tile((0.0, 0.0, 1.0), (2, 1))

    _, seen = texture.blend(texture.scene_of(wall, faces), points, normals, VIEWS)

    assert seen.tolist() == [False, True]


def test_seam_vertices_are_duplicated():
    face_uvs = np.array([[(0, 0), (1, 0), (1, 1)], [(0.5, 0.5), (1, 1), (0, 1)]], float)

    vertices, faces, uvs = texture.split_seams(VERTICES, FACES, face_uvs)

    assert len(vertices) == len(uvs) == 5
    assert np.allclose(vertices[faces], VERTICES[FACES])
    assert np.allclose(uvs[faces], face_uvs)


def test_reads_a_colmap_textured_mesh(tmp_path):
    (tmp_path / "mesh.ply").write_text(
        "ply\nformat ascii 1.0\ncomment TextureFile texture.png\nelement vertex 3\n"
        "property float x\nproperty float y\nproperty float z\nelement face 1\n"
        "property list uchar int vertex_indices\nproperty list uchar float texcoord\nend_header\n"
        "0 0 0\n1 0 0\n0 1 0\n3 0 1 2 6 0 0 1 0 0 1\n")
    texture.cv2.imwrite(str(tmp_path / "texture.png"), picture()[:, :, ::-1])

    vertices, faces, face_uvs, atlas = texture.read_colmap_textured(tmp_path)

    assert (vertices.shape, faces.tolist()) == ((3, 3), [[0, 1, 2]])
    assert face_uvs.tolist() == [[[0, 0], [1, 0], [0, 1]]]
    assert atlas[0, 0].tolist() == [0, 0, 200]  # v = 0 is the bottom of the image
