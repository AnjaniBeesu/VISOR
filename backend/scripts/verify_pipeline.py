"""Upload a video to a running VISOR API and record every stage of the job.

    python scripts/verify_pipeline.py walkthrough.mp4 [http://localhost:8000]

Exits with status 0 only if the job completed and the GLB was downloaded.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path


def fetch(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, data, headers or {}), timeout=120) as response:
        return response.read()


def main(video: Path, api: str) -> int:
    boundary = "visor-verify-boundary"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="{video.name}"\r\n'
        "Content-Type: video/mp4\r\n\r\n"
    ).encode() + video.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    print("health:", fetch(f"{api}/api/health").decode())
    job_id = json.loads(fetch(f"{api}/api/jobs", body,
                              {"Content-Type": f"multipart/form-data; boundary={boundary}"}))["job_id"]
    print("job:", job_id)

    started = time.monotonic()
    stage = None
    while True:
        job = json.loads(fetch(f"{api}/api/jobs/{job_id}"))
        if job["stage"] != stage:
            stage = job["stage"]
            print(f"{time.monotonic() - started:7.1f}s  {job['progress']:3d}%  {stage}", flush=True)
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(1)

    print("frames:", len(job.get("frames", [])))
    if job["status"] == "failed":
        print("failed:", job["error"])
        return 1
    glb = fetch(f"{api}/api/jobs/{job_id}/model")
    print("stats:", job["artifacts"]["stats"], "GLB bytes:", len(glb))
    return 0 if glb[:4] == b"glTF" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), (sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8000").rstrip("/")))
