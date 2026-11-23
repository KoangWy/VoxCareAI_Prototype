"""VieNeu-TTS v3 Nano: the offline Vietnamese reply voice."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from voxcare.config import ConfigError, load_provider_settings
from voxcare.providers import PiperTTS, ProviderUnavailable, VieNeuTTS, provider_status, tts_from_env
from voxcare.providers import vieneu as vieneu_module
from voxcare.providers.vieneu import MODEL_FILES, fold_name, resample_24k_to_16k, trim_and_fade

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "vieneu-v3-nano"


def _tone(freq: float, seconds: float, sr: int, amplitude: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _model_folder(folder: str) -> str:
    """A stand-in model folder: the right file names and a voice table with two presets."""
    root = Path(folder) / "vieneu"
    root.mkdir()
    for name in MODEL_FILES:
        (root / name).write_bytes(b"stub")
    preset = {"speaker_emb": [0.0] * 192, "style": [[0.0] * 4] * 3, "gender": "female"}
    table = {"default_voice": "Minh Quân", "presets": {"Trúc Ly": preset, "Minh Quân": preset}}
    (root / "voices_v3_nano.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    return str(root)


class VieNeuSettingsTests(unittest.TestCase):
    def test_vietnamese_provider_overrides_the_shared_one(self):
        settings = load_provider_settings(
            {
                "VOXCARE_TTS_PROVIDER": "piper",
                "VOXCARE_TTS_PROVIDER_VI": "vieneu",
                "VOXCARE_VIENEU_MODEL_DIR": "models/vieneu-v3-nano",
                "VOXCARE_VIENEU_VOICE": "Truc Ly",
                "VOXCARE_VIENEU_STEPS": "8",
                "VOXCARE_VIENEU_SPEED": "1.1",
            }
        )
        self.assertEqual((settings.tts_provider_for(True), settings.tts_provider_for(False)), ("vieneu", "piper"))
        self.assertEqual(
            (settings.vieneu_model_dir, settings.vieneu_voice, settings.vieneu_steps, settings.vieneu_speed),
            ("models/vieneu-v3-nano", "Truc Ly", 8, 1.1),
        )

    def test_blank_vietnamese_provider_keeps_the_shared_one(self):
        settings = load_provider_settings({"VOXCARE_TTS_PROVIDER": "piper"})
        self.assertIsNone(settings.tts_provider_vi)
        self.assertEqual(settings.tts_provider_for(True), "piper")
        self.assertEqual(settings.vieneu_steps, 16)

    def test_vieneu_is_not_an_english_provider_and_bad_values_fail(self):
        for env in (
            {"VOXCARE_TTS_PROVIDER": "vieneu"},
            {"VOXCARE_TTS_PROVIDER_VI": "espeak"},
            {"VOXCARE_VIENEU_STEPS": "0"},
            {"VOXCARE_VIENEU_SPEED": "-1"},
        ):
            with self.subTest(env=env), self.assertRaises(ConfigError):
                load_provider_settings(env)


class VieNeuAudioTests(unittest.IsolatedAsyncioTestCase):
    def test_voice_names_ignore_case_and_diacritics(self):
        self.assertEqual(fold_name("Trúc Ly"), fold_name("  truc   LY "))
        self.assertEqual(fold_name("Đức Anh"), "duc anh")

    def test_resampler_keeps_speech_band_and_removes_what_would_alias(self):
        speech = resample_24k_to_16k(_tone(1_000, 1.0, 24_000))
        self.assertEqual(speech.size, 16_000)
        self.assertAlmostEqual(float(np.abs(speech[1000:-1000]).max()), 0.5, delta=0.02)
        # 10 kHz cannot exist at 16 kHz; a plain linear resampler folds it to 6 kHz.
        folded = resample_24k_to_16k(_tone(10_000, 1.0, 24_000))
        self.assertLess(float(np.abs(folded[1000:-1000]).max()), 0.005)

    def test_trim_keeps_a_little_edge_silence_and_fades(self):
        sr = 24_000
        wav = np.concatenate([np.zeros(sr), _tone(440, 1.0, sr), np.zeros(sr)]).astype(np.float32)
        out = trim_and_fade(wav, sr)
        self.assertAlmostEqual(out.size / sr, 1.08, delta=0.02)
        self.assertEqual(float(out[0]), 0.0)
        self.assertEqual(float(out[-1]), 0.0)
        self.assertEqual(trim_and_fade(np.zeros(sr, dtype=np.float32), sr).size, 0)

    async def test_stream_is_16k_pcm_with_a_pause_between_sentences(self):
        calls = []

        def runner(sentence):
            calls.append(sentence)
            return _tone(440, 1.0, 24_000)

        tts = VieNeuTTS(model_dir="unused", voice="Truc Ly", runner=runner)
        pcm = b"".join([chunk async for chunk in tts.stream("Dạ em chào anh. Anh cần gì ạ?")])
        self.assertEqual(calls, ["Dạ em chào anh.", "Anh cần gì ạ?"])
        samples = np.frombuffer(pcm, dtype="<i2")
        pause = int(vieneu_module.SENTENCE_PAUSE_S * 16_000)
        self.assertEqual(samples.size, 16_000 + pause + 16_000)
        gap = samples[16_000 + 200 : 16_000 + pause - 200]
        self.assertLess(int(np.abs(gap).max()), 50, "silence between the sentences")

    async def test_stream_masks_pii_and_rejects_empty_text(self):
        spoken = []
        tts = VieNeuTTS(model_dir="unused", runner=lambda s: spoken.append(s) or _tone(440, 0.2, 24_000))
        [chunk async for chunk in tts.stream("Email của anh là an.nguyen@example.com.")]
        self.assertNotIn("an.nguyen@example.com", " ".join(spoken))
        with self.assertRaises(ValueError):
            [chunk async for chunk in tts.stream("   ")]


class VieNeuFromEnvTests(unittest.TestCase):
    def setUp(self):
        vieneu_module.load_voices.cache_clear()
        self.addCleanup(vieneu_module.load_voices.cache_clear)

    def _env(self, **extra):
        return {
            "VOXCARE_TTS_PROVIDER": "piper",
            "VOXCARE_TTS_PROVIDER_VI": "vieneu",
            "VOXCARE_VIENEU_VOICE": "Truc Ly",
            "VOXCARE_VIENEU_STEPS": "",
            "VOXCARE_VIENEU_SPEED": "",
            **extra,
        }

    def test_picks_the_configured_preset(self):
        with tempfile.TemporaryDirectory() as folder:
            model_dir = _model_folder(folder)
            with (
                patch.dict("os.environ", self._env(VOXCARE_VIENEU_MODEL_DIR=model_dir)),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                tts = VieNeuTTS.from_env("vi-VN")
                self.assertEqual(tts.voice_preset()[0], "Trúc Ly")
                self.assertEqual((tts.steps, tts.speed), (16, 1.0))
                with patch.dict("os.environ", {"VOXCARE_VIENEU_VOICE": ""}):
                    self.assertEqual(VieNeuTTS.from_env("vi-VN").voice_preset()[0], "Minh Quân")

    def test_reports_each_missing_piece(self):
        with tempfile.TemporaryDirectory() as folder:
            model_dir = _model_folder(folder)
            cases = [
                ("en-US", {"VOXCARE_VIENEU_MODEL_DIR": model_dir}, object(), "VIENEU_LOCALE_UNSUPPORTED"),
                ("vi-VN", {"VOXCARE_VIENEU_MODEL_DIR": ""}, object(), "VIENEU_MODEL_NOT_CONFIGURED"),
                ("vi-VN", {"VOXCARE_VIENEU_MODEL_DIR": folder}, object(), "VIENEU_MODEL_MISSING"),
                ("vi-VN", {"VOXCARE_VIENEU_MODEL_DIR": model_dir}, None, "VIENEU_NOT_INSTALLED"),
                (
                    "vi-VN",
                    {"VOXCARE_VIENEU_MODEL_DIR": model_dir, "VOXCARE_VIENEU_VOICE": "Nobody"},
                    object(),
                    "VIENEU_VOICE_INVALID",
                ),
            ]
            for locale, extra, spec, code in cases:
                with (
                    self.subTest(code=code),
                    patch.dict("os.environ", self._env(**extra)),
                    patch.object(importlib.util, "find_spec", return_value=spec),
                    self.assertRaises(ProviderUnavailable) as caught,
                ):
                    VieNeuTTS.from_env(locale)
                self.assertEqual(caught.exception.code, code)

    def test_factory_uses_vieneu_for_vietnamese_only(self):
        with tempfile.TemporaryDirectory() as folder:
            model_dir = _model_folder(folder)
            english = Path(folder) / "en_voice.onnx"
            english.write_bytes(b"onnx")
            env = self._env(VOXCARE_VIENEU_MODEL_DIR=model_dir, VOXCARE_PIPER_MODEL=str(english))
            with (
                patch.dict("os.environ", env),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                self.assertIsInstance(tts_from_env("vi-VN"), VieNeuTTS)
                self.assertIsInstance(tts_from_env("en-US"), PiperTTS)
                self.assertIn("VieNeu-TTS v3 Nano", provider_status()["tts"].detail)


@unittest.skipUnless(
    MODEL_DIR.is_dir() and importlib.util.find_spec("sea_g2p") is not None, "VieNeu model or sea-g2p not installed"
)
class VieNeuRealModelTests(unittest.IsolatedAsyncioTestCase):
    async def test_speaks_a_short_sentence(self):
        tts = VieNeuTTS(model_dir=str(MODEL_DIR), voice="Truc Ly", steps=4)
        pcm = b"".join([chunk async for chunk in tts.stream("Dạ em chào anh chị.")])
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        self.assertGreater(samples.size / 16_000, 0.6)
        self.assertLess(samples.size / 16_000, 4.0)
        self.assertGreater(float(np.sqrt(np.mean(samples**2))), 0.02, "audible speech, not silence")
