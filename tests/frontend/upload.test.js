import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import {
  $, API, brokenReply, chooseFile, dragEvent, hang, loadApp, mockApi, nextPoll, reply, settle, text, videoFile
} from './helpers.js';

const MB = 1024 * 1024;

function expectUploadError(message) {
  expect($('#jobPanel').hidden).toBe(false);
  expect(text('#jobTitle')).toBe('Check your video');
  expect(text('#jobState')).toBe('NEEDS ATTENTION');
  expect(text('#jobMessage')).toBe(message);
  expect(text('#jobPercent')).toBe('0%');
}

beforeEach(async () => {
  vi.useFakeTimers();
  await loadApp();
});

afterEach(() => vi.useRealTimers());

describe('checks before uploading', () => {
  test.each([
    ['an unsupported format', videoFile('room.avi'), 'Only MP4 and MOV videos are supported.'],
    ['a file without an extension', videoFile('room'), 'Only MP4 and MOV videos are supported.'],
    ['a file over 250 MB', videoFile('room.mp4', 250 * MB + 1), 'The maximum file size is 250 MB.'],
    ['an empty file', videoFile('room.mp4', 0), 'The selected file is empty.']
  ])('refuses %s without calling the API', async (_, file, message) => {
    mockApi();
    await chooseFile(file);

    expectUploadError(message);
    expect(fetch).not.toHaveBeenCalled();
  });

  test.each([
    ['an MP4', videoFile('room.mp4')],
    ['a MOV', videoFile('room.mov')],
    ['an upper case extension', videoFile('ROOM.MP4')],
    ['exactly 250 MB', videoFile('room.mp4', 250 * MB)]
  ])('accepts %s', async (_, file) => {
    const calls = mockApi();
    await chooseFile(file);

    expect(calls.upload).toHaveLength(1);
  });

  test('does nothing when the file picker is cancelled', async () => {
    mockApi();
    await chooseFile(null);

    expect($('#jobPanel').hidden).toBe(true);
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe('uploading', () => {
  test('shows the upload while it is being sent', async () => {
    const calls = mockApi({ upload: hang });
    const file = videoFile('living-room.mp4');
    await chooseFile(file);

    expect($('#jobPanel').hidden).toBe(false);
    expect(text('#jobTitle')).toBe('living-room.mp4');
    expect(text('#jobState')).toBe('UPLOADING');
    expect($('#jobError').hidden).toBe(true);
    expect($('#modelResult').hidden).toBe(true);

    expect(calls.upload[0].url).toBe(API + '/api/jobs');
    expect(calls.upload[0].options.body.get('video').name).toBe('living-room.mp4');
    expect(calls.job).toHaveLength(0);
  });

  test('starts checking the job once the upload is accepted', async () => {
    const calls = mockApi({ upload: reply({ job_id: 'job/1' }) });
    await chooseFile(videoFile());

    expect(calls.job).toHaveLength(1);
    expect(calls.job[0].url).toBe(API + '/api/jobs/job%2F1');
  });

  test('uploads a dropped file and clears the highlight', async () => {
    const calls = mockApi();
    const zone = $('#dropZone');

    const over = dragEvent('dragover');
    zone.dispatchEvent(over);
    // Without this the browser would open the file instead.
    expect(over.defaultPrevented).toBe(true);
    expect(zone.classList.contains('dragging')).toBe(true);

    const drop = dragEvent('drop', videoFile('dropped.mov'));
    zone.dispatchEvent(drop);
    await settle();

    expect(drop.defaultPrevented).toBe(true);
    expect(zone.classList.contains('dragging')).toBe(false);
    expect(calls.upload[0].options.body.get('video').name).toBe('dropped.mov');
  });

  test('clears the highlight when the file is dragged away', () => {
    $('#dropZone').dispatchEvent(dragEvent('dragover'));
    $('#dropZone').dispatchEvent(dragEvent('dragleave'));

    expect($('#dropZone').classList.contains('dragging')).toBe(false);
  });
});

describe('upload errors', () => {
  test.each([
    [400, '', 'The selected video is empty. Please choose another video.'],
    [413, '', 'Your video exceeds the 250 MB limit. Choose a smaller video.'],
    [415, '', 'Unsupported file format. Please upload an MP4 or MOV video.'],
    [422, 'Duration must be 30-120 seconds', 'Video duration must be between 30 and 120 seconds.'],
    [422, 'Resolution is too low', 'Video resolution must be at least 720p.'],
    [422, 'FPS is out of range', 'Video frame rate must be between 15 and 60 FPS.'],
    [422, 'Frame rate is out of range', 'Video frame rate must be between 15 and 60 FPS.'],
    [422, [{ msg: 'field required' }], 'The video could not be validated. Use MP4 or MOV, 30–120 seconds, at least 720p, and 15–60 FPS.'],
    [500, '', 'The VISOR server encountered a problem. Please try again later.'],
    [503, '', 'Video validation is temporarily unavailable. Please try again later.'],
    [429, '', 'VISOR could not complete the request. Please check your video and try again.']
  ])('explains a %i reply (%j)', async (status, detail, message) => {
    const calls = mockApi({ upload: reply({ detail }, status) });
    await chooseFile(videoFile());
    await nextPoll();

    expectUploadError(message);
    expect(calls.job).toHaveLength(0);
  });

  test('explains an error reply that is not JSON', async () => {
    mockApi({ upload: brokenReply(502) });
    await chooseFile(videoFile());

    expectUploadError('The VISOR server encountered a problem. Please try again later.');
  });

  test('explains a reply without a job ID', async () => {
    const calls = mockApi({ upload: reply({}) });
    await chooseFile(videoFile());
    await nextPoll();

    expectUploadError('The VISOR API returned an invalid response. Please try again.');
    expect(calls.job).toHaveLength(0);
  });

  test('explains that the API cannot be reached', async () => {
    mockApi({ upload: () => { throw new TypeError('Failed to fetch'); } });
    await chooseFile(videoFile());

    expectUploadError(
      'Cannot reach the VISOR API. Check that the API is running and VITE_API_BASE_URL points to the correct address.'
    );
  });

  test('gives up on an upload after two minutes', async () => {
    mockApi({ upload: hang });
    await chooseFile(videoFile());

    await vi.advanceTimersByTimeAsync(119_999);
    expect(text('#jobState')).toBe('UPLOADING');

    await vi.advanceTimersByTimeAsync(1);
    expectUploadError('The upload took too long. Check your connection and try again.');
  });

  test('a working upload can follow a failed one', async () => {
    mockApi({ upload: [reply({}, 503), reply({ job_id: 'job-1' })] });
    await chooseFile(videoFile());
    await chooseFile(videoFile());

    expect(text('#jobState')).toBe('PROCESSING');
    expect(text('#jobMessage')).toBe('Working on it.');
  });
});
