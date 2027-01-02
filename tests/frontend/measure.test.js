import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import * as THREE from 'three';
import { formatDistance } from '../../src/measure.js';
import { $, chooseFile, completedJob, loadApp, mockApi, reply, settle, text, videoFile } from './helpers.js';
import { viewer } from './three-mocks.js';

const WIDTH = 800;
const HEIGHT = 420;
const LEFT = 30;
const TOP = 50;

// Points on the top of the sample model, a box of 2 x 4 x 6 around the origin.
const A = [-0.5, 2, -1];
const B = [0.5, 2, 2];
const A_TO_B = '3.162 model units'; // the square root of 1 + 9

let canvas;
let camera;

beforeEach(async () => {
  vi.useFakeTimers();
  await loadApp();
  mockApi({ job: reply(completedJob()) });
  await chooseFile(videoFile());
  await settle();

  canvas = $('#modelViewer canvas');
  camera = viewer.controls[0].object;
  canvas.getBoundingClientRect = () => ({ left: LEFT, top: TOP, width: WIDTH, height: HEIGHT });
  Object.defineProperties(canvas, { clientWidth: { value: WIDTH }, clientHeight: { value: HEIGHT } });
  canvas.setPointerCapture = canvas.releasePointerCapture = vi.fn();
  camera.aspect = WIDTH / HEIGHT;
  camera.updateProjectionMatrix();
});

afterEach(() => vi.useRealTimers());

// Where a point of the model is on the canvas, in pixels.
function onCanvas(point) {
  camera.updateMatrixWorld();
  const { x, y } = new THREE.Vector3(...point).project(camera);
  return { x: ((x + 1) / 2) * WIDTH, y: ((1 - y) / 2) * HEIGHT };
}

function pointer(type, { x, y }, options = {}) {
  const event = new MouseEvent(type, { bubbles: true, clientX: x + LEFT, clientY: y + TOP, button: 0, ...options });
  Object.defineProperties(event, {
    isPrimary: { value: options.isPrimary ?? true },
    pointerId: { value: options.pointerId ?? 1 },
    pointerType: { value: options.pointerType ?? 'mouse' }
  });
  canvas.dispatchEvent(event);
}

function click(position, options) {
  pointer('pointerdown', position, options);
  pointer('pointerup', position, options);
}

const select = point => click(onCanvas(point));
const nextFrame = () => vi.advanceTimersByTimeAsync(20);
const shown = selector => [...document.querySelectorAll(selector)].filter(element => !element.hasAttribute('hidden'));
const place = (element, x, y) => ({ x: Number(element.getAttribute(x)), y: Number(element.getAttribute(y)) });

function expectAt(actual, expected) {
  expect(actual.x).toBeCloseTo(expected.x, 3);
  expect(actual.y).toBeCloseTo(expected.y, 3);
}

describe('measuring a distance', () => {
  test('needs to be switched on', () => {
    select(A);

    expect(shown('.measure-marker')).toHaveLength(0);
    expect(text('#measureDistance')).toBe('—');
    expect($('#measureToggle').getAttribute('aria-pressed')).toBe('false');
  });

  test('guides through two points and shows the distance in model units', () => {
    $('#measureToggle').click();
    expect($('#measureToggle').getAttribute('aria-pressed')).toBe('true');
    expect(text('#measureHint')).toContain('Select the first point');

    select(A);
    expect(text('#measureHint')).toBe('Select the second point.');
    expect(shown('.measure-marker')).toHaveLength(1);
    expect(shown('.measure-line')).toHaveLength(0);
    expect(text('#measureDistance')).toBe('—');

    select(B);
    expect(text('#measureDistance')).toBe(A_TO_B);
    expect(text('.measure-label')).toBe(A_TO_B);
    expect(shown('.measure-marker')).toHaveLength(2);
    expect(shown('.measure-line')).toHaveLength(1);
  });

  test('says that the real-world scale is unknown', () => {
    expect($('#measurePanel').hidden).toBe(false);
    expect(text('.measure-result')).toContain('REAL-WORLD SCALE');
    expect(text('.measure-result')).toContain('Unknown');
    expect(text('.measure-result')).toContain('model units are not metres');
  });

  test('a third point starts a new measurement', () => {
    $('#measureToggle').click();
    [A, B, B].forEach(select);

    expect(text('#measureDistance')).toBe('—');
    expect(shown('.measure-marker')).toHaveLength(1);

    select(A);
    expect(text('#measureDistance')).toBe(A_TO_B);
  });

  test('a click next to the model keeps the first point', () => {
    $('#measureToggle').click();
    select(A);
    click({ x: 2, y: 2 });
    expect(text('#measureHint')).toContain('no surface');

    select(B);
    expect(text('#measureDistance')).toBe(A_TO_B);
  });

  test('can be cleared, and keeps a result when switched off', () => {
    $('#measureToggle').click();
    expect($('#measureClear').disabled).toBe(true);
    [A, B].forEach(select);
    $('#measureToggle').click();
    expect(text('#measureDistance')).toBe(A_TO_B);

    $('#measureClear').click();
    expect(text('#measureDistance')).toBe('—');
    expect(shown('.measure-overlay > *')).toHaveLength(0);
    expect($('#measureClear').disabled).toBe(true);
  });

  test('switching off forgets a single point', () => {
    $('#measureToggle').click();
    select(A);
    $('#measureToggle').click();
    expect(shown('.measure-marker')).toHaveLength(0);
  });

  test.each([
    [3.16227766, '3.162 model units'],
    [0.000123456, '0.0001235 model units'],
    [12345.6, '12350 model units'],
    [0, '0 model units']
  ])('writes %s as %s', (distance, expected) => {
    expect(formatDistance(distance)).toBe(expected);
  });
});

