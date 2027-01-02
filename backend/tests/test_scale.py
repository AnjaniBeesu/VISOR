"""Scale estimation from known distances."""

import json
import math

import pytest

from app import scale


def ref(length, distance, unit="m"):
    return {"a": [0, 0, 0], "b": [length, 0, 0], "distance": distance, "unit": unit}


def test_one_reference_gives_a_scale_marked_unverified():
    result = scale.estimate_scale([{"a": [1, 1, 1], "b": [1, 4, 5], "distance": 2.0, "unit": "m"}])

    assert result["metres_per_model_unit"] == pytest.approx(0.4)
    assert (result["units"], result["confidence"]) == ("metre", "unverified")
    assert result["max_relative_residual"] is None


@pytest.mark.parametrize("unit", sorted(scale.METRES_PER_UNIT))
def test_every_unit_is_converted_to_metres(unit):
    result = scale.estimate_scale([ref(2, 1 / scale.METRES_PER_UNIT[unit], unit)])
    assert result["metres_per_model_unit"] == pytest.approx(0.5)


def test_agreeing_references_are_consistent():
    result = scale.estimate_scale([ref(2, 1.0), ref(4, 2.02), ref(10, 4.99)])

    assert result["confidence"] == "consistent"
    assert result["metres_per_model_unit"] == pytest.approx(0.5, rel=0.01)
    assert result["max_relative_residual"] < 0.02


def test_disagreeing_references_are_inconsistent():
    result = scale.estimate_scale([ref(1, 1.0), ref(1, 1.5)])

    assert result["confidence"] == "inconsistent"
    assert result["metres_per_model_unit"] == pytest.approx(math.sqrt(1.5))
    assert [round(r["relative_residual"], 3) for r in result["references"]] == [0.225, -0.184]


@pytest.mark.parametrize("references, message", [
    ([], "unknown without it"),
    ([ref(0, 1.0)], "must differ"),
    ([ref(1, 0.0)], "positive"),
    ([ref(1, float("nan"))], "positive"),
    ([ref(1, 1.0, "yd")], "Unknown unit"),
    ([{"a": [0, 0], "b": [1, 0, 0], "distance": 1, "unit": "m"}], "three coordinates"),
    ([{"a": [0, 0, float("inf")], "b": [1, 0, 0], "distance": 1, "unit": "m"}], "finite"),
    ([{"a": [0, 0, 0], "b": [1, 0, 0], "distance": 1}], "needs a, b"),
    (["not an object"], "needs a, b"),
])
def test_unusable_references_are_rejected(references, message):
    with pytest.raises(ValueError, match=message):
        scale.estimate_scale(references)


def test_tolerance_must_be_positive():
    with pytest.raises(ValueError):
        scale.estimate_scale([ref(1, 1.0)], tolerance=0)


def test_command_line_prints_the_estimate(tmp_path, capsys):
    path = tmp_path / "references.json"
    path.write_text(json.dumps([ref(2, 100, "cm")]))

    scale.main([str(path)])

    assert json.loads(capsys.readouterr().out)["metres_per_model_unit"] == pytest.approx(0.5)


@pytest.mark.parametrize("content", ["{", '{"a": 1}'])
def test_command_line_rejects_bad_files(tmp_path, capsys, content):
    path = tmp_path / "references.json"
    path.write_text(content)

    with pytest.raises(SystemExit):
        scale.main([str(path)])
    assert "error:" in capsys.readouterr().err
