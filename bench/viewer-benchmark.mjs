// Viewer benchmark. See docs/VIEWER_PERFORMANCE.md.
//
//   node bench/viewer-benchmark.mjs [--cycles=10] [--gallery]
//
// Builds the app, serves it with a stand-in API that returns generated models,
// and drives it in a headless Chrome over the DevTools protocol.
import { execFileSync, spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { cpus, tmpdir, totalmem } from 'node:os';
import { extname, join, resolve } from 'node:path';
import { crc32, deflateSync } from 'node:zlib';

const ROOT = resolve(import.meta.dirname, '..');
const CHROME = process.env.CHROME_BIN || 'google-chrome';
const CYCLES = Number(process.argv.find(a => a.startsWith('--cycles='))?.split('=')[1] ?? 10);
// Grid cells per side; a model has 2 * n * n triangles and one 2048x2048 texture.
const MODELS = { small: 160, medium: 500, large: 1000 };

// --- Models ----------------------------------------------------------------

function png(size) {
  const raw = Buffer.alloc((size * 3 + 1) * size);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const at = y * (size * 3 + 1) + 1 + x * 3;
      raw[at] = x & 255;
      raw[at + 1] = y & 255;
      raw[at + 2] = ((x >> 5) ^ (y >> 5)) & 1 ? 220 : 60;
    }
  }
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const length = Buffer.alloc(4);
    const crc = Buffer.alloc(4);
    length.writeUInt32BE(data.length);
    crc.writeUInt32BE(crc32(body));
    return Buffer.concat([length, body, crc]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from('89504e470d0a1a0a', 'hex'), chunk('IHDR', header),
    chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

function glb(n, image) {
  const vertices = (n + 1) * (n + 1);
  const position = new Float32Array(vertices * 3);
  const uv = new Float32Array(vertices * 2);
  const index = new Uint32Array(n * n * 6);
  for (let y = 0, v = 0; y <= n; y++) {
    for (let x = 0; x <= n; x++, v++) {
      const u = x / n;
      const w = y / n;
      position.set([u * 4 - 2, Math.sin(u * 12) * Math.cos(w * 12) * 0.25, w * 4 - 2], v * 3);
      uv.set([u, w], v * 2);
    }
  }
  for (let y = 0, i = 0; y < n; y++) {
    for (let x = 0; x < n; x++, i += 6) {
      const a = y * (n + 1) + x;
      const b = a + n + 1;
      index.set([a, b, a + 1, a + 1, b, b + 1], i);
    }
  }
  const parts = [position, uv, index].map(a => Buffer.from(a.buffer)).concat(image);
  let offset = 0;
  const bufferViews = parts.map(part => {
    const view = { buffer: 0, byteOffset: offset, byteLength: part.length };
    offset += Math.ceil(part.length / 4) * 4;
    return view;
  });
  const binary = Buffer.alloc(offset);
  parts.forEach((part, i) => part.copy(binary, bufferViews[i].byteOffset));
  const json = {
    asset: { version: '2.0' },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, TEXCOORD_0: 1 }, indices: 2, material: 0 }] }],
    materials: [{ doubleSided: true, pbrMetallicRoughness: { baseColorTexture: { index: 0 }, metallicFactor: 0 } }],
    textures: [{ source: 0 }],
    images: [{ bufferView: 3, mimeType: 'image/png' }],
    buffers: [{ byteLength: binary.length }],
    bufferViews,
    accessors: [
      { bufferView: 0, componentType: 5126, count: vertices, type: 'VEC3', min: [-2, -0.25, -2], max: [2, 0.25, 2] },
      { bufferView: 1, componentType: 5126, count: vertices, type: 'VEC2' },
      { bufferView: 2, componentType: 5125, count: index.length, type: 'SCALAR' }
    ]
  };
  let text = JSON.stringify(json);
  text += ' '.repeat((4 - (text.length % 4)) % 4);
  const words = (...values) => Buffer.from(new Uint32Array(values).buffer);
  return Buffer.concat([
    words(0x46546c67, 2, 28 + text.length + binary.length),
    words(text.length, 0x4e4f534a), Buffer.from(text),
    words(binary.length, 0x004e4942), binary
  ]);
}

// --- Server ----------------------------------------------------------------

const work = mkdtempSync(join(tmpdir(), 'visor-bench-'));
const dist = join(work, 'dist');
const image = png(2048);
const models = Object.fromEntries(Object.entries(MODELS).map(([name, n]) => [name, glb(n, image)]));
let current = 'small';

