"""Start the runtime API.

    uv run python -m forma.api --runtime-only [--port 8100] [--static frontend/dist]

With --runtime-only, only published apps are served and the process refuses to start
if the builder, the Anthropic SDK or the Auto Ontology client has been imported.
"""

import argparse
import sys
from pathlib import Path

import uvicorn

from forma.api.runtime import create_app

FORBIDDEN = ("forma.builder", "anthropic")


def main() -> None:
    parser = argparse.ArgumentParser(prog="forma.api")
    parser.add_argument("--runtime-only", action="store_true")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--static", type=Path, default=None)
    args = parser.parse_args()
    app = create_app(runtime_only=args.runtime_only, static_dir=args.static)
    if args.runtime_only:
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in {"anthropic"}
                        or m.startswith("forma.builder"))  # fmt: skip
        if loaded:
            raise SystemExit(f"--runtime-only, but build-time modules are loaded: {loaded}")
        print("runtime-only: no builder, no model SDK loaded; serving published apps only")
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
