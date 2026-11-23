// Reads a typed turn's reply aloud: the server streams the reply the assistant gave on that turn as 16 kHz mono
// PCM16 (POST /api/sessions/{id}/turns/{turn_id}/speech); each chunk is scheduled right after the previous one
// with Web Audio, so playback starts with the first sentence while later ones are still being synthesized.

export const SPEECH_SAMPLE_RATE = 16_000;

/**
 * Turns network chunks into whole little-endian PCM16 samples (as Float32 in [-1, 1)). A chunk may end in the
 * middle of a sample; the odd byte is carried into the next chunk. Pure, unit-tested in node.
 */
export function createPcmAligner() {
  let carry = null;
  return {
    push(bytes) {
      let data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
      if (carry) {
        const merged = new Uint8Array(carry.length + data.length);
        merged.set(carry, 0);
        merged.set(data, carry.length);
        data = merged;
        carry = null;
      }
      const whole = data.length - (data.length % 2);
      if (whole < data.length) carry = data.slice(whole);
      const view = new DataView(data.buffer, data.byteOffset, whole);
      const samples = new Float32Array(whole / 2);
      for (let i = 0; i < samples.length; i += 1) samples[i] = view.getInt16(i * 2, true) / 32768;
      return samples;
    },
  };
}

/** Where the next chunk starts: right after the previous one, never in the past. Pure. */
export function nextStartTime(scheduledEnd, currentTime, leadSeconds = 0.05) {
  return Math.max(scheduledEnd, currentTime + leadSeconds);
}

/**
 * One reply at a time: speak() stops whatever is playing; stop() also cancels the download.
 * `onState` receives 'loading' | 'speaking' | 'idle'. Errors other than a cancel are thrown to the caller.
 */
export function createReplySpeaker({ getAudioContext, fetchImpl = (...args) => fetch(...args), onState = () => {} }) {
  let generation = 0;
  let controller = null;
  const sources = new Set();

  function stop() {
    generation += 1;
    controller?.abort();
    controller = null;
    for (const source of sources) {
      try { source.stop(); } catch { /* already ended */ }
    }
    sources.clear();
    onState('idle');
  }

  async function speak(url, headers = {}) {
    stop();
    const mine = generation;
    controller = new AbortController();
    const context = getAudioContext();
    if (context.state === 'suspended') await context.resume().catch(() => {});
    onState('loading');
    let response;
    try {
      response = await fetchImpl(url, { method: 'POST', headers, signal: controller.signal });
    } catch (error) {
      if (error?.name === 'AbortError' || mine !== generation) return;
      throw error;
    }
    if (mine !== generation) return;
    if (!response.ok) {
      let detail = '';
      try { detail = (await response.json())?.detail || ''; } catch { /* not JSON */ }
      onState('idle');
      throw new Error(detail || `HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const aligner = createPcmAligner();
    let scheduledEnd = 0;
    let finished = false;
    const settle = () => {
      if (finished && !sources.size && mine === generation) onState('idle');
    };
    onState('speaking');
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (mine !== generation) return;
        if (done) break;
        const samples = aligner.push(value);
        if (!samples.length) continue;
        const buffer = context.createBuffer(1, samples.length, SPEECH_SAMPLE_RATE);
        buffer.copyToChannel(samples, 0);
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        const at = nextStartTime(scheduledEnd, context.currentTime);
        source.start(at);
        scheduledEnd = at + buffer.duration;
        sources.add(source);
        source.onended = () => {
          sources.delete(source);
          settle();
        };
      }
    } catch (error) {
      if (error?.name === 'AbortError' || mine !== generation) return;
      throw error;
    }
    finished = true;
    settle();
  }

  return { speak, stop, get playing() { return sources.size > 0; } };
}
