"""Offline Vietnamese TTS: VieNeu-TTS v3 Nano run directly from its ONNX graphs.

The synthesis loop is adapted from the VieNeu-TTS SDK (``vieneu/v3nano.py`` and
``vieneu_utils/core_utils.py``, https://github.com/pnnbao97/VieNeu-TTS, Apache License 2.0):
the same four graphs, flow-matching sampler with classifier-free guidance, and edge
trim/fade, without the SDK's download, voice-cloning and watermark code. Text is
normalized and phonemized with sea-g2p (Apache-2.0). The model folder holds the files
from https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Nano plus the SDK's preset voice
table ``voices_v3_nano.json``.

The voice speaks Vietnamese only; output is PCM16 mono 16 kHz like the other adapters.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import math
import os
import re
import threading
import unicodedata
import zlib
from collections.abc import AsyncIterator, Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from ..config import ConfigError, load_provider_settings
from ..locales import VI
from ..privacy import mask_pii
from .base import ProviderUnavailable
from .tts import MAX_TTS_CHARS, pcm_chunks, split_sentences

logger = logging.getLogger("voxcare.providers")

MODEL_SAMPLE_RATE = 24_000
GRAPH_FILES = ("text_encoder.onnx", "duration_predictor.onnx", "vector_estimator.onnx", "codec_decoder.onnx")
MODEL_FILES = (*GRAPH_FILES, "config.json", "constants.npz", "voices_v3_nano.json")
SENTENCE_CHARS = 140  # the model was trained on clips of at most 15 s: keep chunks short
MAX_CHUNK_SECONDS = 15.0
CFG_SCALE = 3.0
# Pause added between chunks; trim_and_fade already keeps 0.04 s of quiet on each edge.
SENTENCE_PAUSE_S = 0.42
MINOR_PAUSE_S = 0.22
EDGE_THRESH_DB = -45.0
EDGE_KEEP_S = 0.04
EDGE_FADE_S = 0.015


def fold_name(name: str) -> str:
    """Case- and diacritic-insensitive key, so ``Truc Ly`` selects the preset ``Trúc Ly``."""
    text = unicodedata.normalize("NFD", name.replace("đ", "d").replace("Đ", "D"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.lower().split())


@lru_cache(maxsize=2)
def load_voices(voices_path: str) -> dict[str, tuple[str, np.ndarray, np.ndarray]]:
    """Folded name -> (display name, speaker embedding [1,192], style tokens [1,50,256])."""
    data = json.loads(Path(voices_path).read_text(encoding="utf-8"))
    voices: dict[str, tuple[str, np.ndarray, np.ndarray]] = {}
    for name, preset in (data.get("presets") or {}).items():
        spk = np.asarray(preset["speaker_emb"], dtype=np.float32).reshape(1, -1)
        style = np.asarray(preset["style"], dtype=np.float32)
        voices[fold_name(name)] = (name, spk, style.reshape(1, *style.shape[-2:]))
    default = data.get("default_voice")
    if isinstance(default, str) and fold_name(default) in voices:
        voices[""] = voices[fold_name(default)]
    return voices


def trim_and_fade(wav: np.ndarray, sr: int = MODEL_SAMPLE_RATE) -> np.ndarray:
    """Cut the model's own edge silence (keeping a little) and fade both edges so joins never click."""
    if wav.size == 0:
        return wav
    win = max(1, int(0.01 * sr))
    n_win = wav.size // win
    if n_win == 0:
        return wav.astype(np.float32)
    env = np.abs(wav[: n_win * win]).reshape(n_win, win).mean(1)
    above = np.flatnonzero(env > 10 ** (EDGE_THRESH_DB / 20))
    if not above.size:
        return np.zeros(0, dtype=np.float32)
    keep = int(EDGE_KEEP_S * sr)
    start = max(0, int(above[0]) * win - keep)
    end = min(wav.size, (int(above[-1]) + 1) * win + keep)
    out = np.array(wav[start:end], dtype=np.float32, copy=True)
    n = min(int(EDGE_FADE_S * sr), out.size // 2)
    if n > 0:
        ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))).astype(np.float32)
        out[:n] *= ramp
        out[-n:] *= ramp[::-1]
    return out


@lru_cache(maxsize=1)
def _resample_filter() -> np.ndarray:
    # Lowpass at the 48 kHz intermediate rate, cut just below the 8 kHz Nyquist of the output.
    taps = 121
    n = np.arange(taps) - (taps - 1) / 2
    cutoff = 7_600 / 48_000
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.kaiser(taps, 8.0)
    return (2 * h / h.sum()).astype(np.float32)  # gain 2 restores the level lost to zero-stuffing


