"""Tests for reconstruction output package validation, retrieval, and serving."""

from __future__ import annotations

import hashlib
import json
import struct
import zipfile
from pathlib import Path

from app import main
from app.output_package import build_output_package

from .conftest import JOB_ID

OTHER_JOB_ID = "fedcba9876543210fedcba9876543210"


def make_valid_glb(payload: bytes = b"dummy-glb-chunk-data") -> bytes:
    """Build minimal bytes with a valid 12-byte glTF 2.0 binary header."""
    total_length = 12 + len(payload)
    return struct.pack("<4sII", b"glTF", 2, total_length) + payload


def make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def make_manifest(job_id: str, glb_bytes: bytes, **overrides) -> dict:
    manifest = {
        "schema_version": 1,
        "job_id": job_id,
        "model_file": "reconstruction.glb",
        "sha256": hashlib.sha256(glb_bytes).hexdigest(),
        "size_bytes": len(glb_bytes),
        "source": "colab",
        "stats": {"vertices": 120, "triangles": 200, "points": 450},
    }
    manifest.update(overrides)
    return manifest


def test_build_and_import_valid_output_package_and_serve_model(client, make_job, tmp_path):
    folder = make_job(status="queued")
    glb_bytes = make_valid_glb(b"reconstructed-mesh-payload")
    glb_path = tmp_path / "reconstruction.glb"
    glb_path.write_bytes(glb_bytes)

    pkg_path = tmp_path / "output.zip"
    manifest = build_output_package(
        glb_path,
        JOB_ID,
        pkg_path,
        source="colab",
        stats={"vertices": 100, "triangles": 180, "points": 500},
    )

    response = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("output.zip", pkg_path.read_bytes(), "application/zip")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["job_id"] == JOB_ID
    assert body["status"] == "completed"
    assert body["duplicate"] is False
    assert body["artifacts"]["model"] == "artifacts/reconstruction.glb"
    assert body["artifacts"]["model_sha256"] == manifest["sha256"]
    assert body["artifacts"]["stats"] == {"vertices": 100, "triangles": 180, "points": 500}

    # Verify job metadata updated and no staging dir left behind.
    job = client.get(f"/api/jobs/{JOB_ID}").json()
    assert job["status"] == "completed"
    assert job["progress"] == 100
    assert job["error"] is None
    assert not any(p.name.startswith(".import-") for p in folder.iterdir())

    # Verify the imported GLB is served by the existing model endpoint.
    model_response = client.get(f"/api/jobs/{JOB_ID}/model")
    assert model_response.status_code == 200
    assert model_response.headers["content-type"] == "model/gltf-binary"
    assert model_response.content == glb_bytes


def test_duplicate_identical_package_is_idempotent(client, make_job, tmp_path):
    make_job(status="queued")
    glb_bytes = make_valid_glb(b"mesh-v1")
    pkg_bytes = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": glb_bytes,
    })

    first = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    )
    assert first.status_code == 200
    assert first.json()["duplicate"] is False

    second = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    )
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert client.get(f"/api/jobs/{JOB_ID}/model").content == glb_bytes


def test_conflicting_package_for_completed_job_is_rejected(client, make_job):
    make_job(status="queued")
    glb_v1 = make_valid_glb(b"mesh-v1")
    pkg_v1 = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_v1)).encode(),
        "reconstruction.glb": glb_v1,
    })
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("v1.zip", pkg_v1, "application/zip")},
    ).status_code == 200

    glb_v2 = make_valid_glb(b"mesh-v2-different")
    pkg_v2 = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_v2)).encode(),
        "reconstruction.glb": glb_v2,
    })
    conflict = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("v2.zip", pkg_v2, "application/zip")},
    )
    assert conflict.status_code == 409
    assert client.get(f"/api/jobs/{JOB_ID}/model").content == glb_v1


def test_cannot_import_while_job_is_processing(client, make_job):
    make_job(status="processing")
    glb_bytes = make_valid_glb()
    pkg_bytes = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": glb_bytes,
    })
    response = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    )
    assert response.status_code == 409


