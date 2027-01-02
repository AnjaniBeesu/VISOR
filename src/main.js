
import './style.css';
import './gallery.js';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const slider = document.querySelector('#progressSlider');
const scene = document.querySelector('#scene');
const photo = document.querySelector('#scenePhoto');
const points = document.querySelector('#pointLayer');
const model = document.querySelector('#modelLayer');
const fill = document.querySelector('#rangeFill');
const statusText = document.querySelector('#statusText');
const stageCount = document.querySelector('#stageCount');
const stageIndex = document.querySelector('#stageIndex');
const stageDescription = document.querySelector('#stageDescription');
const coordText = document.querySelector('#coordText');
const ticks = [...document.querySelectorAll('.range-ticks span')];

const stages = [
  {name:'SOURCE FOOTAGE', count:'01 — 04', index:'01', coord:'FRAME 024 · RGB', description:'Original footage — the captured environment, just as it was recorded.'},
  {name:'FEATURE POINTS', count:'02 — 04', index:'02', coord:'FEATURES 1,284 · TRACKING', description:'Distinct visual features are detected and tracked across consecutive frames.'},
  {name:'SPATIAL WIREFRAME', count:'03 — 04', index:'03', coord:'POSES 024 · GEOMETRY', description:'Camera movement and matching features reveal the underlying spatial structure.'},
  {name:'3D RECONSTRUCTION', count:'04 — 04', index:'04', coord:'SCENE 001 · RECONSTRUCTED', description:'A reconstructed architectural scene emerges — ready for interactive exploration.'}
];

const featurePoints = [
  [285,440],[480,310],[820,310],[1010,430],[810,550],[470,550],[285,260],[480,135],[820,135],[1010,250],[625,45],[625,260],[350,300],[430,245],[865,285],[940,330],[530,390],[590,350],[690,350],[755,390],[245,205],[320,248],[510,105],[580,145],[610,250],[675,287],[390,180],[735,220],[550,500],[900,470],[200,390],[980,370],[420,90],[760,120],[560,310],[690,500],[340,470],[875,190],[600,80],[450,420]
];

points.innerHTML = featurePoints.map(([x,y],i)=>'<circle class="feature-point" cx="'+x+'" cy="'+y+'" r="'+(i%4===0?3.4:2.2)+'" style="--delay:'+((i%12)*22)+'ms" />').join('');

function render(value) {
  const progress = Number(value);
  const pointOpacity = Math.min(1, Math.max(0, (progress - 8) / 28));
  const wireOpacity = Math.min(1, Math.max(0, (progress - 34) / 30));
  const modelOpacity = Math.min(1, Math.max(0, (progress - 67) / 27));
  const photoOpacity = 1 - Math.min(1, Math.max(0, (progress - 48) / 45));
  const stage = progress < 20 ? 0 : progress < 48 ? 1 : progress < 76 ? 2 : 3;

  points.style.opacity = pointOpacity;
  points.style.transform = 'scale('+(1 + progress/1500)+')';
  scene.style.setProperty('--wire-opacity', wireOpacity);
  scene.style.setProperty('--photo-opacity', photoOpacity);
  model.style.opacity = modelOpacity;
  model.style.transform = 'translate(-50%, -50%) scale('+(0.88 + modelOpacity*0.12)+')';
  fill.style.width = progress + '%';
  slider.style.setProperty('--progress', progress + '%');
  statusText.textContent = stages[stage].name;
  stageCount.textContent = stages[stage].count;
  stageIndex.textContent = stages[stage].index;
  stageDescription.textContent = stages[stage].description;
  coordText.textContent = stages[stage].coord;
  ticks.forEach((tick,i)=>tick.classList.toggle('active', i===stage));
}

slider.addEventListener('input', event => render(event.target.value));
document.querySelector('#resetButton').addEventListener('click',()=>{
  slider.value=0;
  render(0);
});

