"""Spike C: do the ontology levers make Auto Ontology's tax semantics reliable?

Conditions, run in this order because the last one changes the ontology for good:
  baseline   the current ontology (Extended Price description corrected in Spike A, A10)
  evidence   the same, plus AO's `evidence` request field carrying the certified
             Extended Price description, fetched live from AO (ontology content,
             not model-written text)
  attribute  a certified SqlAttribute on the Invoice Line term:
             "Amount Excluding Tax" = extendedprice - taxamount (no evidence)

Each condition asks Q1-Q4 from examples/spike-a/questions.json `--runs` times (default
5), re-executes AO's SQL as forma_runtime and scores it against the hand-written
references: "correct" means it matched an excluding-tax interpretation.

Usage (repo root):
  PYTHONUTF8=1 uv run python scripts/spike_c_levers.py [--runs N] [condition ...]
"""

import json
import sys
from collections import Counter

import psycopg
from pydantic import BaseModel

from forma.builder.ontology_adapter import AutoOntologyClient
from forma.queries.admission import check_allowlist
from forma.queries.compare import Row, matches_reference
from forma.settings import REPO_ROOT, get_settings

QUESTIONS = REPO_ROOT / "examples" / "spike-a" / "questions.json"
OUT_DIR = REPO_ROOT / "docs" / "evidence" / "raw" / "C" / "levers"
TAX_SENSITIVE = ("q1_total_2015", "q2_by_stock_group_2015", "q3_customer_invoices_may_2015",
                 "q4_monthly_2015")  # fmt: skip

INVOICE_LINE_TERM = "bfac9f03-8acf-4e13-a49d-6e340406141c"
EXTENDED_PRICE_ATTR = "6331546b-2d84-44b3-9c83-9f9c53ad1315"
ATTRIBUTE_NAME = "Amount Excluding Tax"
ATTRIBUTE_DESCRIPTION = (
    "Invoice line amount excluding tax: extended price minus tax amount, which equals "
    "quantity x unit price. Use this for any 'sales excluding tax' or 'net of tax' figure."
)
ATTRIBUTE_SQL = "SELECT il.extendedprice - il.taxamount FROM sales.invoicelines il"


class Run(BaseModel):
    condition: str
    question_id: str
    run: int
    status: str
    elapsed_s: float
    sql: str | None
    admitted: bool
    matched: list[str]
    correct: bool
    custom_analyses_used: object = None
    error: str | None = None


def _evidence(ao: AutoOntologyClient) -> str:
    listing = ao.get_json(f"/api/terms/{INVOICE_LINE_TERM}/column-attributes")
    rows = listing.get("data", []) if isinstance(listing, dict) else []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("id") == EXTENDED_PRICE_ATTR:
            description = row.get("description")
            if isinstance(description, str) and "INCLUDING tax" in description:
                return f"Invoice line Extended Price: {description}"
    raise SystemExit("certified Extended Price description not found in AO")


def _ensure_attribute(ao: AutoOntologyClient) -> str:
    existing = ao.get_json(f"/api/terms/{INVOICE_LINE_TERM}/sql-attributes")
    rows = existing.get("data", []) if isinstance(existing, dict) else []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("name") == ATTRIBUTE_NAME:
            return str(row["id"])
    created = ao.send_json(
        "POST",
        "/api/sql-attributes",
        {
            "name": ATTRIBUTE_NAME,
            "description": ATTRIBUTE_DESCRIPTION,
            "expression": ATTRIBUTE_SQL,
            "term_id": INVOICE_LINE_TERM,
        },
    )
    data = created.get("data", {}) if isinstance(created, dict) else {}
    attr_id = str(data.get("id")) if isinstance(data, dict) else ""
    ao.send_json("PATCH", f"/api/sql-attributes/{attr_id}", {"certified": True})
    back = ao.get_json(f"/api/sql-attributes/{attr_id}")
    print(f"created SqlAttribute {attr_id}: {json.dumps(back)[:400]}", flush=True)
    return attr_id


def _score(conn: psycopg.Connection, sql: str, references: dict[str, str]) -> list[str]:
    actual: list[Row] = [tuple(r) for r in conn.execute(sql.encode())]
    matched: list[str] = []
    for name, ref in references.items():
        expected: list[Row] = [tuple(r) for r in conn.execute(ref.encode())]
        if matches_reference(actual, expected):
            matched.append(name)
    return matched


def main(runs: int, conditions: list[str]) -> None:
    settings = get_settings()
    conninfo = settings.wwi_conninfo("forma_runtime", settings.wwi_runtime_password)
    questions = {
        q["id"]: q
        for q in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
        if q["id"] in TAX_SENSITIVE
    }
    with AutoOntologyClient() as ao:
        evidence = _evidence(ao)
        for condition in conditions:
            if condition == "attribute":
                _ensure_attribute(ao)
            out = OUT_DIR / condition
            out.mkdir(parents=True, exist_ok=True)
            for n in range(1, runs + 1):
                for qid, q in questions.items():
                    result = ao.ask(
                        q["question"],
                        target_db=settings.wwi_db_name,
                        evidence=evidence if condition == "evidence" else None,
                    )
                    sql = result.answer.sql_code if result.answer else None
                    admitted = bool(sql) and not check_allowlist(sql or "")
                    matched: list[str] = []
                    error = result.error
                    if sql and admitted:
                        try:
                            with psycopg.connect(conninfo, autocommit=True) as conn:
                                conn.execute("SET statement_timeout = '30s'")
                                matched = _score(conn, sql, q["references"])
                        except psycopg.Error as exc:
                            error = f"{type(exc).__name__}: {exc}"
                    extra = result.answer.model_extra if result.answer else None
                    run = Run(
                        condition=condition,
                        question_id=qid,
                        run=n,
                        status=result.status,
                        elapsed_s=result.elapsed_s,
                        sql=sql,
                        admitted=admitted,
                        matched=matched,
                        correct=any(not m.startswith("incl") for m in matched),
                        custom_analyses_used=(extra or {}).get("custom_analyses_used"),
                        error=error,
                    )
                    (out / f"{qid}_run{n}.json").write_text(
                        run.model_dump_json(indent=2), encoding="utf-8"
                    )
                    print(
                        f"{condition:9} run {n} {qid:32} {run.elapsed_s:6.1f}s "
                        f"{'OK ' if run.correct else 'BAD'} {matched}",
                        flush=True,
                    )
    summary: Counter[tuple[str, str]] = Counter()
    totals: Counter[tuple[str, str]] = Counter()
    for path in OUT_DIR.rglob("*_run*.json"):
        run = Run.model_validate_json(path.read_text(encoding="utf-8"))
        totals[(run.condition, run.question_id)] += 1
        summary[(run.condition, run.question_id)] += run.correct
    for key in sorted(totals):
        print(f"{key[0]:9} {key[1]:32} {summary[key]}/{totals[key]}")


if __name__ == "__main__":
    args = sys.argv[1:]
    n_runs = 5
    if args[:1] == ["--runs"]:
        n_runs, args = int(args[1]), args[2:]
    main(n_runs, args or ["baseline", "evidence", "attribute"])
