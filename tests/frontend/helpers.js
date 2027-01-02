import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { vi } from 'vitest';
import { mockThree, resetViewer } from './three-mocks.js';

export const API = 'http://api.test';
export const POLL_INTERVAL = 3000;

const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');

export const $ = selector => document.querySelector(selector);
export const text = selector => $(selector).textContent.trim();

// Loads the real index.html and runs a fresh copy of src/main.js against it.
export async function loadApp() {
  document.body.innerHTML = new DOMParser().parseFromString(html, 'text/html').body.innerHTML;

  // Browser features that jsdom does not have.
  Element.prototype.scrollIntoView = vi.fn();
  window.matchMedia = vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };

  resetViewer();
  mockThree();
  vi.resetModules();
  await import('../../src/main.js');
}

export function videoFile(name = 'room.mp4', size) {
  const file = new File(['video'], name, { type: 'video/mp4' });
  if (size !== undefined) Object.defineProperty(file, 'size', { value: size });
  return file;
}

// Lets pending promises finish without moving on to the next poll.
export const settle = () => vi.advanceTimersByTimeAsync(0);
export const nextPoll = () => vi.advanceTimersByTimeAsync(POLL_INTERVAL);

export async function chooseFile(file) {
  const input = $('#videoInput');
  Object.defineProperty(input, 'files', { value: file ? [file] : [], configurable: true });
  input.dispatchEvent(new Event('change'));
  await settle();
}

export function dragEvent(type, file) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'dataTransfer', { value: { files: file ? [file] : [] } });
  return event;
}

export function reply(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    arrayBuffer: async () => new ArrayBuffer(8)
  };
}

// A reply whose body is not JSON, such as an error page from a proxy.
export function brokenReply(status) {
  return { ...reply(null, status), json: async () => { throw new SyntaxError('Unexpected token <'); } };
}

// A request that gets no answer until the page gives up on it.
export function hang(url, { signal }) {
  return new Promise((_, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason));
  });
}

// A stand-in API. Each handler is a function, a reply, or a list of replies
// that are used in turn, with the last one repeated.
export function mockApi({ upload = reply({ job_id: 'job-1' }), job = reply(jobStatus()), model = reply({}) } = {}) {
  const calls = { upload: [], job: [], model: [] };
  const handlers = { upload, job, model };

  globalThis.fetch = vi.fn(async (url, options = {}) => {
    const kind = options.method === 'POST' ? 'upload' : url.endsWith('/model') ? 'model' : 'job';
    calls[kind].push({ url, options });

    let handler = handlers[kind];
    if (Array.isArray(handler)) handler = handler[Math.min(calls[kind].length, handler.length) - 1];
    return typeof handler === 'function' ? handler(url, options) : handler;
  });

  return calls;
}

export function jobStatus(changes = {}) {
  return {
    job_id: 'job-1',
    status: 'processing',
    stage: 'Extracting frames',
    message: 'Working on it.',
    progress: 20,
    ...changes
  };
}

export const completedJob = (changes = {}) => jobStatus({
  status: 'completed',
  stage: 'Finished',
  message: 'Done.',
  progress: 100,
  artifacts: { stats: { vertices: 12, triangles: 34, points: 56 } },
  ...changes
});
