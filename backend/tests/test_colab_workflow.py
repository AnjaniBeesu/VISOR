"""Validation tests for the Google Colab reconstruction notebook and guide."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import nbformat

REPO_ROOT = Path(__file__).resolve().parents[2]
NOTEBOOK_PATH = REPO_ROOT / "colab" / "VISOR_Colab_Reconstruction.ipynb"
GUIDE_PATH = REPO_ROOT / "docs" / "COLAB_WORKFLOW.md"


def test_colab_notebook_is_valid_nbformat_and_python_syntax():
    assert NOTEBOOK_PATH.is_file(), "Colab notebook is missing."
    raw = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    nb = nbformat.from_dict(raw)
    nbformat.validate(nb)

    code_cells = [c for c in nb.cells if c.cell_type == "code"]
    assert len(code_cells) >= 6

    for idx, cell in enumerate(code_cells):
        lines = [
            line
            for line in cell.source.splitlines()
            if not line.lstrip().startswith(("!", "%"))
        ]
        source = "\n".join(lines)
        ast.parse(source, filename=f"colab_cell_{idx}.py")


def test_colab_notebook_contains_preflight_stages_and_checkpointing():
    text = NOTEBOOK_PATH.read_text(encoding="utf-8")

    for required in (
        "nvidia-smi",
        "patch_match_stereo",
        "colmap",
        "ffmpeg",
        "ffprobe",
        "open3d",
        "feature_extractor",
        "sequential_matcher",
        "mapper",
        "image_undistorter",
        "stereo_fusion",
        "poisson_mesher",
        "reconstruction.glb",
        "visor-output.zip",
        "state.json",
        "mark_stage_done",
        "PreflightError",
    ):
        assert required in text, f"Notebook missing expected stage/check: {required}"


def test_colab_guide_documents_zero_cost_and_non_guaranteed_gpu():
    assert GUIDE_PATH.is_file(), "Colab workflow guide is missing."
    guide = GUIDE_PATH.read_text(encoding="utf-8").lower()
    assert "zero-cost" in guide
    assert "not guaranteed" in guide
    assert "colab/visor_colab_reconstruction.ipynb" in guide
