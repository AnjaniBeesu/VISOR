import { vi } from 'vitest';
import * as THREE from 'three';
import { OrbitControls as RealOrbitControls } from 'three/addons/controls/OrbitControls.js';

// Stand-ins for the parts of three.js that need a GPU or a real model file.
// Scenes, cameras, geometry and controls stay real.
export const viewer = {};

function sampleModel() {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(2, 4, 6), new THREE.MeshBasicMaterial());
  mesh.position.set(10, 0, 0);
  const scene = new THREE.Group();
  scene.add(mesh);
  return { scene };
}

export function resetViewer() {
  viewer.renderers = [];
  viewer.controls = [];
  viewer.webglError = null;
  viewer.modelError = null;
  viewer.loadAsync = vi.fn(async () => sampleModel());
}

export function mockThree() {
  vi.doMock('three', () => ({ ...THREE, WebGLRenderer }));
  vi.doMock('three/addons/loaders/GLTFLoader.js', () => ({ GLTFLoader }));
  vi.doMock('three/addons/controls/OrbitControls.js', () => ({ OrbitControls }));
}

class WebGLRenderer {
  constructor() {
    if (viewer.webglError) throw viewer.webglError;
    this.domElement = document.createElement('canvas');
    this.setPixelRatio = vi.fn();
    this.setSize = vi.fn();
    this.render = vi.fn();
    this.dispose = vi.fn();
    this.forceContextLoss = vi.fn();
    viewer.renderers.push(this);
  }
}

// The real controls, kept in a list so that tests can look at them.
class OrbitControls extends RealOrbitControls {
  constructor(...args) {
    super(...args);
    vi.spyOn(this, 'dispose');
    viewer.controls.push(this);
  }
}

class GLTFLoader {
  parse(buffer, path, onLoad, onError) {
    if (viewer.modelError) onError(viewer.modelError);
    else onLoad(sampleModel());
  }

  loadAsync(url) {
    return viewer.loadAsync(url);
  }
}