ticks.forEach((tick,i)=>tick.addEventListener('click',()=>{
  const values=[0,28,62,100];
  slider.value=values[i];
  render(values[i]);
}));

// Subtle pointer parallax keeps the scene feeling like a physical surface.
scene.addEventListener('pointermove', event => {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const rect=scene.getBoundingClientRect();
  const x=(event.clientX-rect.left)/rect.width-.5;
  const y=(event.clientY-rect.top)/rect.height-.5;
  model.querySelector('.architecture-model').style.transform='rotateX('+(y*-3)+'deg) rotateY('+(x*4)+'deg)';
});

scene.addEventListener('pointerleave',()=>{
  model.querySelector('.architecture-model').style.transform='';
});

document.querySelector('.menu-button').addEventListener('click',()=>{
  document.querySelector('.nav-links').classList.toggle('menu-open');
});

render(0);

// VISOR reconstruction studio — real backend integration.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const videoInput = document.querySelector('#videoInput');
const dropZone = document.querySelector('#dropZone');
const jobPanel = document.querySelector('#jobPanel');
const uploadButton = document.querySelector('.upload-button');

let activeJob = null;
let pollTimer = null;
let viewerCleanup = null;
let previewCleanup = null;
let previewLoadedJob = null;
let isPolling = false;

async function readApiResponse(response) {
  try {
    return await response.json();
  } catch {
    return {};
  }
}


function getApiErrorMessage(status, detail = '') {
  const message = typeof detail === 'string' ? detail.toLowerCase() : '';

  if (status === 413) {
    return 'Your video exceeds the 250 MB limit. Choose a smaller video.';
  }

  if (status === 415) {
    return 'Unsupported file format. Please upload an MP4 or MOV video.';
  }

  if (status === 400) {
    return 'The selected video is empty. Please choose another video.';
  }

  if (status === 422) {
    if (
      message.includes('metadata') ||
      message.includes('dimensions are invalid') ||
      message.includes('frame rate is invalid') ||
      message.includes('duration is invalid')
    ) {
      return 'The video contains invalid or incomplete metadata. Please choose another video.';
    }
    if (message.includes('not a readable video')) {
      return 'The uploaded file is corrupted or unreadable. Please choose another video.';
    }
    if (message.includes('no video stream')) {
      return 'No video stream was found in this file. Please upload a valid MP4 or MOV video.';
    }
    if (message.includes('container') || message.includes('must contain an mp4 or mov')) {
      return 'The file content is not a supported MP4 or MOV video.';
    }
    if (message.includes('duration')) {
      return 'Video duration must be between 30 and 120 seconds.';
    }
    if (message.includes('resolution') || message.includes('720p')) {
      return 'Video resolution must be at least 720p.';
    }
    if (message.includes('fps') || message.includes('frame rate')) {
      return 'Video frame rate must be between 15 and 60 FPS.';
    }

    return 'The video could not be validated. Check the format, duration, resolution, and frame rate.';
  }

  if (status === 503) {
    return 'Video validation is temporarily unavailable. Please try again later.';
  }

  if (status === 404) {
    return 'The requested reconstruction job was not found.';
  }

  if (status >= 500) {
    return 'The VISOR server encountered a problem. Please try again later.';
  }

  return 'VISOR could not complete the request. Please check your video and try again.';
}


function showUploadError(message) {
  jobPanel.hidden = false;
  document.querySelector('#jobTitle').textContent = 'Check your video';
  document.querySelector('#jobState').textContent = 'NEEDS ATTENTION';
  document.querySelector('#jobStage').textContent = 'Upload validation';
  document.querySelector('#jobMessage').textContent = message;
  document.querySelector('#jobError').hidden = true;
  document.querySelector('#jobProgressFill').style.width = '0%';
  document.querySelector('#jobPercent').textContent = '0%';
}

