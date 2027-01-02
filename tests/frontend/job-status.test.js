import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import {
  $, API, chooseFile, completedJob, hang, jobStatus, loadApp, mockApi, nextPoll, reply, settle, text, videoFile
} from './helpers.js';
import { viewer } from './three-mocks.js';

async function startJob(handlers) {
  const calls = mockApi(handlers);
  await chooseFile(videoFile());
  return calls;
}

beforeEach(async () => {
  vi.useFakeTimers();
  await loadApp();
});

afterEach(() => vi.useRealTimers());

describe('a running job', () => {
  test('shows the status and keeps checking every three seconds', async () => {
    const calls = await startJob({
      job: [
        reply(jobStatus({ status: 'queued', stage: 'Waiting', message: 'In the queue.', progress: 0 })),
        reply(jobStatus({ stage: 'Matching features', message: 'Comparing frames.', progress: 45 }))
      ]
    });

    expect(text('#jobTitle')).toBe('Reconstructing your environment');
    expect(text('#jobState')).toBe('QUEUED');
    expect(text('#jobStage')).toBe('Waiting');
    expect(text('#jobMessage')).toBe('In the queue.');
    expect(text('#jobPercent')).toBe('0%');

    await vi.advanceTimersByTimeAsync(2999);
    expect(calls.job).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls.job).toHaveLength(2);

    expect(text('#jobState')).toBe('PROCESSING');
    expect(text('#jobStage')).toBe('Matching features');
    expect(text('#jobMessage')).toBe('Comparing frames.');
    expect(text('#jobPercent')).toBe('45%');
    expect($('#jobProgressFill').style.width).toBe('45%');
  });

  test.each([[-5, '0%'], [140, '100%'], ['soon', '0%'], [undefined, '0%']])(
    'progress %j is shown as %s',
    async (progress, shown) => {
      await startJob({ job: reply(jobStatus({ progress })) });

      expect(text('#jobPercent')).toBe(shown);
      expect($('#jobProgressFill').style.width).toBe(shown);
    }
  );

  test('uses default wording when the API sends no stage or message', async () => {
    await startJob({ job: reply({ job_id: 'job-1', status: 'processing' }) });

    expect(text('#jobStage')).toBe('Processing');
    expect(text('#jobMessage')).toBe('VISOR is processing your reconstruction.');
  });

  test('does not send a second check while one is still open', async () => {
    const calls = await startJob({ job: [reply(jobStatus()), hang] });
    await nextPoll();
    await nextPoll();
    await nextPoll();

    expect(calls.job).toHaveLength(2);
  });

  test('shows the first eight frames, once', async () => {
    const frames = Array.from({ length: 10 }, (_, i) => `frame ${i}.jpg`);
    await startJob({ job: reply(jobStatus({ frames })) });
    await nextPoll();

    const images = [...document.querySelectorAll('#frameResults img')];
    expect(images).toHaveLength(8);
    expect(images[0].src).toBe(API + '/api/jobs/job-1/frames/frame%200.jpg');
    expect(images[0].alt).toBe('Extracted video frame 1');
    expect(document.querySelectorAll('#frameResults .frames-title')).toHaveLength(1);
    expect(text('#frameResults .frames-title')).toContain('10 USABLE FRAMES');
  });
});

test.each([
  ['completed', completedJob()],
  ['failed', jobStatus({ status: 'failed' })]
])('a job that has already %s at the first check is not checked again', async (_, job) => {
  const calls = await startJob({ job: reply(job) });
  await nextPoll();
  await nextPoll();

  expect(calls.job).toHaveLength(1);
});

