"""Report local reconstruction prerequisites with python -m app.capabilities."""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any, TypeVar

SPARSE = {"feature_extractor", "sequential_matcher", "mapper", "model_analyzer"}
DENSE = {"image_undistorter", "patch_match_stereo", "stereo_fusion"}
MESH = {"poisson_mesher"}

T = TypeVar("T")


def _optional(read: Callable[[], T]) -> T | None:
    try:
        return read()
    except (OSError, ValueError, ImportError):
        return None


def _available_memory() -> int | None:
    # MemAvailable includes reclaimable pages. MemFree alone understates it.
    info = Path("/proc/meminfo").read_text(encoding="ascii")
    match = re.search(r"^MemAvailable:\s+(\d+)\s+kB$", info, re.MULTILINE)
    return int(match[1]) * 1024 if match else None


def _probe(*command: str) -> tuple[bool | None, str]:
    """Return success and output. Restricted or timed-out probes are unknown."""
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=5,
        )
    except FileNotFoundError:
        return False, ""
    except (OSError, subprocess.SubprocessError):
        return None, ""
    if result.returncode:
        return False, ""
    return True, result.stdout.strip()


def _nvidia_count() -> int | None:
    ok, output = _probe("nvidia-smi", "--query-gpu=index", "--format=csv,noheader,nounits")
    indices = output.splitlines()
    return len(indices) if ok and all(index.isdecimal() for index in indices) else None


def _cuda_available() -> bool | None:
    # nvidia-smi can see devices hidden from CUDA, and may itself be absent.
    script = Path(__file__).with_name("_cuda_probe.py")
    _, result = _probe(sys.executable, "-I", "-S", str(script))
    return {"True": True, "False": False}.get(result)


def _colmap_build(help_text: str) -> tuple[bool | None, set[str] | None]:
    """Read the build flag separately from the available subcommands."""
    banner, header, listing = help_text.partition("Available commands:")
    cuda = None
    if "without CUDA" in banner or "without GPU support" in banner or "with HIP" in banner:
        cuda = False
    elif "with CUDA" in banner:
        cuda = True
    commands = {line.strip() for line in listing.splitlines() if line.strip()}
    if not header or not commands:
        return cuda, None
    return cuda, (SPARSE | DENSE | MESH) - commands


def _requires(*checks: bool | None) -> bool | None:
    """A missing prerequisite rules out a stage even if another check failed."""
    if False in checks:
        return False
    return None if None in checks else True


def capability_report() -> dict[str, Any]:
    """Check each stage independently, without running reconstruction."""
    tools = {name: _probe(name, "-version")[0] for name in ("ffmpeg", "ffprobe")}
    for name in ("cv2", "numpy", "open3d"):
        tools[name] = _optional(lambda name=name: find_spec(name) is not None)

    tools["colmap"], help_text = _probe("colmap", "-h")
    cuda_build, missing = _colmap_build(help_text)
    cuda_available = _cuda_available()

    def has_commands(names: set[str]) -> bool | None:
        present = names.isdisjoint(missing) if missing is not None else None
        return _requires(tools["colmap"], present)

    return {
        "system": {
            "os": _optional(platform.system) or None,
            "architecture": _optional(platform.machine) or None,
            "logical_cpus": _optional(os.cpu_count),
            "available_memory_bytes": _optional(_available_memory),
        },
        "tools": tools,
        "gpu": {"nvidia_smi_count": _nvidia_count(), "cuda_available": cuda_available},
        "colmap": {
            "cuda_build": cuda_build,
            "missing_commands": sorted(missing) if missing is not None else None,
        },
        "stages": {
            "video_preparation": _requires(
                tools["ffprobe"], tools["ffmpeg"], tools["cv2"], tools["numpy"],
            ),
            "sparse_reconstruction": has_commands(SPARSE),
            "dense_stereo": _requires(has_commands(DENSE), cuda_build, cuda_available),
            "mesh_export": _requires(has_commands(MESH), tools["open3d"], tools["numpy"]),
        },
    }


if __name__ == "__main__":
    print(json.dumps(capability_report(), indent=2))
