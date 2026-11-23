"""Download the offline demo models (Vosk ASR + Piper voices) into models/.

Demo-stack deviation from design section 2.1; the files are git-ignored and
this script is the only supported way to fetch them.

Usage: uv run --group demo python scripts/fetch_demo_models.py [--lang en|vi|all] [--vosk small|lgraph|large]

English Vosk models (word error rates as published by the Vosk project,
LibriSpeech test-clean / TED-LIUM):
  small   vosk-model-small-en-us-0.15   ~40 MB   9.85 / 10.38  (default)
  lgraph  vosk-model-en-us-0.22-lgraph  ~128 MB  7.82 / 8.20
  large   vosk-model-en-us-0.22         ~1.8 GB  5.69 / 6.05   (needs several GB of RAM)
Vietnamese (--lang vi): vosk-model-vn-0.4 (~78 MB download, ~170 MB extracted). The Vietnamese voice is
VieNeu-TTS v3 Nano in models/vieneu-v3-nano/ (docs/LANGUAGES.md lists its files). With both languages present the
call centre detects the caller's language from the first thing they say.
The script prints the .env lines that point at what it downloaded.
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
import zipfile
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"

VOSK_BASE_URL = "https://alphacephei.com/vosk/models"
VOSK_MODELS = {
    "small": "vosk-model-small-en-us-0.15",
    "lgraph": "vosk-model-en-us-0.22-lgraph",
    "large": "vosk-model-en-us-0.22",
}
VOSK_MODEL_VI = "vosk-model-vn-0.4"
VIENEU_MODEL_DIR = "vieneu-v3-nano"
PIPER_VOICES = {
    # name -> base URL without suffix
    "en_US-lessac-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium"
    ),
}
PIPER_FILES = (".onnx", ".onnx.json")


def _fetch(url: str, target: Path) -> None:
    print(f"downloading {url} -> {target}")
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as handle:  # noqa: S310 - fixed model hosts
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            handle.write(block)
    partial.replace(target)  # an interrupted download never looks complete


def _vosk_present(target_dir: Path) -> bool:
    return (target_dir / "final.mdl").exists() or (target_dir / "am" / "final.mdl").exists()


def fetch_vosk(dirname: str) -> str:
    target_dir = MODELS_DIR / dirname
    if _vosk_present(target_dir):
        print(f"vosk model already present: {target_dir}")
    else:
        archive = MODELS_DIR / f"{dirname}.zip"
        _fetch(f"{VOSK_BASE_URL}/{dirname}.zip", archive)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(MODELS_DIR)
        archive.unlink()
        if not _vosk_present(target_dir):
            raise RuntimeError(f"{archive.name} did not contain {dirname}/")
        print(f"vosk model ready: {target_dir}")
    return f"models/{dirname}"


def fetch_piper_voice(name: str) -> str:
    for suffix in PIPER_FILES:
        target = MODELS_DIR / f"{name}{suffix}"
        if target.exists():
            print(f"piper voice file already present: {target}")
            continue
        _fetch(f"{PIPER_VOICES[name]}{suffix}", target)
    print(f"piper voice ready: {name}")
    return f"models/{name}.onnx"


def main() -> int:
    parser = argparse.ArgumentParser(description="Download the offline demo models into models/.")
    parser.add_argument("--lang", choices=("en", "vi", "all"), default="en", help="languages to download")
    parser.add_argument("--vosk", choices=sorted(VOSK_MODELS), default="small", help="English Vosk model size")
    args = parser.parse_args()
    MODELS_DIR.mkdir(exist_ok=True)
    env_lines: list[str] = []
    try:
        if args.lang in {"en", "all"}:
            env_lines.append(f"VOXCARE_VOSK_MODEL={fetch_vosk(VOSK_MODELS[args.vosk])}")
            env_lines.append(f"VOXCARE_PIPER_MODEL={fetch_piper_voice('en_US-lessac-medium')}")
        if args.lang in {"vi", "all"}:
            env_lines.append(f"VOXCARE_VOSK_MODEL_VI={fetch_vosk(VOSK_MODEL_VI)}")
            env_lines += [
                "VOXCARE_TTS_PROVIDER_VI=vieneu",
                f"VOXCARE_VIENEU_MODEL_DIR=models/{VIENEU_MODEL_DIR}",
                "VOXCARE_VIENEU_VOICE=Truc Ly",
                "VOXCARE_VIENEU_STEPS=8",
            ]
            if not (MODELS_DIR / VIENEU_MODEL_DIR / "voices_v3_nano.json").is_file():
                print(f"models/{VIENEU_MODEL_DIR}/ is missing: see docs/LANGUAGES.md for the Vietnamese voice files.")
    except Exception as exc:
        print(f"failed to fetch demo models: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("done; set in .env:")
    for line in env_lines:
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
