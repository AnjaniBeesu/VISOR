# Reconstruction input packages

The backend can package a prepared job's selected frames for transfer to a
separate reconstruction machine. This is a Python utility, not an upload API
or remote execution service. It does not run reconstruction.

## Format version 1

A ZIP contains manifest.json and only selected images under
frames/frame_00001.jpg (or .png), numbered in selection order. The manifest
contains the required integer version, video (width, height, fps,
duration_seconds), camera (COLMAP model and intrinsic parameters in COLMAP
order), config (max_image_size, max_num_features, sequential_overlap), and
frames (relative path, size_bytes, lowercase SHA-256). Camera parameters are
in pixels. Supply intrinsics for the actual frame resolution, accounting for
any extraction resizing. Video dimensions describe the source video.

The format excludes source video, arbitrary metadata fields and filesystem
paths. Only explicitly selected frame files are copied. Image bytes are
preserved, including any embedded image metadata. Review or strip sensitive
content before packaging. SHA-256 detects corruption and does not authenticate
the sender.

## Create and validate

Run from backend/ with the backend dependencies installed. The job directory
must contain frames/frame_00012.jpg, for example. Use actual measured video
and camera values for your job.

~~~python
from pathlib import Path
from app.input_package import create_package, validate_package, extract_package

archive = Path("input.zip")  # must not already exist
create_package(
    Path("/path/to/prepared-job"),
    ["frame_00012.jpg"],
    video={"width": 1280, "height": 720, "fps": 30.0, "duration_seconds": 45.0},
    camera={"model": "SIMPLE_PINHOLE", "params": [900.0, 640.0, 360.0]},
    config={"max_image_size": 1600, "max_num_features": 8192, "sequential_overlap": 10},
    destination=archive,
)
manifest = validate_package(archive)
# Destination must be a new directory with an existing parent.
extract_package(archive, Path("unpacked-input"))
~~~

Creation accepts 1–180 distinct files named frame_NNNNN.jpg or frame_NNNNN.png
in the job's frames directory. Archives limit each frame to 32 MiB and total
frame data to 512 MiB. Validation checks the version, typed metadata, allowed
paths, member set, image signatures, sizes and hashes.
Extraction validates into a temporary directory before moving the result into
place. Invalid inputs raise PackageError. File creation and filesystem
permission errors may also raise OSError.

Image signatures are checked without fully decoding images. The receiving
worker must still validate image decoding and apply its own resource limits.
No COLMAP, GPU or network access is needed for packaging.