describe('connection problems while checking', () => {
  const interrupted = 'Connection interrupted. Check the API connection. VISOR will retry automatically.';

  test.each([
    ['the network fails', () => { throw new TypeError('Failed to fetch'); }],
    ['the server has an error', reply({}, 500)],
    ['the reply has no status', reply({})]
  ])('keeps trying when %s', async (_, problem) => {
    await startJob({ job: [reply(jobStatus()), problem, reply(jobStatus({ message: 'Back again.' }))] });

    await nextPoll();
    expect(text('#jobMessage')).toBe(interrupted);

    await nextPoll();
    expect(text('#jobMessage')).toBe('Back again.');
  });

  test('gives up on one check after 15 seconds, then tries again', async () => {
    const calls = await startJob({ job: [hang, reply(jobStatus())] });

    await vi.advanceTimersByTimeAsync(15_000);
    expect(text('#jobMessage')).toBe('The status check timed out. VISOR will try again automatically.');

    await nextPoll();
    expect(calls.job).toHaveLength(2);
    expect(text('#jobMessage')).toBe('Working on it.');
  });

  test('stops when the job no longer exists', async () => {
    const calls = await startJob({ job: [reply(jobStatus()), reply({ detail: 'Job not found' }, 404)] });
    await nextPoll();
    await nextPoll();
    await nextPoll();

    expect(text('#jobMessage')).toBe('The requested reconstruction job was not found.');
    expect(calls.job).toHaveLength(2);
  });
});

describe('a failed job', () => {
  test.each([
    ['Not enough frames', 'VISOR could not find enough usable frames. Record a steadier walkthrough with more overlapping views.'],
    ['Too few usable frames: 4', 'VISOR could not find enough usable frames. Record a steadier walkthrough with more overlapping views.'],
    ['COLMAP is not installed', 'The reconstruction worker is missing a required component. Please contact the project maintainer.'],
    ['No usable sparse reconstruction', 'VISOR could not match enough viewpoints. Try a slower walkthrough with more overlapping views.'],
    ['Incomplete surface', 'VISOR could not build a complete 3D surface. Try recording a slower walkthrough with more overlapping views.'],
    ['GLB was not written', 'VISOR could not prepare the 3D model. Please try again later.'],
    ['Command failed: colmap patch_match_stereo\nCannot enumerate GPU devices: CUDA driver version is insufficient', 'This VISOR server cannot run dense reconstruction, which needs an NVIDIA GPU with CUDA. Recording the video again will not help.'],
    ['Segmentation fault', 'Reconstruction could not be completed. Try a steadier video with more overlapping views, or try again later.'],
    [undefined, 'Reconstruction could not be completed. Try a steadier video with more overlapping views, or try again later.']
  ])('explains %j and stops checking', async (error, message) => {
    const calls = await startJob({ job: [reply(jobStatus()), reply(jobStatus({ status: 'failed', error }))] });
    await nextPoll();
    await nextPoll();

    expect(text('#jobState')).toBe('FAILED');
    expect($('#jobError').hidden).toBe(false);
    expect(text('#jobError')).toBe(message);
    expect($('#modelResult').hidden).toBe(true);
    expect(calls.job).toHaveLength(2);
  });
});

describe('a completed job', () => {
  test('shows the model and its download link, and stops checking', async () => {
    const calls = await startJob({ job: [reply(jobStatus()), reply(completedJob())] });
    await nextPoll();
    await nextPoll();

    expect(text('#jobTitle')).toBe('Your space is ready');
    expect(text('#jobState')).toBe('COMPLETED');
    expect($('#modelResult').hidden).toBe(false);
    expect($('#downloadModel').href).toBe(API + '/api/jobs/job-1/model');
    expect(text('#modelStats')).toMatch(/^12 VERTICES\s+\/\s+34 TRIANGLES\s+\/\s+56 POINTS$/);
    expect(calls.model.map(call => call.url)).toEqual([API + '/api/jobs/job-1/model']);
    expect(calls.job).toHaveLength(2);
  });

  test('draws the model in the middle of the view', async () => {
    await startJob({ job: reply(completedJob()) });

    const [renderer] = viewer.renderers;
    expect($('#modelViewer').contains(renderer.domElement)).toBe(true);

    const [scene, camera] = renderer.render.mock.lastCall;
    const model = scene.children.find(child => child.isGroup);
    // The sample model is 10 units off centre.
    expect(model.position.x).toBe(-10);
    expect(camera.position.length()).toBeGreaterThan(6);
  });

  test('shows dashes when there are no model stats', async () => {
    await startJob({ job: reply(completedJob({ artifacts: undefined })) });

    expect(text('#modelStats')).toMatch(/^— VERTICES\s+\/\s+— TRIANGLES\s+\/\s+— POINTS$/);
  });

  test('resizes the viewer with the window', async () => {
    await startJob({ job: reply(completedJob()) });
    Object.defineProperty($('#modelViewer'), 'clientWidth', { value: 500 });
    window.dispatchEvent(new Event('resize'));

    expect(viewer.renderers[0].setSize).toHaveBeenLastCalledWith(500, 420);
  });
});