describe('measuring and camera navigation', () => {
  test('dragging turns the camera and picks nothing', async () => {
    $('#measureToggle').click();
    const before = camera.position.clone();
    const start = onCanvas(A);
    pointer('pointerdown', start);
    pointer('pointermove', { x: start.x + 60, y: start.y });
    pointer('pointermove', start); // back where it began
    pointer('pointerup', start);
    await nextFrame();

    expect(shown('.measure-marker')).toHaveLength(0);

    pointer('pointerdown', start);
    pointer('pointermove', { x: start.x + 60, y: start.y });
    pointer('pointerup', { x: start.x + 60, y: start.y });
    await nextFrame();
    expect(camera.position.distanceTo(before)).toBeGreaterThan(0.1);
    expect(shown('.measure-marker')).toHaveLength(0);
  });

  test('a small movement during a click still picks a point', () => {
    $('#measureToggle').click();
    const start = onCanvas(A);
    pointer('pointerdown', start);
    pointer('pointermove', { x: start.x + 2, y: start.y + 2 });
    pointer('pointerup', start);
    expect(shown('.measure-marker')).toHaveLength(1);
  });

  test('the right button and a second finger pick nothing', () => {
    $('#measureToggle').click();
    const start = onCanvas(A);
    click(start, { button: 2 });
    expect(shown('.measure-marker')).toHaveLength(0);

    const touch = { pointerType: 'touch' };
    pointer('pointerdown', start, touch);
    pointer('pointerdown', { x: start.x + 80, y: start.y }, { ...touch, isPrimary: false, pointerId: 2 });
    pointer('pointerup', start, touch);
    expect(shown('.measure-marker')).toHaveLength(0);
  });

  test('the markers stay on their points when the camera moves, and the distance stays the same', async () => {
    $('#measureToggle').click();
    [A, B].forEach(select);
    const before = onCanvas(A);

    camera.position.set(-6, 9, 8);
    await nextFrame();

    const [first, second] = shown('.measure-marker');
    expect(Math.hypot(onCanvas(A).x - before.x, onCanvas(A).y - before.y)).toBeGreaterThan(20);
    expectAt(place(first, 'cx', 'cy'), onCanvas(A));
    expectAt(place(second, 'cx', 'cy'), onCanvas(B));
    expectAt(place($('.measure-line'), 'x1', 'y1'), onCanvas(A));
    expectAt(place($('.measure-line'), 'x2', 'y2'), onCanvas(B));
    expect(text('#measureDistance')).toBe(A_TO_B);
  });

  test('draws only the part in front of the camera', async () => {
    $('#measureToggle').click();
    [A, B].forEach(select);
    const { target } = viewer.controls[0];

    // Between the points, looking at A, with B behind the camera.
    target.set(-0.5, 2, -1);
    camera.position.set(0.1, 2.3, 0.8);
    await nextFrame();
    expect(shown('.measure-marker')).toHaveLength(1);
    expect(shown('.measure-line')).toHaveLength(1);
    expectAt(place($('.measure-line'), 'x1', 'y1'), onCanvas(A));
    expect(Number($('.measure-line').getAttribute('y2'))).toBeGreaterThan(HEIGHT); // leaves at the bottom

    target.set(0, 2, 20);
    camera.position.set(0, 2, 10);
    await nextFrame();
    expect(shown('.measure-overlay > *')).toHaveLength(0);
  });
});

describe('closing the viewer', () => {
  test('removes the overlay and the panel, and a new model starts without a measurement', async () => {
    $('#measureToggle').click();
    [A, B].forEach(select);
    $('#newJobButton').click();
    expect($('.measure-overlay')).toBeNull();
    expect($('#measurePanel').hidden).toBe(true);

    await chooseFile(videoFile());
    await settle();
    expect(document.querySelectorAll('.measure-overlay')).toHaveLength(1);
    expect(text('#measureDistance')).toBe('—');
    $('#measureToggle').click(); // one click, one change: the old listeners are gone
    expect($('#measureToggle').getAttribute('aria-pressed')).toBe('true');
  });

  test('a model that cannot be shown has no panel', async () => {
    $('#newJobButton').click();
    viewer.modelError = new Error('Invalid GLB');
    await chooseFile(videoFile());
    await settle();
    expect($('#measurePanel').hidden).toBe(true);
  });
});