def resample_24k_to_16k(wav: np.ndarray) -> np.ndarray:
    """Anti-aliased 24 kHz -> 16 kHz (up 2, lowpass, down 3), so the voice's top end does not fold into hiss."""
    if wav.size == 0:
        return wav.astype(np.float32)
    h = _resample_filter()
    up = np.zeros(wav.size * 2, dtype=np.float32)
    up[::2] = wav
    filtered = np.convolve(up, h)[(h.size - 1) // 2 :][: up.size]
    return filtered[::3].astype(np.float32)


def to_pcm16(wav: np.ndarray) -> bytes:
    return (np.clip(wav, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class NanoEngine:
    """The four ONNX graphs and the sampling loop; one inference at a time."""

    def __init__(self, model_dir: str, threads: int) -> None:
        import onnxruntime as ort

        root = Path(model_dir)
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        constants = np.load(root / "constants.npz")
        self.null_spk = constants["null_spk"].astype(np.float32)[None]
        self.null_style = constants["null_style"].astype(np.float32)[None]
        self.vocab: dict[str, int] = config["vocab"]
        self.bos, self.eos, self.pad = int(config["bos_id"]), int(config["eos_id"]), int(config["pad_id"])
        self.fps = float(config.get("flow_fps", 24_000 / 256 / 6))
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = threads
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.log_severity_level = 3
        sessions = [
            ort.InferenceSession(str(root / name), options, providers=["CPUExecutionProvider"]) for name in GRAPH_FILES
        ]
        self.s_text, self.s_dur, self.s_ve, self.s_dec = sessions
        null_ids = np.array([[self.bos, self.eos]], dtype=np.int64)
        self.null_ctx = self.s_text.run(None, {"ids": null_ids, "style": self.null_style})[0]
        self.null_mask = null_ids != self.pad
        self._lock = threading.Lock()

    def synthesize(
        self, phones: str, spk: np.ndarray, style: np.ndarray, *, steps: int, speed: float, seed: int
    ) -> np.ndarray:
        """Phoneme string -> float32 waveform at 24 kHz (edges trimmed)."""
        ids = np.array([[self.bos, *(self.vocab[ch] for ch in phones if ch in self.vocab), self.eos]], dtype=np.int64)
        mask = ids != self.pad
        with self._lock:
            ctx = self.s_text.run(None, {"ids": ids, "style": style})[0]
            log_s = float(self.s_dur.run(None, {"ctx": ctx, "ctx_mask": mask, "spk": spk})[0][0])
            frames = max(2, round(min(math.exp(log_s) / max(speed, 1e-3), MAX_CHUNK_SECONDS) * self.fps))
            x = np.random.default_rng(seed).standard_normal((1, 144, frames)).astype(np.float32)
            grid = np.linspace(0.0, 1.0, steps + 1)
            for i in range(steps):
                t = np.array([grid[i]], dtype=np.float32)
                v = self.s_ve.run(None, {"x": x, "t": t, "ctx": ctx, "ctx_mask": mask, "spk": spk, "style": style})[0]
                vu = self.s_ve.run(
                    None,
                    {
                        "x": x,
                        "t": t,
                        "ctx": self.null_ctx,
                        "ctx_mask": self.null_mask,
                        "spk": self.null_spk,
                        "style": self.null_style,
                    },
                )[0]
                x = x + np.float32(grid[i + 1] - grid[i]) * (vu + CFG_SCALE * (v - vu))
            wav = self.s_dec.run(None, {"x": x})[0][0, 0]
        return trim_and_fade(np.clip(wav, -1.0, 1.0).astype(np.float32))


def _threads() -> int:
    return max(1, min(4, os.cpu_count() or 1))


@lru_cache(maxsize=2)
def load_engine(model_dir: str) -> NanoEngine:
    return NanoEngine(model_dir, _threads())


@lru_cache(maxsize=1)
def _g2p() -> Any:
    from sea_g2p import SEAPipeline  # optional demo dependency

    return SEAPipeline(lang="vi")


@lru_cache(maxsize=512)
def phonemize(sentence: str) -> str:
    """Vietnamese text normalization (numbers, units, punctuation) and grapheme-to-phoneme."""
    return str(_g2p().run(sentence, punc_norm=True))


@lru_cache(maxsize=2)
def _warm_once(model_dir: str, voices_path: str) -> None:
    _name, spk, style = next(iter(load_voices(voices_path).values()))
    load_engine(model_dir).synthesize(phonemize("Xin chào."), spk, style, steps=2, speed=1.0, seed=0)


class VieNeuTTS:
    """Offline Vietnamese TTS (VieNeu-TTS v3 Nano preset voice), streamed sentence by sentence."""

    def __init__(
        self,
        *,
        model_dir: str,
        voice: str | None = None,
        steps: int = 16,
        speed: float | None = None,
        runner: Callable[[str], Any] | None = None,
    ) -> None:
        self.model_dir = model_dir
        self.voice = voice
        self.steps = steps
        self.speed = speed or 1.0
        self._runner = runner

    @property
    def voices_path(self) -> str:
        return str(Path(self.model_dir) / "voices_v3_nano.json")

    @classmethod
    def from_env(cls, locale: str = VI) -> VieNeuTTS:
        if locale != VI:
            raise ProviderUnavailable("VieNeu-TTS speaks Vietnamese only", code="VIENEU_LOCALE_UNSUPPORTED")
        try:
            settings = load_provider_settings()
        except ConfigError as exc:
            raise ProviderUnavailable(str(exc), code="TTS_PROVIDER_UNSUPPORTED") from None
        model_dir = settings.vieneu_model_dir
        if not model_dir:
            raise ProviderUnavailable("VieNeu model folder is not configured", code="VIENEU_MODEL_NOT_CONFIGURED")
        if not all((Path(model_dir) / name).is_file() for name in MODEL_FILES):
            raise ProviderUnavailable("VieNeu model files are missing", code="VIENEU_MODEL_MISSING")
        if any(importlib.util.find_spec(name) is None for name in ("onnxruntime", "sea_g2p")):
            raise ProviderUnavailable(
                "onnxruntime or sea-g2p is not installed (uv sync --group demo)", code="VIENEU_NOT_INSTALLED"
            )
        tts = cls(
            model_dir=model_dir, voice=settings.vieneu_voice, steps=settings.vieneu_steps, speed=settings.vieneu_speed
        )
        try:
            tts.voice_preset()
        except (OSError, ValueError, KeyError) as exc:
            raise ProviderUnavailable(f"VieNeu voice is not available: {exc}", code="VIENEU_VOICE_INVALID") from None
        return tts

    def voice_preset(self) -> tuple[str, np.ndarray, np.ndarray]:
        voices = load_voices(self.voices_path)
        key = fold_name(self.voice or "")
        if key not in voices:
            names = sorted({name for name, _spk, _style in voices.values()})
            raise ValueError(f"no preset named {self.voice!r}; choose one of {', '.join(names)}")
        return voices[key]

    async def warm(self) -> None:
        """Load the graphs and run one tiny synthesis ahead of the first answer (a few seconds, once per process)."""
        if self._runner is None:
            await asyncio.to_thread(_warm_once, self.model_dir, self.voices_path)

    async def _synthesize(self, sentence: str) -> np.ndarray:
        if self._runner is not None:
            result = self._runner(sentence)
            result = await result if asyncio.iscoroutine(result) else result
            return trim_and_fade(np.asarray(result, dtype=np.float32))

        def run() -> np.ndarray:
            _name, spk, style = self.voice_preset()
            phones = phonemize(sentence)
            seed = zlib.crc32(phones.encode("utf-8"))  # the same sentence always sounds the same
            return load_engine(self.model_dir).synthesize(
                phones, spk, style, steps=self.steps, speed=self.speed, seed=seed
            )

        return await asyncio.to_thread(run)

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        text = mask_pii(text).strip()
        if not text or len(text) > MAX_TTS_CHARS:
            raise ValueError("TTS text length is invalid")
        pause = 0.0
        for sentence in split_sentences(text, limit=SENTENCE_CHARS):
            wav = await self._synthesize(sentence)
            if not wav.size:
                continue
            gap = np.zeros(int(pause * MODEL_SAMPLE_RATE), dtype=np.float32)
            for chunk in pcm_chunks(to_pcm16(resample_24k_to_16k(np.concatenate([gap, wav])))):
                yield chunk
            pause = SENTENCE_PAUSE_S if re.search(r"[.!?…][\"')\]]*$", sentence) else MINOR_PAUSE_S


__all__ = ["VieNeuTTS", "fold_name", "load_voices", "phonemize", "resample_24k_to_16k", "trim_and_fade"]