const server = createServer((request, response) => {
  const path = new URL(request.url, 'http://x').pathname;
  const json = body => response.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(body));
  if (request.method === 'POST') return request.resume().on('end', () => json({ job_id: current }));
  if (path.endsWith('/model')) {
    return response.writeHead(200, { 'content-type': 'model/gltf-binary' }).end(models[current]);
  }
  if (path.startsWith('/api/jobs/')) {
    return json({ job_id: current, status: 'completed', stage: 'Finished', progress: 100, artifacts: {} });
  }
  try {
    const file = join(dist, path === '/' ? 'index.html' : path);
    const type = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml' };
    const body = readFileSync(file);
    response.writeHead(200, { 'content-type': type[extname(file)] ?? 'application/octet-stream' }).end(body);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise(done => server.listen(0, '127.0.0.1', done));
const origin = `http://127.0.0.1:${server.address().port}`;

execFileSync('npx', ['vite', 'build', '--outDir', dist, '--logLevel', 'error'], {
  cwd: ROOT, stdio: 'inherit', env: { ...process.env, VITE_API_BASE_URL: origin }
});

// --- Browser ---------------------------------------------------------------

// Counts WebGL objects and ImageBitmaps that were created and not yet freed.
// Only weak references are kept, so nothing is held alive by the counting.
const probe = `(() => {
  const contexts = [];
  const bitmaps = [];
  const counts = new WeakMap();
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (...args) {
    const gl = getContext.apply(this, args);
    if (gl && !counts.has(gl)) { counts.set(gl, {}); contexts.push(new WeakRef(gl)); }
    return gl;
  };
  for (const kind of ['Buffer', 'Texture', 'VertexArray', 'Program']) {
    for (const [verb, step] of [['create', 1], ['delete', -1]]) {
      const original = WebGL2RenderingContext.prototype[verb + kind];
      WebGL2RenderingContext.prototype[verb + kind] = function (...args) {
        const own = counts.get(this);
        if (own && (step > 0 || args[0])) own[kind] = (own[kind] || 0) + step;
        return original.apply(this, args);
      };
    }
  }
  const decode = window.createImageBitmap;
  window.createImageBitmap = async (...args) => {
    const bitmap = await decode(...args);
    bitmaps.push(new WeakRef(bitmap));
    return bitmap;
  };
  window.liveResources = () => {
    const live = { contexts: 0, Buffer: 0, Texture: 0, VertexArray: 0, Program: 0, openBitmaps: 0 };
    for (const ref of contexts) {
      const gl = ref.deref();
      if (!gl || gl.isContextLost()) continue;
      live.contexts++;
      for (const [kind, count] of Object.entries(counts.get(gl))) live[kind] += count;
    }
    live.openBitmaps = bitmaps.filter(ref => ref.deref()?.width > 0).length;
    return live;
  };
})();`;

const sleep = ms => new Promise(done => setTimeout(done, ms));
const profile = join(work, 'profile');
const chrome = spawn(CHROME, [
  '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run',
  '--use-angle=vulkan', '--enable-features=Vulkan', '--ignore-gpu-blocklist',
  '--disable-gpu-vsync', '--disable-frame-rate-limit', '--window-size=1280,900', 'about:blank'
], { stdio: 'ignore', detached: true });

let socket;
try {
  let port;
  for (let i = 0; i < 100 && !port; i++) {
    await sleep(100);
    try { port = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0]; } catch {}
  }
  const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  socket = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
  await new Promise(done => { socket.onopen = done; });

  let sequence = 0;
  const pending = new Map();
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    pending.get(message.id)?.(message);
    pending.delete(message.id);
  };
  const send = (method, params = {}) => new Promise((done, fail) => {
    pending.set(++sequence, m => (m.error ? fail(new Error(m.error.message)) : done(m.result)));
    socket.send(JSON.stringify({ id: sequence, method, params }));
  });
  const evaluate = async expression => {
    const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  const until = async expression => {
    for (let i = 0; i < 1200; i++) {
      if (await evaluate(expression)) return;
      await sleep(50);
    }
    throw new Error(`Timed out waiting for: ${expression}`);
  };

  // Resident memory of Chrome's GPU process, and VRAM in use on the whole machine (amdgpu only).
  const gpuProcessMB = () => {
    for (const pid of readdirSync('/proc').filter(name => /^\d+$/.test(name))) {
      try {
        const command = readFileSync(`/proc/${pid}/cmdline`, 'utf8');
        if (!command.includes('--type=gpu-process') || !command.includes(profile)) continue;
        return Math.round(Number(/VmRSS:\s+(\d+)/.exec(readFileSync(`/proc/${pid}/status`, 'utf8'))[1]) / 1024);
      } catch {}
    }
    return null;
  };
  const vramMB = () => {
    let total = 0;
    try {
      for (const card of readdirSync('/sys/class/drm').filter(name => /^card\d+$/.test(name))) {
        try { total += Number(readFileSync(`/sys/class/drm/${card}/device/mem_info_vram_used`, 'utf8')); } catch {}
      }
    } catch {}
    return total ? Math.round(total / 2 ** 20) : null;
  };
  const memory = async () => {
    await send('HeapProfiler.collectGarbage');
    await sleep(500);
    await send('HeapProfiler.collectGarbage');
    const heap = await send('Runtime.getHeapUsage');
    return {
      ...(await evaluate('liveResources()')),
      jsMB: Math.round((heap.usedSize + (heap.backingStorageSize ?? 0)) / 2 ** 20),
      gpuProcessMB: gpuProcessMB(),
      vramMB: vramMB()
    };
  };

  await send('Page.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', { source: probe });
  const video = join(work, 'clip.mp4');
  writeFileSync(video, 'not a real video; the stand-in API does not read it');

  const open = async () => {
    await send('Page.navigate', { url: origin });
    await until('document.readyState === "complete" && !!window.liveResources');
  };

  await open();
  const gpu = await evaluate(`(() => {
    const gl = document.createElement('canvas').getContext('webgl2');
    const info = gl?.getExtension('WEBGL_debug_renderer_info');
    return info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : 'no WebGL2';
  })()`);
  const report = {
    chrome: (await send('Browser.getVersion')).product,
    cpu: cpus()[0].model,
    ramGB: Math.round(totalmem() / 2 ** 30),
    webglRenderer: gpu,
    cycles: CYCLES,
    models: {}
  };

  for (const name of Object.keys(models)) {
    current = name;
    await open();
    const idle = await memory();
    const loads = [];
    let shown;
    let fps;
    let first;
    let lastBeforeGC;
    let last;
    for (let cycle = 1; cycle <= CYCLES; cycle++) {
      const { root } = await send('DOM.getDocument');
      const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: '#videoInput' });
      await evaluate('window.started = performance.now()');
      // Choosing the file fires "change", which starts the upload.
      await send('DOM.setFileInputFiles', { nodeId, files: [video] });
      loads.push(await evaluate(`new Promise((done, fail) => {
        const deadline = started + 60000;
        const check = () => {
          if (document.querySelector('#modelViewer canvas')) {
            requestAnimationFrame(() => requestAnimationFrame(() => done(performance.now() - started)));
          } else if (performance.now() > deadline) fail(new Error('the model did not load'));
          else requestAnimationFrame(check);
        };
        check();
      })`));
      if (cycle === 1) {
        shown = await memory();
        fps = await evaluate(`new Promise(done => {
          let frames = 0;
          const start = performance.now();
          const tick = now => {
            frames++;
            if (now - start < 3000) requestAnimationFrame(tick);
            else done(Math.round(frames * 1000 / (now - start)));
          };
          requestAnimationFrame(tick);
        })`);
      }
      await evaluate('document.querySelector("#newJobButton").click()');
      if (cycle === 1) first = await memory();
      if (cycle === CYCLES) {
        // Read first without collecting: cycles 2 onwards have run with no forced collection.
        lastBeforeGC = await evaluate('liveResources()');
        last = await memory();
      }
    }
    loads.sort((a, b) => a - b);
    report.models[name] = {
      triangles: 2 * MODELS[name] ** 2,
      glbMB: Number((models[name].length / 2 ** 20).toFixed(1)),
      medianLoadMs: Math.round(loads[Math.floor(loads.length / 2)]),
      fps,
      idle,
      shown,
      afterClose1: first,
      [`afterClose${CYCLES}BeforeGC`]: lastBeforeGC,
      [`afterClose${CYCLES}`]: last
    };
  }

  // Loads the gallery sample repeatedly. It is downloaded from GitHub.
  if (process.argv.includes('--gallery')) {
    await open();
    for (let i = 0; i < 5; i++) {
      await evaluate('document.querySelector("#loadSampleModel").click()');
      await until('/loaded|failed/.test(document.querySelector("#galleryStatus").textContent)');
      if (!(await evaluate('document.querySelector("#galleryStatus").textContent.includes("loaded.")'))) {
        throw new Error('The gallery sample did not load.');
      }
      await sleep(500);
    }
    const afterLoad5BeforeGC = await evaluate('liveResources()');
    report.gallery = { afterLoad5BeforeGC, afterLoad5: await memory() };
  }

  console.log(JSON.stringify(report, null, 2));
} finally {
  socket?.close();
  server.close();
  server.closeAllConnections();
  // Chrome was started in its own process group, so this stops its helpers too.
  const closed = new Promise(done => chrome.once('exit', done));
  process.kill(-chrome.pid);
  await closed;
  await sleep(500);
  rmSync(work, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
