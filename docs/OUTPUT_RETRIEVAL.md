# Reconstruction Output Retrieval

This document defines the VISOR reconstruction output package format, validation rules, safe import path, and the manual Colab-to-VISOR workflow.

## 1. Output package format

Completed external reconstructions (such as from a manual Google Colab GPU session) are packaged as a `.zip` archive containing:

- `manifest.json` (required, UTF-8 JSON, max 64 KB)
- `<model_file>` (required, top-level binary glTF 2.0 `.glb` file, default `reconstruction.glb`)

### `manifest.json` schema (`schema_version: 1`)

```json
{
  "schema_version": 1,
  "job_id": "0123456789abcdef0123456789abcdef",
  "model_file": "reconstruction.glb",
  "sha256": "<64-char lowercase hex SHA-256 of the GLB file>",
  "size_bytes": 1234567,
  "source": "colab",
  "created_at": "2027-01-02T12:00:00+00:00",
  "stats": {
    "vertices": 42000,
    "triangles": 80000,
    "points": 120000
  }
}
```

| Field | Required | Description |
|---|---|---|
| `schema_version` | Yes | Must be integer `1`. |
| `job_id` | Yes | 32-character lowercase hex ID of the originating VISOR job. |
| `model_file` | Yes | Safe top-level `.glb` filename inside the archive (no `/` or `..`). |
| `sha256` | Yes | 64-character lowercase hex SHA-256 digest of the `.glb` file. |
| `size_bytes` | Yes | Exact byte size of the `.glb` file (must be `> 0` and `<= 250 MB`). |
| `source` | No | Origin label (e.g. `"colab"`, `"external"`). |
| `created_at` | No | ISO-8601 creation timestamp. |
| `stats` | No | Optional non-negative integer counts (`vertices`, `triangles`, `points`) shown in the viewer. |

## 2. Validation and safety guarantees

When `POST /api/jobs/{job_id}/output` receives a package (`multipart/form-data` field `package`):

1. **Job association**: Verifies `job_id` exists on disk and `manifest.job_id == job_id`. Rejects active `processing` jobs with `409 Conflict`.
2. **File type and size**: Requires a `.zip` upload (`415` otherwise), non-empty (`400`), and `<= 250 MB` (`413`).
3. **Archive safety**: Rejects corrupted/truncated ZIPs (`422`) and path-traversal entries (`/` or `..`).
4. **Integrity**: Streams the `.glb` into a temporary staging directory inside the job folder, verifying exact `size_bytes`, `sha256`, and the 12-byte glTF 2.0 binary header (`glTF` magic, version `2`, and declared total length).
5. **Interrupted transfers**: If any check fails, the staging directory is deleted and existing `job.json` and `artifacts/` remain untouched.
6. **Duplicate retrievals**:
   - Re-uploading an identical package (`model_sha256` matches the already-imported model) is idempotent and returns `200 OK` with `"duplicate": true`.
   - Uploading a different model for an already-completed job returns `409 Conflict`.

Once validated, the model is moved atomically to `artifacts/reconstruction.glb`, `job.json` is updated to `status: "completed"`, and the model is immediately served by `GET /api/jobs/{job_id}/model` and rendered in the browser viewer.

## 3. Manual Colab-to-VISOR workflow

Until automated hand-off is built, use this manual flow to bring a Colab-reconstructed GLB into a VISOR job:

1. **Create a job in VISOR** (or note the `job_id` returned by `POST /api/jobs`, a 32-character hex string).
2. **Run dense reconstruction in Colab** and export `reconstruction.glb`.
3. **Package the output in Colab** (using `build_output_package` or standard Python):
   ```python
   import hashlib, json, zipfile
   from pathlib import Path

   job_id = "<32-char-job-id>"
   glb_path = Path("reconstruction.glb")
   glb_bytes = glb_path.read_bytes()

   manifest = {
       "schema_version": 1,
       "job_id": job_id,
       "model_file": "reconstruction.glb",
       "sha256": hashlib.sha256(glb_bytes).hexdigest(),
       "size_bytes": len(glb_bytes),
       "source": "colab",
   }

   with zipfile.ZipFile("visor-output.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
       zf.writestr("manifest.json", json.dumps(manifest, indent=2))
       zf.writestr("reconstruction.glb", glb_bytes)
   ```
4. **Download `visor-output.zip`** from Colab and upload it to the VISOR API:
   ```bash
   curl -X POST "http://localhost:8000/api/jobs/<32-char-job-id>/output" \
     -F "package=@visor-output.zip"
   ```
5. **View in VISOR**: `GET /api/jobs/{job_id}` reports `status: "completed"`, and `GET /api/jobs/{job_id}/model` serves the GLB to the Three.js viewer.
