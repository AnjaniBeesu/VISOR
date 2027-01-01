from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import subprocess
import unittest
from unittest.mock import patch

from app.worker import registered_image_count, select_best_sparse_model


class SparseModelSelectionTests(unittest.TestCase):
    def _model_dirs(self, root: Path, names: list[str]) -> Path:
        sparse_dir = root / "sparse"
        sparse_dir.mkdir()
        for name in names:
            (sparse_dir / name).mkdir()
        return sparse_dir

    def _analyzer_result(self, counts: dict[str, int | None]):
        def run(command, **kwargs):
            model_name = Path(command[-1]).name
            count = counts.get(model_name)
            if count is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="invalid model")
            return SimpleNamespace(
                returncode=0,
                stdout=f"Registered images: {count}\n",
                stderr="",
            )
        return run

    def test_selects_model_with_most_registered_images(self):
        with TemporaryDirectory() as tmp:
            sparse_dir = self._model_dirs(Path(tmp), ["0", "1", "2"])
            with patch("app.worker.subprocess.run", side_effect=self._analyzer_result(
                {"0": 12, "1": 27, "2": 19}
            )):
                selected = select_best_sparse_model(sparse_dir)
            self.assertEqual(selected.name, "1")

    def test_skips_invalid_and_empty_models(self):
        with TemporaryDirectory() as tmp:
            sparse_dir = self._model_dirs(Path(tmp), ["0", "1", "2"])
            with patch("app.worker.subprocess.run", side_effect=self._analyzer_result(
                {"0": None, "1": 0, "2": 8}
            )):
                selected = select_best_sparse_model(sparse_dir)
            self.assertEqual(selected.name, "2")

    def test_tie_is_broken_alphabetically(self):
        with TemporaryDirectory() as tmp:
            sparse_dir = self._model_dirs(Path(tmp), ["2", "1"])
            with patch("app.worker.subprocess.run", side_effect=self._analyzer_result(
                {"1": 15, "2": 15}
            )):
                selected = select_best_sparse_model(sparse_dir)
            self.assertEqual(selected.name, "1")

    def test_raises_clear_error_when_no_usable_model_exists(self):
        with TemporaryDirectory() as tmp:
            sparse_dir = self._model_dirs(Path(tmp), ["0", "1"])
            with patch("app.worker.subprocess.run", side_effect=self._analyzer_result(
                {"0": None, "1": 0}
            )):
                with self.assertRaisesRegex(RuntimeError, "any usable sparse reconstruction model"):
                    select_best_sparse_model(sparse_dir)

    def test_unreadable_model_is_skipped(self):
        with TemporaryDirectory() as tmp:
            sparse_dir = self._model_dirs(Path(tmp), ["0", "1"])
            with patch(
                "app.worker.subprocess.run",
                side_effect=[OSError("cannot execute colmap"), SimpleNamespace(
                    returncode=0, stdout="Registered images: 4", stderr=""
                )],
            ):
                selected = select_best_sparse_model(sparse_dir)
            self.assertEqual(selected.name, "1")


if __name__ == "__main__":
    unittest.main()