function validateClientFile(file) {
  if (!file) return 'Choose a video first.';
  const ext = file.name.toLowerCase().split('.').pop();
  if (!['mp4', 'mov'].includes(ext)) return 'Only MP4 and MOV videos are supported.';
  if (file.size > 250 * 1024 * 1024) return 'The maximum file size is 250 MB.';
  if (file.size === 0) return 'The selected file is empty.';
  return null;
}

function resetPreview() {
  document.querySelector('#previewResult').hidden = true;
  document.querySelector('#previewViewer').innerHTML = '';
  document.querySelector('#previewStatus').textContent = 'WAITING';

  previewLoadedJob = null;

  if (previewCleanup) {
    previewCleanup();
    previewCleanup = null;
  }
}

async function uploadVideo(file) {
  const problem = validateClientFile(file);
  if (problem) {
    showUploadError(problem);
    return;
  }

  clearInterval(pollTimer);
  activeJob = null;

  jobPanel.hidden = false;
  jobPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });

  document.querySelector('#jobTitle').textContent = file.name;
  document.querySelector('#jobState').textContent = 'UPLOADING';
  document.querySelector('#jobStage').textContent = 'Uploading source footage';
  document.querySelector('#jobMessage').textContent =
    'Sending your video to the VISOR reconstruction API…';
  document.querySelector('#jobProgressFill').style.width = '3%';
  document.querySelector('#jobPercent').textContent = '—';
  document.querySelector('#jobError').hidden = true;
  document.querySelector('#frameResults').innerHTML = '';
  document.querySelector('#frameResults').dataset.job = '';
  document.querySelector('#modelResult').hidden = true;

  resetPreview();

  if (viewerCleanup) {
    viewerCleanup();
    viewerCleanup = null;
  }

  const body = new FormData();
  body.append('video', file);

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 120000);

  try {
    const response = await fetch(API_BASE + '/api/jobs', {
      method: 'POST',
      body,
      signal: controller.signal
    });

    const payload = await readApiResponse(response);

    if (!response.ok) {
      showUploadError(getApiErrorMessage(response.status, payload.detail));
      return;
    }

    if (!payload.job_id) {
      showUploadError('The VISOR API returned an invalid response. Please try again.');
      return;
    }

    activeJob = payload.job_id;
    await pollJob();

    if (activeJob) {
      pollTimer = setInterval(pollJob, 3000);
    }
  } catch (error) {
    if (error.name === 'AbortError') {
      showUploadError('The upload took too long. Check your connection and try again.');
    } else {
      showUploadError(
        'Cannot reach the VISOR API. Check that the API is running and VITE_API_BASE_URL points to the correct address.'
      );
    }
  } finally {
    clearTimeout(timeout);
  }
}

function getReconstructionErrorMessage(error = '') {
  const message = typeof error === 'string' ? error.toLowerCase() : '';

  if (message.includes('not enough frames') || message.includes('too few usable frames')) {
    return 'VISOR could not find enough usable frames. Record a steadier walkthrough with more overlapping views.';
  }

  if (message.includes('colmap is not installed')) {
    return 'The reconstruction worker is missing a required component. Please contact the project maintainer.';
  }

  if (message.includes('no usable sparse reconstruction')) {
    return 'VISOR could not match enough viewpoints. Try a slower walkthrough with more overlapping views.';
  }

  if (message.includes('incomplete surface')) {
    return 'VISOR could not build a complete 3D surface. Try recording a slower walkthrough with more overlapping views.';
  }

  if (message.includes('export') || message.includes('glb')) {
    return 'VISOR could not prepare the 3D model. Please try again later.';
  }

  return 'Reconstruction could not be completed. Try a steadier video with more overlapping views, or try again later.';
}

