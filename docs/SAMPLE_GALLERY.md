# VISOR Sample Gallery

The sample gallery provides an interactive browser-based GLB viewer.

## Current sample

### Glass Vase with Flowers

- Type: Third-party GLB viewer demonstration.
- Source: https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/GlassVaseFlowers
- Creators: Eric Chadwick (glass vase), Rico Cilliers (flowers).
- License: CC0 1.0 Universal.
- Model: https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/GlassVaseFlowers/glTF-Binary/GlassVaseFlowers.glb
- Input video: No corresponding input video is currently included.
- Reconstruction status: This is not a VISOR-generated reconstruction.

## Viewer controls

- Load 3D Sample: Loads the remote GLB model.
- Reset View: Returns the loaded model to its initial camera position, target and zoom after orbit, pan or zoom interactions.
- Drag: Rotate the model.
- Scroll: Zoom in and out.
- Download GLB: Opens the source model download.

To manually verify the view reset, load the sample, orbit, pan or zoom it, then activate Reset View with a pointer or keyboard. The model should return to its starting view. The stage demo's separate `RESET ↺` control should still return its reconstruction slider to VIDEO.

## Asset handling

The model is loaded remotely rather than bundled in the repository.

The sample is provided by the Khronos glTF Sample Assets project. Refer to its individual model README for licensing and credits.

## Limitations

The current gallery demonstrates GLB viewing and interaction. A legally distributable paired input video and corresponding VISOR reconstruction output remain future work.

The gallery viewer test does not verify the full video-to-3D reconstruction pipeline.
