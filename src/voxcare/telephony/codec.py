"""Telephone audio: G.711 μ-law at 8 kHz <-> PCM16 at 16 kHz, pure Python.

Carriers (Twilio Media Streams, most SIP trunks) carry narrowband G.711 μ-law;
the voice session speaks 16 kHz little-endian PCM16 (``docs/VOICE_PROTOCOL.md``).
``audioop`` is gone from Python 3.13, so the codec is table-driven here.

Resampling is a factor of two either way, through the same short half-band
kernel ``[-1, 0, 9, 16, 9, 0, -1] / 16`` (odd taps zero): interpolation keeps
the 8 kHz samples and fills each midpoint from four neighbours; decimation
low-passes before dropping every other sample, so TTS energy above 4 kHz does
not fold back into the phone band. Both converters are stateful: chunks of any
size, including odd byte counts, give the same output as one long buffer
(apart from a fixed group delay of two 8 kHz samples on the way in and three
16 kHz samples on the way out, both under 0.3 ms).
"""

from __future__ import annotations

import sys
from array import array

_BIAS = 0x84
_CLIP = 32_635


def _decode_byte(byte: int) -> int:
    byte = ~byte & 0xFF
    sign = byte & 0x80
    exponent = (byte >> 4) & 0x07
    mantissa = byte & 0x0F
    magnitude = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -magnitude if sign else magnitude


def _encode_sample(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    magnitude = min(-sample if sample < 0 else sample, _CLIP) + _BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not magnitude & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


ULAW_DECODE: tuple[int, ...] = tuple(_decode_byte(b) for b in range(256))
# Indexed by the sample's 16-bit two's-complement pattern (sample & 0xFFFF).
ULAW_ENCODE: bytes = bytes(_encode_sample(i - 65_536 if i >= 32_768 else i) for i in range(65_536))


def _pcm16(samples: array) -> bytes:  # type: ignore[type-arg]
    if sys.byteorder != "little":
        samples = array("h", samples)
        samples.byteswap()
    return samples.tobytes()


def _samples(pcm16: bytes) -> array:  # type: ignore[type-arg]
    samples = array("h")
    samples.frombytes(pcm16)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def ulaw_to_pcm16(payload: bytes) -> bytes:
    """μ-law bytes -> PCM16 little-endian at the same rate."""
    return _pcm16(array("h", [ULAW_DECODE[b] for b in payload]))


def pcm16_to_ulaw(pcm16: bytes) -> bytes:
    """PCM16 little-endian (even length) -> μ-law bytes at the same rate."""
    table = ULAW_ENCODE
    return bytes(table[s & 0xFFFF] for s in _samples(pcm16))


def _clamp(value: int) -> int:
    return -32_768 if value < -32_768 else 32_767 if value > 32_767 else value


class Upsampler8to16:
    """8 kHz PCM16 -> 16 kHz PCM16, streaming (two 8 kHz samples of delay)."""

    def __init__(self) -> None:
        # The last three input samples seen: x[n-3], x[n-2], x[n-1].
        self._history = [0, 0, 0]

    def process(self, pcm16_8k: bytes) -> bytes:
        a, b, c = self._history
        out = array("h")
        append = out.append
        for d in _samples(pcm16_8k):
            # On x[n]: emit x[n-2] and the midpoint between x[n-2] and x[n-1] (from x[n-3..n]).
            append(b)
            append(_clamp((9 * (b + c) - (a + d)) >> 4))
            a, b, c = b, c, d
        self._history = [a, b, c]
        return _pcm16(out)


class Downsampler16to8:
    """16 kHz PCM16 -> 8 kHz PCM16, streaming, low-passed before decimation.

    Accepts chunks of any byte length: an odd trailing byte waits for the next chunk.
    """

    def __init__(self) -> None:
        self.reset()

    def process(self, pcm16_16k: bytes) -> bytes:
        data = self._carry + pcm16_16k
        cut = len(data) - (len(data) & 1)
        self._carry = data[cut:]
        w = self._window
        phase = self._phase
        out = array("h")
        append = out.append
        for x in _samples(data[:cut]):
            w.pop(0)
            w.append(x)
            phase ^= 1
            if phase:  # keep every other sample, centred on w[3]
                append(_clamp((16 * w[3] + 9 * (w[2] + w[4]) - (w[0] + w[6])) >> 5))
        self._phase = phase
        return _pcm16(out)

    def reset(self) -> None:
        """Forget the previous reply (a new utterance starts from silence)."""
        self._carry = b""
        self._window: list[int] = [0] * 7  # x[m-6] .. x[m]
        self._phase = 1  # first output on the second sample: a 16k stream built from 8k samples keeps them


class InboundAudio:
    """Carrier μ-law 8 kHz -> session PCM16 16 kHz."""

    def __init__(self) -> None:
        self._up = Upsampler8to16()

    def convert(self, ulaw: bytes) -> bytes:
        return self._up.process(ulaw_to_pcm16(ulaw))


class OutboundAudio:
    """Session PCM16 16 kHz -> carrier μ-law 8 kHz."""

    def __init__(self) -> None:
        self._down = Downsampler16to8()

    def convert(self, pcm16_16k: bytes) -> bytes:
        return pcm16_to_ulaw(self._down.process(pcm16_16k))

    def reset(self) -> None:
        self._down.reset()


__all__ = [
    "ULAW_DECODE",
    "ULAW_ENCODE",
    "Downsampler16to8",
    "InboundAudio",
    "OutboundAudio",
    "Upsampler8to16",
    "pcm16_to_ulaw",
    "ulaw_to_pcm16",
]
