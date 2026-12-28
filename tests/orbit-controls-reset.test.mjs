import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { resetOrbitControls } from '../src/resetOrbitControls.js';

function createControls() {
  const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 1000);
  camera.position.set(3, 2, 4);

  const controls = new OrbitControls(camera);
  controls.enableDamping = true;
  controls.dampingFactor = 0.06;
  controls.target.set(0, 0, 0);
  controls.update();
  controls.saveState();

  return { camera, controls };
}

test('reset drains pending OrbitControls motion before restoring saved state', () => {
  const { camera, controls } = createControls();
  const savedPosition = camera.position.clone();
  const savedTarget = controls.target.clone();

  // Simulate input queued while damping is settling between animation frames.
  controls._sphericalDelta.theta = 0.5;
  controls._sphericalDelta.phi = -0.2;
  controls._panOffset.set(0.25, -0.1, 0.3);
  controls._scale = 1.15;

  resetOrbitControls(controls);

  assert.ok(camera.position.distanceTo(savedPosition) < 1e-12);
  assert.ok(controls.target.distanceTo(savedTarget) < 1e-12);
  assert.equal(controls._sphericalDelta.theta, 0);
  assert.equal(controls._sphericalDelta.phi, 0);
  assert.equal(controls._panOffset.length(), 0);
  assert.equal(controls._scale, 1);
  assert.equal(controls.enableDamping, true);
});
