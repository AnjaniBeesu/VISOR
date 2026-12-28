export function resetOrbitControls(controls) {
  const dampingEnabled = controls.enableDamping;
  controls.enableDamping = false;
  try {
    // Drain any queued orbit, pan or zoom motion before restoring the saved state.
    controls.update();
    controls.reset();
  } finally {
    controls.enableDamping = dampingEnabled;
  }
}