async function pollJob() {
  if (!activeJob || isPolling) return;

  isPolling = true;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);

  try {
    const response = await fetch(
      API_BASE + '/api/jobs/' + encodeURIComponent(activeJob),
      { signal: controller.signal }
    );

    const job = await readApiResponse(response);

    if (!response.ok) {
      if (response.status === 404) {
        clearInterval(pollTimer);
        activeJob = null;
        document.querySelector('#jobMessage').textContent =
          getApiErrorMessage(response.status, job.detail);
        return;
      }

      throw new Error('API_ERROR_' + response.status);
    }

    if (!job.status) {
      throw new Error('INVALID_RESPONSE');
    }

    document.querySelector('#jobTitle').textContent =
      job.status === 'completed'
        ? 'Your space is ready'
        : 'Reconstructing your environment';

    document.querySelector('#jobState').textContent = job.status.toUpperCase();
    document.querySelector('#jobStage').textContent = job.stage || 'Processing';
    document.querySelector('#jobMessage').textContent =
      job.message || 'VISOR is processing your reconstruction.';

    const progress = Math.min(100, Math.max(0, Number(job.progress) || 0));
    document.querySelector('#jobProgressFill').style.width = progress + '%';
    document.querySelector('#jobPercent').textContent = progress + '%';

    if (job.frames?.length) renderFrameGallery(job);

    // Load the intermediate point cloud once it becomes available.
    if (
      job.artifacts?.dense_point_cloud === 'dense/fused.ply' &&
      previewLoadedJob !== job.job_id
    ) {
      previewLoadedJob = job.job_id;

      const previewPanel = document.querySelector('#previewResult');
      previewPanel.hidden = false;

      document.querySelector('#previewStatus').textContent =
        'INTERMEDIATE PREVIEW - AVAILABLE';

      const previewUrl =
        API_BASE + '/api/jobs/' +
        encodeURIComponent(job.job_id) +
        '/previews/dense-point-cloud';

      await mountPreviewViewer(previewUrl);
    }

    if (job.status === 'completed' || job.status === 'failed') {
      clearInterval(pollTimer);

      if (previewLoadedJob !== job.job_id) {
        const previewPanel = document.querySelector('#previewResult');
        previewPanel.hidden = false;

        document.querySelector('#previewStatus').textContent =
          'PREVIEW UNAVAILABLE';

        document.querySelector('#previewViewer').innerHTML =
          '<div class="viewer-placeholder">' +
          'The intermediate point cloud was not generated for this job.' +
          '</div>';
      }

      if (job.status === 'completed') {
        await showModel(job);
      } else {
        const error = document.querySelector('#jobError');
        error.hidden = false;
        error.textContent = getReconstructionErrorMessage(job.error);
      }

      activeJob = null;
    }
  } catch (error) {
    if (error.name === 'AbortError') {
      document.querySelector('#jobMessage').textContent =
        'The status check timed out. VISOR will try again automatically.';
    } else {
      document.querySelector('#jobMessage').textContent =
        'Connection interrupted. Check the API connection. VISOR will retry automatically.';
    }
  } finally {
    clearTimeout(timeout);
    isPolling = false;
  }
}

function renderFrameGallery(job) {
  const container = document.querySelector('#frameResults');
  if (container.dataset.job === job.job_id) return;
  container.dataset.job = job.job_id;

  const title = document.createElement('div');
  title.className = 'frames-title';
  title.textContent = 'EXTRACTED KEYFRAMES | ' + job.frames.length + ' USABLE FRAMES';
  container.append(title);

  job.frames.slice(0, 8).forEach((name, index) => {
    const image = document.createElement('img');
    image.loading = 'lazy';
    image.alt = 'Extracted video frame ' + (index + 1);
    image.src = API_BASE + '/api/jobs/' + job.job_id + '/frames/' + encodeURIComponent(name);
    container.append(image);
  });
}

async function showModel(job) {
  const panel = document.querySelector('#modelResult');
  panel.hidden = false;

  const modelUrl = API_BASE + '/api/jobs/' + job.job_id + '/model';
  document.querySelector('#downloadModel').href = modelUrl;

  const stats = job.artifacts?.stats || {};
  document.querySelector('#modelStats').textContent =
    (stats.vertices ?? '—') + ' VERTICES  /  ' +
    (stats.triangles ?? '—') + ' TRIANGLES  /  ' +
    (stats.points ?? '—') + ' POINTS';

  await mountModelViewer(modelUrl);
}

