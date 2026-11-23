import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Live report 2026-11-20: after the voice socket dropped and the client reconnected, the call went deaf. The
// reconnect starts a new generation, but the microphone capture stays attached, and its frame callback had
// captured the generation it was first attached under, so currentGuard() failed for every frame and nothing was
// sent to the new connection. The capture must read the live binding, and a reconnect must rebind it.

const source = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');

function functionBody(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `${name} not found in app.js`);
  const open = source.indexOf('{', start);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === '{') depth += 1;
    if (source[i] === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(open, i + 1);
    }
  }
  throw new Error(`${name} body not closed`);
}

test('an already attached capture is rebound to the reconnected generation instead of being skipped', () => {
  const body = functionBody('attachAudioProcessor');
  const rebind = body.indexOf('captureBinding = { generation: capturedGeneration, sessionId: capturedSessionId }');
  const earlyReturn = body.indexOf('if (captureHandle)');
  assert.notEqual(rebind, -1, 'attachAudioProcessor must record the current generation');
  assert.notEqual(earlyReturn, -1);
  assert.ok(rebind < earlyReturn, 'the binding must be updated before the already-attached early return');
  assert.doesNotMatch(body, /if \(!mediaStream \|\| !audioContext \|\| captureHandle\) return;/);
});

test('the capture frame callback reads the live binding, not the generation it was attached under', () => {
  const body = functionBody('attachAudioProcessor');
  assert.match(body, /onCaptureFrames\(frames, captureBinding\.generation, captureBinding\.sessionId\)/);
  assert.doesNotMatch(body, /onCaptureFrames\(frames, capturedGeneration, capturedSessionId\)/);
});

test('stopping the microphone clears the capture binding', () => {
  assert.match(functionBody('stopMicrophoneInternal'), /captureBinding = null;/);
});