describe('a model that cannot be shown', () => {
  const fallback = 'The 3D preview could not be loaded. You can download the GLB model to inspect it.';

  test.each([
    ['is missing', { model: reply({}, 404) }, {}, 'The 3D model is not available. Try running the reconstruction again.'],
    ['cannot be downloaded', { model: reply({}, 500) }, {}, 'VISOR could not retrieve the 3D model. Check your connection or try again later.'],
    ['is damaged', {}, { modelError: new Error('Invalid GLB') }, fallback],
    ['needs WebGL', {}, { webglError: new Error('Error creating WebGL context.') }, '3D preview is unavailable in this browser or device. You can download the GLB instead.']
  ])('explains a model that %s and keeps the download link', async (_, handlers, problem, message) => {
    Object.assign(viewer, problem);
    await startJob({ job: reply(completedJob()), ...handlers });

    expect(text('#modelViewer')).toBe(message);
    expect($('#modelViewer canvas')).toBeNull();
    expect($('#modelResult').hidden).toBe(false);
    expect($('#downloadModel').href).toBe(API + '/api/jobs/job-1/model');
  });

  test('gives up on the download after 30 seconds', async () => {
    await startJob({ job: reply(completedJob()), model: hang });
    await vi.advanceTimersByTimeAsync(30_000);

    expect(text('#modelViewer')).toBe('The model download timed out. Check your connection and try again.');
  });
});

describe('starting another reconstruction', () => {
  test('clears the finished job and shuts the viewer down', async () => {
    await startJob({ job: reply(completedJob({ frames: ['a.jpg'] })) });
    const [renderer] = viewer.renderers;
    $('#newJobButton').click();

    expect($('#jobPanel').hidden).toBe(true);
    expect($('#modelResult').hidden).toBe(true);
    expect($('#frameResults').children).toHaveLength(0);
    expect(renderer.dispose).toHaveBeenCalledOnce();
    expect(viewer.controls[0].dispose).toHaveBeenCalledOnce();
    expect($('#modelViewer canvas')).toBeNull();

    const drawn = renderer.render.mock.calls.length;
    await vi.advanceTimersByTimeAsync(1000);
    expect(renderer.render).toHaveBeenCalledTimes(drawn);
  });

  test('stops checking a job that is still running', async () => {
    const calls = await startJob();
    $('#newJobButton').click();
    await nextPoll();
    await nextPoll();

    expect(calls.job).toHaveLength(1);
  });

  test('a new upload replaces the last result', async () => {
    await startJob({
      upload: [reply({ job_id: 'job-1' }), reply({ job_id: 'job-2' })],
      job: [reply(completedJob({ frames: ['a.jpg'] })), reply(jobStatus({ job_id: 'job-2', frames: ['b.jpg'] }))]
    });
    await chooseFile(videoFile('second.mp4'));
    await settle();

    expect(viewer.renderers[0].dispose).toHaveBeenCalledOnce();
    expect($('#modelResult').hidden).toBe(true);
    expect([...document.querySelectorAll('#frameResults img')].map(image => image.src)).toEqual([
      API + '/api/jobs/job-2/frames/b.jpg'
    ]);
  });
});
