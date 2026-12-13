"""Compare every query response a browser run captured with the Phase F reference SQL.

The browser suite (tests/browser/phase-f.e2e.mjs) checks that the screen shows what the
responses say. This closes the loop: each captured response is compared, by the frozen
matching rule, with the reference for the same arguments.

Usage (repo root):
  uv run python scripts/check_captured_runs.py tests/browser/artifacts/phase-f/<tag>/report.json
"""

import json
import sys
from pathlib import Path
from typing import Any

from evaluate_trials import evaluate, match
from f_reference import REFERENCES, connect, reference_rows
from forma.applications.store import Bundle
from forma.queries.executor import Executor
from forma.settings import REPO_ROOT, get_settings

APPS = {"sales-dashboard": 1, "customer-explorer-invoiced-sales-excluding-tax-a8ff": 2}


def reference_params(params: dict[str, Any]) -> dict[str, Any]:
    out = {"s": params["start_date"], "e": params["end_date"]}
    if "customer_id" in params:
        out["c"] = params["customer_id"]
    return out


def main(report_path: Path) -> None:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    s = get_settings()
    executor = Executor(s.wwi_conninfo("forma_runtime", s.wwi_runtime_password))
    checked = failed = 0
    seen: set[str] = set()
    with connect() as db:
        roles: dict[tuple[str, str], list[str]] = {}
        bundles: dict[str, Bundle] = {}
        for app_id, app in APPS.items():
            path = REPO_ROOT / "examples" / "apps" / f"{app_id}.bundle.json"
            bundles[app_id] = Bundle.model_validate_json(path.read_text(encoding="utf-8"))
            result = evaluate(bundles[app_id], app, executor, db)
            for ref_name, queries in result["matches"].items():
                for q in queries:
                    roles.setdefault((app_id, q), []).append(ref_name)
        for run in report["runs"]:
            if run["status"] != 200 or run["app"] not in APPS:
                continue
            key = json.dumps([run["app"], run["query"], run["params"]], sort_keys=True)
            definition = next(q for q in bundles[run["app"]].queries if q.id == run["query"])
            declared = list(definition.output_schema["properties"]["rows"]["items"]["properties"])
            ps = reference_params(run["params"])
            for ref_name in roles[(run["app"], run["query"])]:
                ref = next(r for r in REFERENCES if r.name == ref_name)
                ok = bool(match(ref, run["rows"], declared, reference_rows(db, ref, ps)))
                checked += 1
                failed += not ok
                if key not in seen or not ok:
                    print(f"{'ok ' if ok else 'BAD'} {run['query']} {run['params']} vs {ref_name}")
            seen.add(key)
    print(f"{checked - failed}/{checked} captured responses equal the reference")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
