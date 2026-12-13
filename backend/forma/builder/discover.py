"""Planned question → one validated Auto Ontology SQL answer, chosen by agreement.

For each question:
1. Coverage: AO's entity-coverage check must ground the question (no LLM fallback).
2. Evidence: the *certified* SqlAttributes among the question's coverage candidates,
   fetched from AO and passed in AO's `evidence` field. This is ontology content,
   found per question; nothing here names a term or metric.
3. Ask N times. Each answer's SQL must pass the allowlist and execute as
   `forma_runtime`; an answer without SQL, refused or failing is a vote for nothing.
4. Keep the answer that a majority agree with by result values (`compare.majority`).
   Spike C showed agreement is only meaningful once the metric is certified, which is
   why step 2 always runs; no majority fails the question.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel

from forma.builder.ontology_adapter import AutoOntologyClient
from forma.queries.admission import check_allowlist
from forma.queries.compare import Row, agreement, majority
from forma.queries.definition import QueryLimits
from forma.queries.executor import Executor

VALIDATION_LIMITS = QueryLimits(max_rows=10_000, timeout_ms=30_000)
MIN_COVERAGE = 1.0
COVERAGE_READINGS = 3


class AskRecord(BaseModel):
    n: int
    elapsed_s: float
    status: str
    sql: str | None
    admitted: bool
    rows: int | None
    error: str | None


class Discovery(BaseModel):
    question: str
    coverage: float | None
    coverage_readings: list[float | None] = []
    evidence: str | None
    evidence_attributes: list[str]
    asks: list[AskRecord]
    chosen: int | None
    agreement: list[int | None] = []
    elapsed_s: float

    @property
    def sql(self) -> str | None:
        return self.asks[self.chosen].sql if self.chosen is not None else None


def _coverage_reading(ao: AutoOntologyClient, question: str) -> tuple[float | None, Any]:
    doc = ao.check_answerable(question)
    data: Any = doc.get("data", {}) if isinstance(doc, dict) else {}
    coverage = data.get("coverage") if isinstance(data, dict) else None
    return (float(coverage) if coverage is not None else None), data


def certified_evidence(
    ao: AutoOntologyClient, question: str, max_readings: int = COVERAGE_READINGS
) -> tuple[float | None, str | None, list[str], list[float | None]]:
    """Coverage of the question, the certified SqlAttributes it touches, and every reading.

    AO's coverage check varies between calls on the same question (measured in Spike E:
    1.0 in 3 of 5 and 0.8333 in 2 of 5, with no uncovered entity named). It is read up to
    `max_readings` times and passes on the first full-coverage reading; all are recorded.
    """
    readings: list[float | None] = []
    coverage, data = None, {}
    for _ in range(max_readings):
        coverage, data = _coverage_reading(ao, question)
        readings.append(coverage)
        if coverage is not None and coverage >= MIN_COVERAGE:
            break
    lines: list[str] = []
    names: list[str] = []
    for cand in data.get("candidates") or [] if isinstance(data, dict) else []:
        if not isinstance(cand, dict) or cand.get("label") != "SqlAttribute":
            continue
        attr: Any = ao.get_json(f"/api/sql-attributes/{cand['id']}")
        attr = attr.get("data", {}) if isinstance(attr, dict) else {}
        if not isinstance(attr, dict) or not attr.get("certified"):
            continue
        names.append(f"{cand.get('term')}.{attr.get('name')}")
        lines.append(
            f"- {attr.get('name')} (of {cand.get('term')}), certified: "
            f"{attr.get('description')} Defined as: {attr.get('expression')}"
        )
    evidence = "Certified metric definitions:\n" + "\n".join(lines) if lines else None
    return coverage, evidence, names, readings


def discover(
    ao: AutoOntologyClient,
    executor: Executor,
    question: str,
    target_db: str,
    asks: int = 3,
    min_votes: int = 2,
    concurrency: int = 2,
) -> Discovery:
    started = time.perf_counter()
    coverage, evidence, names, readings = certified_evidence(ao, question)
    if coverage is not None and coverage < MIN_COVERAGE:
        return Discovery(
            question=question, coverage=coverage, coverage_readings=readings, evidence=evidence,
            evidence_attributes=names, asks=[], chosen=None,
            elapsed_s=round(time.perf_counter() - started, 1),
        )  # fmt: skip

    def one(n: int) -> tuple[AskRecord, list[Row] | None]:
        result = ao.ask(question, target_db=target_db, evidence=evidence)
        sql = result.answer.sql_code if result.answer else None
        record = AskRecord(
            n=n, elapsed_s=result.elapsed_s, status=result.status, sql=sql,
            admitted=False, rows=None, error=result.error,
        )  # fmt: skip
        if not sql:
            return record, None
        violations = check_allowlist(sql)
        if violations:
            record.error = "; ".join(v.message for v in violations)
            return record, None
        record.admitted = True
        try:
            execution = executor.execute(sql, None, VALIDATION_LIMITS)
        except Exception as exc:
            record.error = f"{type(exc).__name__}: {exc}"
            return record, None
        if execution.truncated:
            record.error = "result over the validation cap"
            return record, None
        record.rows = len(execution.rows)
        return record, execution.rows

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, range(1, asks + 1)))
    votes = [rows for _, rows in results]
    chosen = majority(votes, min_votes=min_votes)
    return Discovery(
        question=question, coverage=coverage, coverage_readings=readings, evidence=evidence,
        evidence_attributes=names,
        asks=[r for r, _ in results], chosen=chosen, agreement=agreement(votes),
        elapsed_s=round(time.perf_counter() - started, 1),
    )  # fmt: skip
