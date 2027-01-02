"""The GPU options passed to COLMAP, which differ between COLMAP 3 and 4."""

from types import SimpleNamespace

import pytest

from app import worker


def help_text(monkeypatch, text):
    result = SimpleNamespace(returncode=0, stdout=text, stderr="")
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **k: result)


@pytest.mark.parametrize("group", ["Extraction", "Matching"])
def test_colmap_4_gets_the_new_name(monkeypatch, group):
    help_text(monkeypatch, f"  --Feature{group}.use_gpu arg (=1)")
    assert worker.sift_option("any", group) == f"--Feature{group}.use_gpu"


@pytest.mark.parametrize("group", ["Extraction", "Matching"])
def test_colmap_3_keeps_the_old_name(monkeypatch, group):
    help_text(monkeypatch, f"  --Sift{group}.use_gpu arg (=1)")
    assert worker.sift_option("any", group) == f"--Sift{group}.use_gpu"


def test_the_new_name_is_used_when_colmap_cannot_be_asked(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("colmap")

    monkeypatch.setattr(worker.subprocess, "run", missing)
    assert worker.sift_option("feature_extractor", "Extraction") == "--FeatureExtraction.use_gpu"
