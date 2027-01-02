"""Offline tests for the synthetic dataset, separate from backend CI."""
import copy
import json
import unittest
from pathlib import Path

import numpy as np
from jsonschema import Draft202012Validator, ValidationError

from generate import frames

ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((ROOT / "metadata.schema.json").read_text(encoding="utf-8"))
SAMPLES = {sample["id"]: sample for sample in MANIFEST["samples"]}


class DatasetTests(unittest.TestCase):
    def test_schema_and_unique_ids(self):
        Draft202012Validator.check_schema(SCHEMA)
        Draft202012Validator(SCHEMA).validate(MANIFEST)
        self.assertEqual(len(SAMPLES), len(MANIFEST["samples"]))
        for sample in SAMPLES.values():
            self.assertEqual(sample["filename"], sample["id"] + ".mp4")
            self.assertEqual(sample["license"], "Apache-2.0")

    def test_missing_license_and_inconsistent_motion_rejected(self):
        for change in ({"license": ""}, {"translation_m": 0}):
            manifest = copy.deepcopy(MANIFEST)
            manifest["samples"][0].update(change)
            with self.assertRaises(ValidationError):
                Draft202012Validator(SCHEMA).validate(manifest)

    def test_frame_dimensions_and_reproducibility(self):
        for sample in SAMPLES.values():
            a = next(frames(sample))
            b = next(frames(sample))
            self.assertEqual(a.shape, (720, 1280, 3))
            self.assertEqual(a.dtype, np.uint8)
            np.testing.assert_array_equal(a, b)

    def test_moving_and_stationary_controls(self):
        for sample in SAMPLES.values():
            sequence = frames(sample)
            first = next(sequence)
            count = 1
            for last in sequence:
                count += 1
            self.assertEqual(count, sample["fps"] * sample["duration_seconds"])
            self.assertEqual(np.array_equal(first, last), sample["translation_m"] == 0)

    def test_texture_control(self):
        textured = next(frames(SAMPLES["textured-translation"]))
        uniform = next(frames(SAMPLES["low-texture-translation"]))
        self.assertGreater(float(textured[:100].std()), 0)
        self.assertEqual(float(uniform[:100].std()), 0)


if __name__ == "__main__":
    unittest.main()