def test_rejects_unknown_or_malformed_job(client):
    glb_bytes = make_valid_glb()
    pkg_bytes = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": glb_bytes,
    })
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    ).status_code == 404
    assert client.post(
        "/api/jobs/not-a-valid-id/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    ).status_code == 404


def test_rejects_wrong_job_association_without_modifying_job(client, make_job):
    folder = make_job(status="queued", progress=10)
    glb_bytes = make_valid_glb()
    pkg_bytes = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(OTHER_JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": glb_bytes,
    })
    response = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("out.zip", pkg_bytes, "application/zip")},
    )
    assert response.status_code == 422
    assert OTHER_JOB_ID in response.json()["detail"]

    job = client.get(f"/api/jobs/{JOB_ID}").json()
    assert job["status"] == "queued"
    assert job["progress"] == 10
    assert not (folder / "artifacts").exists()


def test_rejects_non_zip_extension_and_empty_upload(client, make_job):
    make_job(status="queued")
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("model.glb", b"glTF", "application/octet-stream")},
    ).status_code == 415

    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("empty.zip", b"", "application/zip")},
    ).status_code == 400


def test_rejects_oversized_package(client, make_job, monkeypatch):
    make_job(status="queued")
    monkeypatch.setattr(main, "MAX_PACKAGE_BYTES", 32)
    response = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("big.zip", b"x" * 64, "application/zip")},
    )
    assert response.status_code == 413


def test_rejects_truncated_zip_and_corrupted_glb(client, make_job):
    folder = make_job(status="queued")
    glb_bytes = make_valid_glb(b"valid-payload")
    pkg_bytes = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": glb_bytes,
    })

    # Interrupted / truncated transfer
    truncated = pkg_bytes[: len(pkg_bytes) // 2]
    resp_trunc = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("truncated.zip", truncated, "application/zip")},
    )
    assert resp_trunc.status_code == 422
    assert not any(p.name.startswith(".import-") for p in folder.iterdir())

    # Corrupted GLB (SHA-256 mismatch)
    tampered_glb = bytearray(glb_bytes)
    tampered_glb[-1] ^= 0xFF
    pkg_bad_hash = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "reconstruction.glb": bytes(tampered_glb),
    })
    resp_hash = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("badhash.zip", pkg_bad_hash, "application/zip")},
    )
    assert resp_hash.status_code == 422
    assert "SHA-256" in resp_hash.json()["detail"]

    # Invalid GLB magic header even with matching sha256/size
    fake_glb = b"NOTGLTF_DATA_12345"
    pkg_bad_magic = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, fake_glb)).encode(),
        "reconstruction.glb": fake_glb,
    })
    resp_magic = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("fake.zip", pkg_bad_magic, "application/zip")},
    )
    assert resp_magic.status_code == 415

    # GLB declared length mismatch (truncated GLB with matching manifest hash)
    truncated_glb = struct.pack("<4sII", b"glTF", 2, 9999) + b"short"
    pkg_len_mismatch = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, truncated_glb)).encode(),
        "reconstruction.glb": truncated_glb,
    })
    resp_len = client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("lenmismatch.zip", pkg_len_mismatch, "application/zip")},
    )
    assert resp_len.status_code == 422


def test_rejects_missing_or_invalid_manifest_and_unsafe_paths(client, make_job):
    make_job(status="queued")
    glb_bytes = make_valid_glb()

    # Missing manifest.json
    no_manifest = make_zip_bytes({"reconstruction.glb": glb_bytes})
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("nomanifest.zip", no_manifest, "application/zip")},
    ).status_code == 422

    # Missing model file declared in manifest
    missing_model = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
    })
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("nomodel.zip", missing_model, "application/zip")},
    ).status_code == 422

    # Unsafe path traversal inside ZIP
    traversal_zip = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes)).encode(),
        "../evil.glb": glb_bytes,
    })
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("traversal.zip", traversal_zip, "application/zip")},
    ).status_code == 422

    # Wrong schema_version
    bad_schema = make_zip_bytes({
        "manifest.json": json.dumps(make_manifest(JOB_ID, glb_bytes, schema_version=99)).encode(),
        "reconstruction.glb": glb_bytes,
    })
    assert client.post(
        f"/api/jobs/{JOB_ID}/output",
        files={"package": ("badschema.zip", bad_schema, "application/zip")},
    ).status_code == 422
