"""Phase F correctness: each trial's queries against the hand-written references.

Implements the correctness rule in docs/evidence/F-criteria.md. Draft queries run through
the runtime executor (as forma_runtime, re-admitted), references run as the owner.

Usage (repo root):
  uv run python scripts/evaluate_trials.py [--library var/trials/library.db] [--out FILE]
"""

import argparse
import itertools
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg

sys.path.insert(0, str(Path(__file__).parent))

from f_reference import (
    REFERENCES,
    Reference,
    canon,
    connect,
    parameter_sets,
    reference_rows,
)
from forma.applications.store import Bundle
from forma.queries.definition import QueryDefinition
from forma.queries.executor import Executor
from forma.settings import REPO_ROOT, get_settings

type Row = dict[str, Any]


def map_params(q: QueryDefinition, ps: dict[str, Any]) -> dict[str, Any] | str:
    """Draft inputs from a reference parameter set, by default value (criteria file)."""
    out: dict[str, Any] = {}
    for name in q.parameters:
        default = q.defaults.get(name)
        if default == "2015-01-01":
            out[name] = ps["s"]
        elif default == "2016-01-01":
            out[name] = ps["e"]
        elif default == "2015-12-31":
            out[name] = (date.fromisoformat(ps["e"]) - timedelta(days=1)).isoformat()
        elif isinstance(default, int) and not isinstance(default, bool) and "c" in ps:
            out[name] = ps["c"]
        else:
            return f"unmappable parameter {name} (default {default!r})"
    return out


def columns(rows: list[Row], declared: list[str]) -> dict[str, list[Any]]:
    """Declared columns, plus a synthetic YYYY-MM column from integer year and month."""
    cols = {c: [r[c] for r in rows] for c in declared}
    years = [c for c in declared if "year" in c.lower()]
    months = [c for c in declared if "month" in c.lower() and c not in years]
    for y, m in itertools.product(years, months):
        ys, ms = cols[y], cols[m]
        if all(isinstance(v, int) for v in ys + ms):
            cols[f"{y}+{m}"] = [f"{a:04d}-{b:02d}" for a, b in zip(ys, ms, strict=True)]
    return cols


def match(
    ref: Reference, rows: list[Row], declared: list[str], expected: list[tuple[str, ...]]
) -> list[tuple[str, ...]]:
    """Every column assignment under which the draft rows equal the reference rows."""
    cols = columns(rows, declared)
    found: list[tuple[str, ...]] = []
    for pick in itertools.permutations(cols, len(ref.kinds)):
        canon_cols = [[canon(k, v) for v in cols[c]] for k, c in zip(ref.kinds, pick, strict=True)]
        if any(v is None for col in canon_cols for v in col):
            continue
        got = [tuple(str(v) for v in t) for t in zip(*canon_cols, strict=True)] if rows else []
        if (got == expected) if ref.ordered else (sorted(got) == sorted(expected)):
            found.append(pick)
    return found


def evaluate(
    bundle: Bundle, app: int, executor: Executor, db: psycopg.Connection[tuple[Any, ...]]
) -> dict[str, Any]:
    sets = parameter_sets(db, app)
    refs = [r for r in REFERENCES if r.app == app]
    result: dict[str, Any] = {"app_id": bundle.app_id, "build_id": bundle.build_id}
    matches: dict[str, list[str]] = {r.name: [] for r in refs}
    notes: list[str] = []
    query_hits: dict[str, list[str]] = {q.id: [] for q in bundle.queries}
    for q in bundle.queries:
        declared = list(q.output_schema["properties"]["rows"]["items"]["properties"])
        runs: list[tuple[dict[str, Any], list[Row]]] = []
        for ps in sets:
            mapped = map_params(q, ps)
            if isinstance(mapped, str):
                notes.append(f"{q.id}: {mapped}")
                break
            res = executor.run_shaped(q, json.dumps(mapped))
            if res.truncated:
                notes.append(f"{q.id}: truncated at {ps}")
            runs.append((ps, res.rows))
        else:
            for ref in refs:
                common: set[tuple[str, ...]] | None = None
                for ps, rows in runs:
                    picks = set(match(ref, rows, declared, reference_rows(db, ref, ps)))
                    common = picks if common is None else common & picks
                    if not common:
                        break
                if common:
                    matches[ref.name].append(q.id)
                    query_hits[q.id].append(ref.name)
    result["matches"] = matches
    result["extras"] = [q for q, hit in query_hits.items() if not hit]
    result["notes"] = notes
    result["correct"] = all(matches.values()) and not any("unmappable" in n for n in notes)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", type=Path, default=REPO_ROOT / "var/trials/library.db")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--apps", default="", help="app_id=1|2,... instead of every trial-app* (controls)"
    )
    args = parser.parse_args()
    s = get_settings()
    executor = Executor(s.wwi_conninfo("forma_runtime", s.wwi_runtime_password))
    store = sqlite3.connect(args.library)
    rows = store.execute("select app_id, bundle_json from apps order by app_id").fetchall()
    chosen = dict(a.split("=") for a in args.apps.split(",")) if args.apps else None
    bundles = [
        (Bundle.model_validate_json(raw), int(chosen[aid]) if chosen else int(aid[9]))
        for aid, raw in rows
        if (aid in chosen if chosen else aid.startswith("trial-app"))
    ]
    results = []
    with connect() as db:
        for b, app in bundles:
            r = evaluate(b, app, executor, db)
            results.append(r)
            verdict = "correct" if r["correct"] else "INCORRECT"
            extra = f", unverified extras {r['extras']}" if r["extras"] else ""
            print(f"{b.app_id} (as app {app}) {b.build_id}: {verdict}{extra}")
            for name, qs in r["matches"].items():
                print(f"   {name}: {qs or 'NO MATCH'}")
            for n in r["notes"]:
                print(f"   note: {n}")
    if args.out:
        args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
