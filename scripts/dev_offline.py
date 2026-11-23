"""Run VoxCare + VoxCom fully offline for a demo or UI work.

No PostgreSQL, Redis or model provider is needed: data lives in memory (re-seeded on every start) and the
conversation uses the deterministic ``keyword`` planner, so no API key is spent.

    .venv/Scripts/python.exe scripts/dev_offline.py [port]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OFFLINE = {
    "VOXCARE_DATA_BACKEND": "memory",
    "VOXCARE_CONVERSATION_PROVIDER": "keyword",
    "VOXCARE_SEED_PROFILE": "core",
    "PYTHONIOENCODING": "utf-8",
}


def main() -> None:
    os.environ.update(OFFLINE)
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "src"))
    import uvicorn

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    uvicorn.run("voxcare.app:app", host="127.0.0.1", port=port, app_dir=str(ROOT / "src"))


if __name__ == "__main__":
    main()
