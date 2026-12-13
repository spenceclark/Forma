"""Start a Forma server for the demo video, against the video's own library.

The recording must start from an empty app list, and the library is insert-only, so the
video uses a separate SQLite file (var/video/library.db) and leaves var/library.db alone.

    uv run python video/serve.py builder    # builder mode, port 8120
    uv run python video/serve.py offline    # scripts/runtime_offline.py, port 8121

Both serve the frontend built into var/video/dist.
"""

import os
import runpy
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT = Path("var/video")
STATIC = OUT / "dist"

MODES = {
    "builder": ["forma.api", "--port", "8120", "--static", str(STATIC)],
    "offline": [
        "runtime_offline.py",
        "--port",
        "8121",
        "--static",
        str(STATIC),
        "--egress-log",
        str(OUT / "offline" / "egress.jsonl"),
    ],
}


def main(mode: str) -> None:
    os.chdir(REPO_ROOT)
    os.environ["FORMA_LIBRARY_PATH"] = str(OUT / "library.db")
    sys.argv = MODES[mode]
    os.environ["FORMA_RUNTIME_LOG"] = str(OUT / mode / "runtime_log.jsonl")
    if mode == "builder":
        runpy.run_module("forma.api", run_name="__main__")
    else:
        runpy.run_path(str(REPO_ROOT / "scripts" / "runtime_offline.py"), run_name="__main__")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in MODES:
        raise SystemExit(__doc__)
    main(sys.argv[1])
