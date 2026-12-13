"""Phase F build trials: the frozen requests, N times each, through the builder pipeline.

Follows docs/evidence/F-criteria.md: a separate library (var/trials/library.db), evidence
in docs/evidence/raw/F/, one fixed answer to a clarifying question, no reruns. Trials
alternate between the apps. Each draft is published as trial-app<A>-<n>. The summary is
rewritten after every trial, so a stopped series still has its results.

Usage (repo root, AO running):
  uv run python scripts/build_trials.py [--n 3]
"""

import argparse
import json
import os
import time

os.environ["FORMA_LIBRARY_PATH"] = "var/trials/library.db"

from forma.builder.pipeline import BuildEvent, Pipeline, default_deps
from forma.settings import REPO_ROOT

EVIDENCE = REPO_ROOT / "docs" / "evidence" / "raw" / "F"
REQUESTS = {
    1: REPO_ROOT / "examples" / "spike-d" / "request.json",
    2: REPO_ROOT / "examples" / "spike-e" / "customer-explorer.request.json",
}
CLARIFICATION = "Use your best judgement and state the assumption."


def _print(event: BuildEvent) -> None:
    where = f" {event.query_id}" if event.query_id else ""
    print(f"   [{event.stage}{where}] {event.message[:150]}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=3)
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (REPO_ROOT / "var" / "trials").mkdir(parents=True, exist_ok=True)
    summary_path = EVIDENCE / "trials.json"
    summary: list[dict[str, object]] = []
    deps = default_deps(EVIDENCE)
    for n in range(1, args.n + 1):
        for app in (1, 2):
            request = json.loads(REQUESTS[app].read_text(encoding="utf-8"))["request"]
            print(f"== trial app {app} #{n}", flush=True)
            started = time.perf_counter()
            pipeline = Pipeline(deps, emit=_print)
            result = pipeline.run(request, None, "wwi")
            record: dict[str, object] = {"app": app, "n": n, "first_build": result.build_id}
            if result.status == "needs_clarification":
                record["clarifying_question"] = result.clarifying_question
                result = pipeline.run(request, CLARIFICATION, "wwi")
            record |= {
                "build_id": result.build_id,
                "status": result.status,
                "failure": result.failure,
                "elapsed_s": round(time.perf_counter() - started, 1),
            }
            if result.status == "draft" and result.draft_id:
                app_id = f"trial-app{app}-{n}"
                deps.store.publish(result.draft_id, app_id)
                record["app_id"] = app_id
            summary.append(record)
            summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            print(f"== {json.dumps(record)}", flush=True)


if __name__ == "__main__":
    main()