async function mountModelViewer(url) {
  const host = document.querySelector('#modelViewer');

  if (viewerCleanup) {
    viewerCleanup();
    viewerCleanup = null;
  }

  host.innerHTML = '';

  let renderer;
  let controls;
  let frame;
  let resize;

  const showViewerError = message => {
    if (renderer) renderer.dispose();
    if (controls) controls.dispose();

    host.innerHTML = '';
    const placeholder = document.createElement('div');
    placeholder.className = 'viewer-placeholder';
    placeholder.textContent = message;
    host.append(placeholder);
  };

  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);

    let buffer;

    try {
      const response = await fetch(url, { signal: controller.signal });

      if (!response.ok) {
        if (response.status === 404) {
          throw new Error('MODEL_MISSING');
        }
        throw new Error('MODEL_REQUEST_FAILED');
      }

      buffer = await response.arrayBuffer();
    } finally {
      clearTimeout(timeout);
    }

    const loader = new GLTFLoader();

    const gltf = await new Promise((resolve, reject) => {
      loader.parse(buffer, '', resolve, reject);
    });

    const scene3D = new THREE.Scene();
    scene3D.background = new THREE.Color(0x080a10);

    const width = host.clientWidth || 640;
    const camera = new THREE.PerspectiveCamera(45, width / 420, 0.01, 10000);
    camera.position.set(3, 2.4, 4);

    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, 420);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    host.append(renderer.domElement);

    scene3D.add(new THREE.HemisphereLight(0xc9d8ff, 0x252b3b, 2.1));

    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(4, 7, 5);
    scene3D.add(key);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;

    const object = gltf.scene;
    const box = new THREE.Box3().setFromObject(object);
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());

    object.position.sub(center);
    scene3D.add(object);

    const maxDim = Math.max(size.x, size.y, size.z) || 1;
    camera.position.set(maxDim * 1.7, maxDim * 1.25, maxDim * 1.7);
    camera.near = maxDim / 1000;
    camera.far = maxDim * 100;
    camera.updateProjectionMatrix();

    controls.target.set(0, 0, 0);
    controls.update();

    const animate = () => {
      frame = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene3D, camera);
    };

    animate();

    resize = () => {
      const currentWidth = host.clientWidth;
      if (!currentWidth) return;

      camera.aspect = currentWidth / 420;
      camera.updateProjectionMatrix();
      renderer.setSize(currentWidth, 420);
    };

    window.addEventListener('resize', resize);

    viewerCleanup = () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', resize);
      controls.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  } catch (error) {
    if (error.name === 'AbortError') {
      showViewerError('The model download timed out. Check your connection and try again.');
    } else if (error.message === 'MODEL_MISSING') {
      showViewerError('The 3D model is not available. Try running the reconstruction again.');
    } else if (error.message === 'MODEL_REQUEST_FAILED') {
      showViewerError('VISOR could not retrieve the 3D model. Check your connection or try again later.');
    } else if (error.message?.toLowerCase().includes('webgl')) {
      showViewerError('3D preview is unavailable in this browser or device. You can download the GLB instead.');
    } else {
      showViewerError('The 3D preview could not be loaded. You can download the GLB model to inspect it.');
    }
  }
}

