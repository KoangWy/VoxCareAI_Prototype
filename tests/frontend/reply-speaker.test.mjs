import test from 'node:test';
import assert from 'node:assert/strict';
import { createPcmAligner, createReplySpeaker, nextStartTime } from '../../static/reply-speaker.js';

function pcmBytes(values) {
  const view = new DataView(new ArrayBuffer(values.length * 2));
  values.forEach((v, i) => view.setInt16(i * 2, v, true));
  return new Uint8Array(view.buffer);
}

test('aligner carries an odd byte into the next chunk', () => {
  const aligner = createPcmAligner();
  const bytes = pcmBytes([16384, -16384, 32767]);
  const first = aligner.push(bytes.slice(0, 3)); // one whole sample + half of the next
  assert.deepEqual(Array.from(first), [0.5]);
  const second = aligner.push(bytes.slice(3));
  assert.deepEqual(Array.from(second), [-0.5, 32767 / 32768]);
});

test('chunks are scheduled back to back and never in the past', () => {
  assert.equal(nextStartTime(0, 10), 10.05);
  assert.equal(nextStartTime(12, 10), 12);
});

function fakeContext() {
  const started = [];
  return {
    started,
    state: 'running',
    currentTime: 1,
    destination: {},
    resume: async () => {},
    createBuffer: (channels, length, rate) => ({ duration: length / rate, copyToChannel() {} }),
    createBufferSource() {
      const source = { connect() {}, start(at) { started.push(at); }, stop() { this.stopped = true; }, onended: null };
      return source;
    },
  };
}

function streamResponse(chunks) {
  let i = 0;
  return {
    ok: true,
    body: { getReader: () => ({ read: async () => (i < chunks.length ? { value: chunks[i++], done: false } : { done: true }) }) },
  };
}

test('speaks every chunk in order and posts with the session headers', async () => {
  const context = fakeContext();
  const calls = [];
  const speaker = createReplySpeaker({
    getAudioContext: () => context,
    fetchImpl: async (url, init) => { calls.push({ url, init }); return streamResponse([pcmBytes(new Array(1600).fill(0)), pcmBytes(new Array(1600).fill(0))]); },
  });
  await speaker.speak('/api/sessions/S/turns/T/speech', { 'VoxCare-Session-Token': 'tok' });
  assert.equal(calls[0].init.method, 'POST');
  assert.equal(calls[0].init.headers['VoxCare-Session-Token'], 'tok');
  assert.equal(context.started.length, 2);
  assert.ok(Math.abs(context.started[1] - (context.started[0] + 0.1)) < 1e-9); // 1600 samples = 0.1 s
});

test('a server error is reported with its code', async () => {
  const speaker = createReplySpeaker({
    getAudioContext: () => fakeContext(),
    fetchImpl: async () => ({ ok: false, status: 503, json: async () => ({ detail: 'PIPER_MODEL_MISSING' }) }),
  });
  await assert.rejects(speaker.speak('/x'), /PIPER_MODEL_MISSING/);
});

test('stop cancels the download', async () => {
  let aborted = false;
  const speaker = createReplySpeaker({
    getAudioContext: () => fakeContext(),
    fetchImpl: (url, init) => new Promise((resolve, reject) => {
      init.signal.addEventListener('abort', () => { aborted = true; reject(Object.assign(new Error('aborted'), { name: 'AbortError' })); });
    }),
  });
  const pending = speaker.speak('/x');
  await new Promise((r) => setTimeout(r, 0));
  speaker.stop();
  await pending; // resolves quietly
  assert.equal(aborted, true);
});
