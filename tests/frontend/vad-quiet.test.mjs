import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { LocalVad, routeVadEvent } from '../../static/vad.js';

// Live report 2026-11-18: a spoken English question showed its transcript but
// was never answered. The server commits a spoken turn only on a recognizer
// final AND the caller's local quiet; the capture loop routed every VAD event
// through the onset router, which drops anything that is not an onset, so
// `vad_quiet` never left the browser and each turn waited for the hold
// deadline. This drives the app.js capture loop decision for a whole utterance.

const FRAME = 128;
const STEP_MS = 10;

function speakAndStop(route) {
  const vad = new LocalVad();
  const sent = [];
  for (let t = 0; t < 3000; t += STEP_MS) {
    const amp = t >= 800 && t < 1600 ? 0.12 : 0.001;
    for (const event of vad.process(new Float32Array(FRAME).fill(amp), t)) {
      const routed = route(event, { activeAudio: null, nowMs: t, echoUntilMs: 0, bargeInMode: 'off' });
      if (routed.action === 'send') sent.push(routed.event.type);
    }
  }
  return sent;
}

test('a whole utterance sends its onset and then its quiet to the server', () => {
  assert.deepEqual(speakAndStop(routeVadEvent), ['vad_speech_start', 'vad_quiet']);
});

test('an echo onset is still dropped while the assistant is heard', () => {
  const onset = { type: 'vad_speech_start', segment_id: 'seg-1', client_monotonic_ms: 1000 };
  const routed = routeVadEvent(onset, { activeAudio: { turnId: 'T1' }, nowMs: 1000, echoUntilMs: 0, bargeInMode: 'off' });
  assert.equal(routed.action, 'drop-echo');
});

test('a quiet is sent unchanged', () => {
  const quiet = { type: 'vad_quiet', segment_id: 'seg-1', client_monotonic_ms: 2000, silence_ms: 700 };
  assert.deepEqual(routeVadEvent(quiet, { activeAudio: null, nowMs: 2000 }), { action: 'send', event: quiet });
});

test('the capture loop uses the router that lets quiet through', () => {
  const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
  assert.match(app, /routeVadEvent\(vadEvent,/);
  assert.doesNotMatch(app, /routeVadOnset\(vadEvent,/);
});
