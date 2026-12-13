"""Spike A: ask Auto Ontology the baseline questions and check its SQL independently.

For each question in examples/spike-a/questions.json:
1. ask Auto Ontology over REST (fixed token) and keep every SSE event;
2. re-execute the returned SQL as the restricted `forma_runtime` role;
3. compare the full result (not AO's capped sample) with each reference SQL.

Comparison is a multiset of rows. Because AO may add columns or order them
differently, each reference is matched against every injective projection of
AO's columns; numeric values are compared exactly and after rounding to 2 dp.

Usage (repo root):  uv run python scripts/spike_a_ask.py [--label NAME] [question_id ...]

With --label, results go to docs/evidence/raw/A/NAME/ instead of raw/A/.
"""

import datetime as dt
import itertools
import json
import sys
import time
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import psycopg
from pydantic import BaseModel

from forma.builder.ontology_adapter import AutoOntologyClient, QuestionResult
from forma.settings import REPO_ROOT, get_settings

QUESTIONS = REPO_ROOT / "examples" / "spike-a" / "questions.json"
OUT_DIR = REPO_ROOT / "docs" / "evidence" / "raw" / "A"

type Row = tuple[object, ...]


class Execution(BaseModel):
    ok: bool
    error: str | None = None
    columns: list[str] = []
    row_count: int = 0
    elapsed_ms: float = 0.0


class Comparison(BaseModel):
    reference: str
    exact: bool
    rounded_2dp: bool
    reference_rows: int


class QuestionReport(BaseModel):
    id: str
    question: str
    ao: QuestionResult
    execution: Execution | None
    comparisons: list[Comparison]
    verdict: str


def _norm(value: object, rounded: bool) -> object:
    match value:
        case bool():
            return value
        case int() | Decimal() | float():
            d = Decimal(str(value))
            return d.quantize(Decimal("0.01"), ROUND_HALF_UP) if rounded else d.normalize()
        case dt.datetime():
            return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
        case dt.date():
            return value.isoformat()
        case _:
            return value


def _bag(rows: list[Row], cols: tuple[int, ...], rounded: bool) -> Counter[Row]:
    return Counter(tuple(_norm(r[c], rounded) for c in cols) for r in rows)


def _matches(actual: list[Row], expected: list[Row], rounded: bool) -> bool:
    if not expected:
        return not actual
    if len(actual) != len(expected):
        return False
    width_e = len(expected[0])
    width_a = len(actual[0]) if actual else 0
    target = _bag(expected, tuple(range(width_e)), rounded)
    return any(
        _bag(actual, perm, rounded) == target
        for perm in itertools.permutations(range(width_a), width_e)
    )


def _run(conn: psycopg.Connection, query: str) -> tuple[list[str], list[Row], float]:
    started = time.perf_counter()
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '30s'")
        cur.execute(query.encode())
        rows: list[Row] = [tuple(r) for r in cur.fetchall()]
        cols = [d.name for d in cur.description or []]
    return cols, rows, (time.perf_counter() - started) * 1000


def main(selected: list[str], label: str | None = None) -> None:
    s = get_settings()
    spec: dict[str, Any] = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    out_dir = OUT_DIR / label if label else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    runtime = psycopg.connect(s.wwi_conninfo("forma_runtime", s.wwi_runtime_password))
    with AutoOntologyClient() as ao, runtime:
        for q in spec["questions"]:
            if selected and q["id"] not in selected:
                continue
            print(f"\n=== {q['id']}: {q['question']}", flush=True)
            result = ao.ask(q["question"])
            print(f"AO: {result.status} in {result.elapsed_s}s", flush=True)
            sql = result.answer.sql_code if result.answer else None
            execution: Execution | None = None
            comparisons: list[Comparison] = []
            if sql:
                print(f"SQL: {' '.join(sql.split())}", flush=True)
                try:
                    cols, rows, ms = _run(runtime, sql)
                    execution = Execution(ok=True, columns=cols, row_count=len(rows), elapsed_ms=ms)
                    for name, ref_sql in q["references"].items():
                        _, ref_rows, _ = _run(runtime, ref_sql)
                        comparisons.append(
                            Comparison(
                                reference=name,
                                exact=_matches(rows, ref_rows, rounded=False),
                                rounded_2dp=_matches(rows, ref_rows, rounded=True),
                                reference_rows=len(ref_rows),
                            )
                        )
                except psycopg.Error as exc:
                    runtime.rollback()
                    execution = Execution(ok=False, error=f"{type(exc).__name__}: {exc}")
            hits = [c.reference for c in comparisons if c.exact or c.rounded_2dp]
            if not sql:
                verdict = f"no SQL ({result.status}: {result.error})"
            elif execution and not execution.ok:
                verdict = f"SQL failed under forma_runtime: {execution.error}"
            elif hits:
                verdict = "matches " + ", ".join(hits)
            else:
                verdict = "no reference matched"
            print(f"VERDICT: {verdict}", flush=True)
            report = QuestionReport(
                id=q["id"],
                question=q["question"],
                ao=result,
                execution=execution,
                comparisons=comparisons,
                verdict=verdict,
            )
            path: Path = out_dir / f"{q['id']}.json"
            path.write_text(report.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    args = sys.argv[1:]
    run_label: str | None = None
    if args[:1] == ["--label"]:
        run_label, args = args[1], args[2:]
    main(args, run_label)
