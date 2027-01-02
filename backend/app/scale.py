"""Metric scale for a monocular reconstruction from known distances.

Run from ``backend``::

    python -m app.scale references.json

Method, assumptions and validation are described in docs/SCALE_ESTIMATION.md.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Sequence

METRES_PER_UNIT = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}

# Largest relative disagreement between references that is still accepted.
DEFAULT_TOLERANCE = 0.02


def _point(value: Any) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("Each reference point needs three coordinates.")
    point = [float(v) for v in value]
    if not all(math.isfinite(v) for v in point):
        raise ValueError("Reference point coordinates must be finite.")
    return point


def estimate_scale(references: Sequence[dict[str, Any]],
                   tolerance: float = DEFAULT_TOLERANCE) -> dict[str, Any]:
    """Scale from references measured both in the model and in the real scene.

    Each reference is {"a": [x, y, z], "b": [x, y, z], "distance": d, "unit": u}
    with a and b in model coordinates and d the real distance between them.
    The scale is the geometric mean of the per-reference scales.

    confidence is "unverified" with one reference (nothing to check it against),
    "consistent" when every reference agrees with the estimate within tolerance,
    and "inconsistent" otherwise.
    """
    if not references:
        raise ValueError("At least one known distance is needed. Scale is unknown without it.")
    if tolerance <= 0:
        raise ValueError("Tolerance must be positive.")
    ratios = []
    for reference in references:
        try:
            a, b = _point(reference["a"]), _point(reference["b"])
            distance, unit = float(reference["distance"]), reference["unit"]
        except (KeyError, TypeError) as exc:
            raise ValueError("Each reference needs a, b, distance and unit.") from exc
        if unit not in METRES_PER_UNIT:
            raise ValueError(f"Unknown unit {unit!r}. Use one of: {', '.join(METRES_PER_UNIT)}.")
        if not math.isfinite(distance) or distance <= 0:
            raise ValueError("Known distances must be positive.")
        model_distance = math.dist(a, b)
        if model_distance == 0:
            raise ValueError("The two points of a reference must differ.")
        ratios.append((distance * METRES_PER_UNIT[unit], model_distance))

    scale = math.exp(sum(math.log(real / model) for real, model in ratios) / len(ratios))
    rows = [{"known_metres": real, "model_units": model,
             "relative_residual": model * scale / real - 1} for real, model in ratios]
    worst = max(abs(row["relative_residual"]) for row in rows)
    if len(rows) == 1:
        confidence, spread = "unverified", None
    else:
        confidence, spread = ("consistent" if worst <= tolerance else "inconsistent"), worst
    return {
        "method": "known_distance",
        "units": "metre",
        "metres_per_model_unit": scale,
        "confidence": confidence,
        "max_relative_residual": spread,
        "tolerance": tolerance,
        "references": rows,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("references", type=Path, help='JSON list of {"a", "b", "distance", "unit"}')
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    args = parser.parse_args(argv)
    try:
        references = json.loads(args.references.read_text())
        if not isinstance(references, list):
            raise ValueError("The references file must hold a JSON list.")
        result = estimate_scale(references, args.tolerance)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
