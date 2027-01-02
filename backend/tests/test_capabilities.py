"""Hardware checks should be reproducible without drivers or native tools."""

import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from app import _cuda_probe, capabilities


COLMAP_HELP = """COLMAP 3.11
(Commit abc123 on 2025-01-01 with CUDA)
Available commands:
  feature_extractor
  sequential_matcher
  mapper
  model_analyzer
  image_undistorter
  patch_match_stereo
  stereo_fusion
  poisson_mesher
"""


@pytest.fixture
def probes(monkeypatch):
    outputs = {
        "ffmpeg": "ffmpeg version 6",
        "ffprobe": "ffprobe version 6",
        "colmap": COLMAP_HELP,
        "nvidia-smi": "0\n1\n",
        sys.executable: "True\n",
    }

    def run(command, **kwargs):
        assert 0 < kwargs["timeout"] <= 5
        result = outputs[command[0]]
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(command, 0, stdout=result)

    monkeypatch.setattr(capabilities.subprocess, "run", run)
    monkeypatch.setattr(capabilities, "find_spec", lambda name: object())
    return outputs


def test_cuda_machine(probes, monkeypatch):
    monkeypatch.setattr(capabilities.Path, "read_text", lambda *a, **k: "MemAvailable:  2048 kB\n")
    report = capabilities.capability_report()
    assert json.loads(json.dumps(report)) == report
    assert report["system"]["available_memory_bytes"] == 2048 * 1024
    assert report["gpu"] == {"nvidia_smi_count": 2, "cuda_available": True}
    assert report["colmap"] == {"cuda_build": True, "missing_commands": []}
    assert report["stages"] == {
        "video_preparation": True, "sparse_reconstruction": True,
        "dense_stereo": True, "mesh_export": True,
    }


@pytest.mark.parametrize("build", ["without CUDA", "without GPU support", "with HIP"])
def test_non_cuda_build_still_supports_cpu_stages(probes, build):
    probes["colmap"] = COLMAP_HELP.replace("with CUDA", build)
    report = capabilities.capability_report()
    assert report["colmap"]["cuda_build"] is False
    assert report["stages"]["sparse_reconstruction"] is True
    assert report["stages"]["dense_stereo"] is False


@pytest.mark.parametrize("smi", [FileNotFoundError(), "0\n"])
def test_visible_gpu_or_cuda_build_alone_is_insufficient(probes, smi):
    probes["nvidia-smi"] = smi
    probes[sys.executable] = "False"
    report = capabilities.capability_report()
    assert report["gpu"]["cuda_available"] is False
    assert report["stages"]["dense_stereo"] is False
    assert report["stages"]["video_preparation"] is True


def test_cuda_can_work_without_nvidia_smi(probes):
    probes["nvidia-smi"] = FileNotFoundError()
    report = capabilities.capability_report()
    assert report["gpu"]["nvidia_smi_count"] is None
    assert report["stages"]["dense_stereo"] is True


def test_missing_colmap_subcommand(probes):
    probes["colmap"] = COLMAP_HELP.replace("  patch_match_stereo\n", "")
    report = capabilities.capability_report()
    assert report["colmap"]["missing_commands"] == ["patch_match_stereo"]
    assert report["stages"]["dense_stereo"] is False
    assert report["stages"]["sparse_reconstruction"] is True


def test_missing_colmap_rules_out_its_stages_even_if_cuda_is_unknown(probes):
    probes["colmap"] = FileNotFoundError()
    probes[sys.executable] = "None"
    report = capabilities.capability_report()
    assert report["tools"]["colmap"] is False
    assert report["stages"] == {
        "video_preparation": True, "sparse_reconstruction": False,
        "dense_stereo": False, "mesh_export": False,
    }


def test_missing_tools_only_affect_dependent_stages(probes, monkeypatch):
    probes["ffprobe"] = FileNotFoundError()
    monkeypatch.setattr(capabilities, "find_spec", lambda name: None if name == "open3d" else object())
    stages = capabilities.capability_report()["stages"]
    assert stages["video_preparation"] is False
    assert stages["mesh_export"] is False
    assert stages["sparse_reconstruction"] is True


def test_restricted_or_unfamiliar_probes_stay_unknown(probes, monkeypatch):
    probes["colmap"] = "unexpected output mentioning CUDA"
    probes["nvidia-smi"] = "No devices were found"
    probes[sys.executable] = subprocess.TimeoutExpired("cuda", 5)
    probes["ffprobe"] = PermissionError()
    monkeypatch.setattr(capabilities.Path, "read_text", Mock(side_effect=PermissionError))
    monkeypatch.setattr(capabilities.os, "cpu_count", Mock(side_effect=PermissionError))
    report = capabilities.capability_report()
    assert report["system"]["available_memory_bytes"] is None
    assert report["system"]["logical_cpus"] is None
    assert report["gpu"] == {"nvidia_smi_count": None, "cuda_available": None}
    assert report["colmap"] == {"cuda_build": None, "missing_commands": None}
    assert report["stages"]["dense_stereo"] is None
    assert report["stages"]["video_preparation"] is None
    assert report["tools"]["ffmpeg"] is True


@pytest.mark.parametrize("status,count,expected", [
    (0, 1, True), (0, 0, False), (0, None, None), (100, 0, False), (999, 0, None),
])
def test_cuda_driver_requires_successful_device_enumeration(monkeypatch, status, count, expected):
    def get_count(pointer):
        if count is None:
            return 999
        pointer.contents.value = count
        return 0

    driver = Mock()
    driver.cuInit.return_value = status
    driver.cuDeviceGetCount.side_effect = get_count
    loader = "WinDLL" if sys.platform == "win32" else "CDLL"
    monkeypatch.setattr(_cuda_probe.ctypes, loader, lambda name: driver)
    assert _cuda_probe.cuda_available() is expected


@pytest.mark.parametrize("error,expected", [(OSError, False), (PermissionError, None)])
def test_driver_load_failure(monkeypatch, error, expected):
    loader = "WinDLL" if sys.platform == "win32" else "CDLL"
    monkeypatch.setattr(_cuda_probe.ctypes, loader, Mock(side_effect=error))
    assert _cuda_probe.cuda_available() is expected
