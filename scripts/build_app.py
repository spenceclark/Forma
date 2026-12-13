"""Build one app from a request file and store it as a previewable draft.

The same pipeline the Create screen uses (`forma.builder.pipeline`), printing its stage
events. Evidence goes to docs/evidence/raw/<phase>/<build_id>.json.

Usage (repo root):
  PYTHONUTF8=1 uv run python scripts/build_app.py examples/spike-d/request.json \\
      [--phase D] [--clarification "answer to the planner's question"]
"""

import argparse
import json
from pathlib import Path

from forma.builder.pipeline import BuildEvent, Pipeline, default_deps
from forma.settings import REPO_ROOT


def _print(event: BuildEvent) -> None:
    where = f"[{event.query_id}] " if event.query_id else ""
    print(f"{event.at} {event.stage:<11} {event.level:<5} {where}{event.message}", flush=True)


def main(request_path: Path, phase: str, clarification: str | None) -> None:
    spec = json.loads(request_path.read_text(encoding="utf-8"))
    deps = default_deps(REPO_ROOT / "docs" / "evidence" / "raw" / phase)
    result = Pipeline(deps, emit=_print).run(
        spec["request"], clarification, spec.get("dataset_id", "wwi")
    )
    print(result.model_dump_json(indent=1), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("request", type=Path)
    parser.add_argument("--phase", default="E")
    parser.add_argument("--clarification", default=None)
    args = parser.parse_args()
    main(args.request, args.phase, args.clarification)
