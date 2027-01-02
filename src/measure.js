import * as THREE from 'three';

// A pointer that moves further than this, in pixels, turns the view instead of picking a point.
const CLICK_TOLERANCE = 5;

const HINTS = {
  off: 'Measure the straight-line distance between two points on the model.',
  first: 'Select the first point on the model. Drag to turn the view as usual.',
  second: 'Select the second point.',
  miss: 'There is no surface there. Select a point on the model.',
  done: 'Distance measured. Select another point to start again.'
};

// A reconstruction from one moving camera has no known real-world scale, so
// distances are given in the units of the model file and never in metres.
export function formatDistance(distance) {
  const number = distance.toLocaleString('en-US', { maximumSignificantDigits: 4, useGrouping: false });
  return number + ' model units';
}

function svgElement(name, className, parent) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', name);
  element.setAttribute('class', className);
  parent.append(element);
  return element;
}

function setAttributes(element, attributes) {
  Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
}

/**
 * Lets the user pick two points on `object` and shows the distance between them.
 * `canvas` keeps its own camera controls: only a click or tap picks a point.
 * Call `update` after every camera change and `dispose` when the viewer closes.
 */
export function createMeasureTool({ canvas, camera, object, panel }) {
  const toggle = panel.querySelector('#measureToggle');
  const clear = panel.querySelector('#measureClear');
  const hint = panel.querySelector('#measureHint');
  const result = panel.querySelector('#measureDistance');

  // Drawn as SVG above the canvas, so lines and labels keep their size at every zoom level.
  const overlay = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  overlay.setAttribute('class', 'measure-overlay');
  overlay.setAttribute('aria-hidden', 'true');
  canvas.after(overlay);
  const line = svgElement('line', 'measure-line', overlay);
  const markers = [0, 1].map(() => svgElement('circle', 'measure-marker', overlay));
  const label = svgElement('text', 'measure-label', overlay);
  markers.forEach(marker => marker.setAttribute('r', 5));

  const raycaster = new THREE.Raycaster();
  const listeners = new AbortController();
  let active = false;
  let points = [];
  let press = null;

  object.updateWorldMatrix(true, true);

  function show(state) {
    hint.textContent = HINTS[state];
    toggle.setAttribute('aria-pressed', String(active));
    canvas.classList.toggle('measuring', active);
    clear.disabled = points.length === 0;
    const distance = points.length === 2 ? formatDistance(points[0].distanceTo(points[1])) : '';
    result.textContent = distance || '—';
    label.textContent = distance;
    update();
  }

  function pick(event) {
    const box = canvas.getBoundingClientRect();
    const pointer = new THREE.Vector2(
      ((event.clientX - box.left) / box.width) * 2 - 1,
      1 - ((event.clientY - box.top) / box.height) * 2
    );
    camera.updateMatrixWorld();
    raycaster.setFromCamera(pointer, camera);
    const [hit] = raycaster.intersectObject(object, true);
    if (!hit) {
      show('miss');
      return;
    }
    if (points.length === 2) points = [];
    points.push(hit.point.clone());
    show(points.length === 2 ? 'done' : 'second');
  }

  // Position on the canvas in pixels, for a point in camera space.
  function toScreen(point, width, height) {
    const { x, y } = point.clone().applyMatrix4(camera.projectionMatrix);
    return { x: ((x + 1) / 2) * width, y: ((1 - y) / 2) * height };
  }

  function update() {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    camera.updateMatrixWorld();
    const seen = points.map(point => point.clone().applyMatrix4(camera.matrixWorldInverse));
    const inFront = point => point.z < -camera.near;

    markers.forEach((marker, index) => {
      const visible = Boolean(seen[index] && inFront(seen[index]));
      marker.toggleAttribute('hidden', !visible);
      if (!visible) return;
      const { x, y } = toScreen(seen[index], width, height);
      setAttributes(marker, { cx: x, cy: y });
    });

    const visible = seen.length === 2 && seen.some(inFront);
    line.toggleAttribute('hidden', !visible);
    label.toggleAttribute('hidden', !visible);
    if (!visible) return;

    // After zooming in, one end can be behind the camera. Draw only the part in front of it.
    const [from, to] = seen.map((point, index) => {
      if (inFront(point)) return point;
      const other = seen[1 - index];
      return point.clone().lerp(other, (-camera.near - point.z) / (other.z - point.z));
    }).map(point => toScreen(point, width, height));
    setAttributes(line, { x1: from.x, y1: from.y, x2: to.x, y2: to.y });
    // Above the middle of the line, and clear of the markers when the line is short.
    const lift = 12 + Math.min(12, Math.abs(from.y - to.y) / 2);
    setAttributes(label, { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 - lift });
  }

  const listen = (target, type, handler) => target.addEventListener(type, handler, { signal: listeners.signal });

  listen(toggle, 'click', () => {
    active = !active;
    press = null;
    if (!active && points.length === 1) points = [];
    show(active ? (points.length === 2 ? 'done' : 'first') : 'off');
  });

  listen(clear, 'click', () => {
    points = [];
    show(active ? 'first' : 'off');
    toggle.focus(); // the button that had the focus is now disabled
  });

  listen(canvas, 'pointerdown', event => {
    // A second finger or another button moves the camera.
    press = active && event.isPrimary && event.button === 0 ? { x: event.clientX, y: event.clientY } : null;
  });
  listen(canvas, 'pointermove', event => {
    if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > CLICK_TOLERANCE) press = null;
  });
  listen(canvas, 'pointercancel', () => { press = null; });
  listen(canvas, 'pointerup', event => {
    if (press && event.isPrimary) pick(event);
    press = null;
  });

  panel.hidden = false;
  show('off');

  return {
    update,
    dispose() {
      listeners.abort();
      overlay.remove();
      panel.hidden = true;
    }
  };
}
