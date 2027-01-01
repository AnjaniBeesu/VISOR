import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((onResolve, onReject) => {
    resolve = onResolve;
    reject = onReject;
  });
  return { promise, resolve, reject };
}

function response(payload) {
  return { ok: true, json: async () => payload };
}

function createApp(fetch, onParse = () => {}) {
  const elements = new Map();
  const intervals = [];

  function element(selector) {
    if (!elements.has(selector)) {
      const listeners = {};
      elements.set(selector, {
        listeners,
        style: { setProperty() {} },
        classList: { toggle() {}, add() {}, remove() {} },
        dataset: {},
        addEventListener(type, listener) { listeners[type] = listener; },
        scrollIntoView() {},
        append() {},
        querySelector: element
      });
    }
    return elements.get(selector);
  }

  const document = {
    querySelector: element,
    querySelectorAll: () => [],
    createElement: () => element(Symbol())
  };
  class FormData {
    append(name, value) { this[name] = value; }
  }
  class GLTFLoader {
    parse(buffer, path, resolve, reject) { onParse(resolve, reject); }
  }

  // Run the actual browser module with only its imports and Vite environment stubbed.
  const source = readFileSync(new URL('../src/main.js', import.meta.url), 'utf8')
    .replace(/^import .*;\r?$/gm, '')
    .replace('import.meta.env.VITE_API_BASE_URL', 'undefined');
  const context = {
    document,
    window: { addEventListener() {}, removeEventListener() {} },
    fetch,
    FormData,
    GLTFLoader,
    AbortController,
    setTimeout: () => 1,
    clearTimeout() {},
    setInterval(callback) {
      const interval = { callback, cleared: false };
      intervals.push(interval);
      return interval;
    },
    clearInterval(interval) { if (interval) interval.cleared = true; }
  };
  runInNewContext(source + '\nglobalThis.uploadVideoForTest = uploadVideo;', context);
  return { uploadVideo: context.uploadVideoForTest, element, intervals };
}

const video = name => ({ name, size: 100 });

test('a stale model parse cannot block or replace the new job polling', async () => {
  const parseStarted = deferred();
  const pendingStatus = deferred();
  let checksB = 0;
  const app = createApp((url, options = {}) => {
    if (options.method === 'POST') {
      return Promise.resolve(response({ job_id: options.body.video.name[0] }));
    }
    if (url.endsWith('/api/jobs/a')) {
      return Promise.resolve(response({ job_id: 'a', status: 'completed' }));
    }
    if (url.endsWith('/api/jobs/a/model')) {
      return Promise.resolve({ ok: true, arrayBuffer: async () => new ArrayBuffer(0) });
    }
    if (url.endsWith('/api/jobs/b')) {
      checksB += 1;
      return checksB === 2
        ? pendingStatus.promise
        : Promise.resolve(response({ job_id: 'b', status: 'processing' }));
    }
    throw new Error('Unexpected request: ' + url);
  }, resolve => parseStarted.resolve(resolve));

  const uploadA = app.uploadVideo(video('a.mp4'));
  const finishParse = await parseStarted.promise;
  await app.uploadVideo(video('b.mp4'));

  assert.equal(checksB, 1, 'the new job polls while the old model is still parsing');
  assert.equal(app.intervals.length, 1);
  const intervalB = app.intervals[0];
  const pendingPollB = intervalB.callback();
  assert.equal(checksB, 2);

  finishParse({});
  await uploadA;
  assert.equal(app.intervals.length, 1, 'the stale upload does not create another timer');
  assert.equal(intervalB.cleared, false);

  await intervalB.callback();
  assert.equal(checksB, 2, 'the stale poll does not unlock an in-flight new poll');
  pendingStatus.resolve(response({ job_id: 'b', status: 'processing' }));
  await pendingPollB;
  await intervalB.callback();
  assert.equal(checksB, 3);
});

test('an older upload response cannot take over the current job', async () => {
  const pendingUpload = deferred();
  let checksB = 0;
  const app = createApp((url, options = {}) => {
    if (options.method === 'POST') {
      return options.body.video.name === 'a.mp4'
        ? pendingUpload.promise
        : Promise.resolve(response({ job_id: 'b' }));
    }
    assert.ok(url.endsWith('/api/jobs/b'));
    checksB += 1;
    return Promise.resolve(response({ job_id: 'b', status: 'processing' }));
  });

  const uploadA = app.uploadVideo(video('a.mp4'));
  await app.uploadVideo(video('b.mp4'));
  pendingUpload.resolve(response({ job_id: 'a' }));
  await uploadA;

  assert.equal(app.intervals.length, 1);
  await app.intervals[0].callback();
  assert.equal(checksB, 2);
});

test('reset ignores errors from a pending upload', async () => {
  const pendingUpload = deferred();
  const app = createApp(() => pendingUpload.promise);
  const upload = app.uploadVideo(video('a.mp4'));

  app.element('#newJobButton').listeners.click();
  pendingUpload.reject(new Error('Connection failed'));
  await upload;

  assert.equal(app.element('#jobPanel').hidden, true);
  assert.equal(app.intervals.length, 0);
});
