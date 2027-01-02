import * as THREE from 'three';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { disposeModel } from '../../src/dispose.js';
import { $, chooseFile, completedJob, loadApp, mockApi, reply, text, videoFile } from './helpers.js';
import { viewer } from './three-mocks.js';

function model() {
  const image = { close: vi.fn() };
  const texture = new THREE.Texture(image);
  const geometry = new THREE.BoxGeometry();
  const materials = [new THREE.MeshStandardMaterial({ map: texture }), new THREE.MeshStandardMaterial({ map: texture })];
  const scene = new THREE.Group();
  scene.add(new THREE.Mesh(geometry, materials), new THREE.Mesh(geometry, materials[0]));
  const spies = [geometry, ...materials, texture].map(resource => vi.spyOn(resource, 'dispose'));
  return { scene, spies, image };
}

function expectDisposed({ spies, image }) {
  for (const spy of spies) expect(spy).toHaveBeenCalledOnce();
  expect(image.close).toHaveBeenCalledOnce();
}

describe('model disposal', () => {
  test('frees shared geometries, materials and textures once each', () => {
    const sample = model();
    disposeModel(sample.scene);
    expectDisposed(sample);
  });

  test('does nothing without a model', () => {
    expect(() => disposeModel(undefined)).not.toThrow();
  });
});

describe('viewers', () => {
  beforeEach(loadApp);

  test('the gallery frees the previous sample when it is loaded again', async () => {
    const first = model();
    viewer.loadAsync.mockResolvedValueOnce(first);
    const loaded = () => vi.waitFor(() => expect(text('#galleryStatus')).toMatch(/^Model loaded/));

    $('#loadSampleModel').click();
    await loaded();
    expect(first.image.close).not.toHaveBeenCalled();
    $('#loadSampleModel').click();
    await loaded();

    expectDisposed(first);
    expect(viewer.renderers[0].forceContextLoss).toHaveBeenCalledOnce();
    expect(viewer.renderers[1].forceContextLoss).not.toHaveBeenCalled();
  });

  test('starting another reconstruction releases the WebGL context', async () => {
    vi.useFakeTimers();
    mockApi({ job: reply(completedJob()) });
    await chooseFile(videoFile());
    await vi.waitFor(() => expect($('#modelViewer canvas')).not.toBeNull());

    $('#newJobButton').click();

    expect(viewer.renderers[0].forceContextLoss).toHaveBeenCalledOnce();
    expect($('#modelViewer canvas')).toBeNull();
    vi.useRealTimers();
  });
});