async function mountPreviewViewer(url) {
  const host = document.querySelector('#previewViewer');

  if (previewCleanup) {
    previewCleanup();
    previewCleanup = null;
  }

  host.innerHTML = '';

  let renderer;
  let controls;
  let frame;
  let resize;
  let geometry;
  let material;

  const showError = message => {
    if (frame) cancelAnimationFrame(frame);
    if (resize) window.removeEventListener('resize', resize);
    if (controls) controls.dispose();
    if (geometry) geometry.dispose();
    if (material) material.dispose();
    if (renderer) renderer.dispose();

    previewCleanup = null;

    document.querySelector('#previewStatus').textContent =
      'PREVIEW FAILED';

    host.innerHTML = '';
    const placeholder = document.createElement('div');
    placeholder.className = 'viewer-placeholder';
    placeholder.textContent = message;
    host.append(placeholder);
  };

  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);

    try {
      const response = await fetch(url, { signal: controller.signal });

      if (!response.ok) {
        throw new Error('PREVIEW_REQUEST_FAILED');
      }

      const loader = new PLYLoader();
      const buffer = await response.arrayBuffer();

      geometry = loader.parse(buffer);
    } finally {
      clearTimeout(timeout);
    }

    if (!geometry.attributes.position?.count) {
      throw new Error('PREVIEW_EMPTY');
    }

    geometry.computeBoundingBox();

    const box = geometry.boundingBox;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());

    geometry.translate(-center.x, -center.y, -center.z);

    material = new THREE.PointsMaterial({
      size: 0.025,
      vertexColors: Boolean(geometry.attributes.color),
      color: geometry.attributes.color ? 0xffffff : 0x8fc7ff,
      sizeAttenuation: true
    });

    const cloud = new THREE.Points(geometry, material);

    const scene3D = new THREE.Scene();
    scene3D.background = new THREE.Color(0x080a10);
    scene3D.add(cloud);

    const width = host.clientWidth || 640;
    const camera = new THREE.PerspectiveCamera(45, width / 420, 0.01, 10000);

    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, 420);
    host.append(renderer.domElement);

    const maxDim = Math.max(size.x, size.y, size.z) || 1;

    camera.position.set(maxDim * 1.7, maxDim * 1.25, maxDim * 1.7);
    camera.near = Math.max(maxDim / 1000, 0.001);
    camera.far = maxDim * 100;
    camera.updateProjectionMatrix();

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.target.set(0, 0, 0);
    controls.update();

    const animate = () => {
      frame = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene3D, camera);
    };

    animate();

    resize = () => {
      const currentWidth = host.clientWidth;
      if (!currentWidth) return;

      camera.aspect = currentWidth / 420;
      camera.updateProjectionMatrix();
      renderer.setSize(currentWidth, 420);
    };

    window.addEventListener('resize', resize);

    previewCleanup = () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', resize);
      controls.dispose();
      geometry.dispose();
      material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  } catch (error) {
    if (error.name === 'AbortError') {
      showError('The point-cloud preview timed out.');
    } else if (error.message === 'PREVIEW_EMPTY') {
      showError('The point-cloud artifact contains no preview points.');
    } else {
      showError('The intermediate point-cloud preview could not be loaded.');
    }
  }
}

uploadButton.addEventListener('click', event => {
  if (!videoInput.files?.length) return;
});

videoInput.addEventListener('change', () => {
  if (videoInput.files?.[0]) uploadVideo(videoInput.files[0]);
});

dropZone.addEventListener('dragover', event => {
  event.preventDefault();
  dropZone.classList.add('dragging');
});

dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragging'));

dropZone.addEventListener('drop', event => {
  event.preventDefault();
  dropZone.classList.remove('dragging');
  const file = event.dataTransfer.files?.[0];
  if (file) uploadVideo(file);
});

document.querySelector('#newJobButton').addEventListener('click', () => {
  clearInterval(pollTimer);
  activeJob = null;
  videoInput.value = '';

  document.querySelector('#frameResults').innerHTML = '';
  document.querySelector('#frameResults').dataset.job = '';
  document.querySelector('#modelResult').hidden = true;

  resetPreview();

  jobPanel.hidden = true;
  document.querySelector('#upload').scrollIntoView({ behavior: 'smooth' });

  if (viewerCleanup) {
    viewerCleanup();
    viewerCleanup = null;
  }
});
