"""Turn one validated Auto Ontology SQL answer into a reusable, parameterised query.

The model (Claude) only *proposes*: which literals become `$n`, their names, types,
labels, and the output column contract. Everything that decides admission is
deterministic and runs on the database's own grammar and planner:

    allowlist(original), allowlist(candidate)
    candidate == original with literals → $n           (parse-tree equality)
    names promise boundary semantics (end_* is <, last_* is <=)
    Postgres's inferred type for each $n fits the declared type
    defaults are exactly the literals that were replaced
    original and candidate-at-defaults return the same rows
    declared output columns == actual columns, with matching value types
    candidate runs with different probe values

A failed check is sent back to the model once. The model never writes a predicate:
if the requested controls cannot be made by replacing literals (e.g. the original
filters on EXTRACT(YEAR ...) = 2015 and the user asked for a date range), it must
return `needs_reask` with a better question for Auto Ontology.
"""

import datetime as dt
import json
import time
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

import anthropic
from anthropic.types.beta import BetaMessageParam
from pydantic import BaseModel, ConfigDict, Field

from forma.queries.admission import (
    AdmissionError,
    check_allowlist,
    check_boundary_names,
    check_literal_parameterisation,
)
from forma.queries.admission import Literal as SqlLiteral
from forma.queries.compare import Row, same_result
from forma.queries.definition import (
    PARAM_NAME_PATTERN,
    JsonObject,
    QueryDefinition,
    QueryLimits,
    QueryProvenance,
)
from forma.queries.executor import COMPATIBLE_OIDS, Execution, Executor, describe_parameters

type ParamType = Literal["date", "integer", "decimal", "string", "boolean"]

VALIDATION_LIMITS = QueryLimits(max_rows=10_000, timeout_ms=30_000)

# --------------------------------------------------------------------------------------
# What the model returns (structured output)
# --------------------------------------------------------------------------------------


class ParamSpec(BaseModel):
    name: Annotated[str, Field(pattern=PARAM_NAME_PATTERN)]
    type: ParamType
    label: str
    description: str


class OutputColumn(BaseModel):
    name: str
    type: ParamType
    description: str


class ProbeValue(BaseModel):
    name: str
    value: str


class Proposal(BaseModel):
    status: Literal["ok", "needs_reask"]
    reason: str
    sql: str
    parameters: list[ParamSpec]
    output_columns: list[OutputColumn]
    probe_values: list[ProbeValue]
    query_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    title: str
    description: str
    assumptions: list[str]
    reask_question: str


SYSTEM_PROMPT = """\
You turn one read-only PostgreSQL query into a reusable, parameterised query for a \
business mini-app. The query was produced and validated elsewhere; your job is only to \
choose which literal constants become parameters and to describe the result.

Rules (a deterministic checker enforces each one; a violation is rejected):
1. Replace literal constants with positional placeholders $1, $2, ... and change nothing \
else: same tables, joins, expressions, aggregates, aliases, GROUP BY, ORDER BY, LIMIT \
and casts. Number placeholders in order of first appearance, with no gaps. Keep \
whitespace and formatting as close to the original as you can.
2. Only parameterise literals that implement the requested controls. Leave other \
literals as they are.
3. One placeholder may replace several literals only if they are the same value with \
the same meaning.
4. If the requested controls cannot be made by replacing literals (for example the \
original filters on EXTRACT(YEAR FROM d) = 2015 and a date range was requested), do \
not rewrite the query. Set status to "needs_reask", explain why in reason, and write \
reask_question: the original question reworded in plain business language so the SQL \
engine will produce the needed shape. Keep concrete values equivalent to the original \
(for example "for invoices dated from 2015-01-01 up to but not including 2016-01-01" \
instead of "in 2015"), because the engine turns concrete values into literals. Never \
put SQL, column names or function names in reask_question. Leave sql equal to the \
original and parameters empty.
5. Names are snake_case. Date bounds use start_* with >=, end_* with < (exclusive), \
last_* with <= or as the upper bound of BETWEEN (inclusive). The name must match the \
operator the query actually uses.
6. Types: date (ISO YYYY-MM-DD), integer, decimal, string, boolean.
7. output_columns lists every result column in order, with the name exactly as \
PostgreSQL will return it (the alias, or the column name; an unaliased aggregate is \
named like "sum").
8. probe_values gives, for every parameter, a different plausible value inside the \
data range given, as a string, to show the control changes the result.
9. query_id is a short snake_case id; title and description are for a business user. \
State in assumptions anything a business user must know about how the figure is \
computed (for example whether amounts include tax), based only on the SQL.
"""

# --------------------------------------------------------------------------------------
# Checks and the outcome record
# --------------------------------------------------------------------------------------


class Check(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class Attempt(BaseModel):
    proposal: Proposal | None
    checks: list[Check]
    model_ms: float
    request_id: str | None
    usage: JsonObject
    served_by: str | None


class BuildRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    original_sql: str
    controls: list[str]
    dataset_id: str = "wwi"
    data_range: str = "invoice dates from 2013-01-01 to 2016-05-31"
    target_db: str | None = None


class BuildOutcome(BaseModel):
    status: Literal["admitted", "needs_reask", "rejected"]
    attempts: list[Attempt]
    definition: QueryDefinition | None = None
    reask_question: str | None = None
    default_rows: int | None = None
    probe_rows: int | None = None
    probe_changed_result: bool | None = None


def _coerce(value: SqlLiteral | str, kind: ParamType) -> object:
    """A literal (or probe string) as the Python value the runtime would bind."""
    match kind:
        case "date":
            return dt.date.fromisoformat(str(value))
        case "integer":
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError(f"{value!r} is not an integer")
            return int(str(value)) if isinstance(value, str) else int(value or 0)
        case "decimal":
            try:
                return Decimal(str(value))
            except InvalidOperation as exc:
                raise ValueError(f"{value!r} is not a decimal") from exc
        case "string":
            if not isinstance(value, str):
                raise ValueError(f"{value!r} is not a string")
            return value
        case "boolean":
            if isinstance(value, str):
                return value.lower() == "true"
            return bool(value)


def _value_type_ok(value: object, kind: ParamType) -> bool:
    if value is None:
        return True
    match kind:
        case "date":
            return isinstance(value, dt.date)
        case "integer":
            return (isinstance(value, int) and not isinstance(value, bool)) or (
                isinstance(value, Decimal) and value == value.to_integral_value()
            )
        case "decimal":
            return isinstance(value, Decimal | int | float) and not isinstance(value, bool)
        case "string":
            return isinstance(value, str)
        case "boolean":
            return isinstance(value, bool)


def _schema_for(param: ParamSpec) -> JsonObject:
    base: JsonObject = {"description": param.description, "title": param.label}
    match param.type:
        case "date":
            return {"type": "string", "format": "date", **base}
        case "decimal":
            return {"type": "string", "format": "decimal", **base}
        case other:
            return {"type": other, **base}


def _output_schema(cols: list[OutputColumn]) -> JsonObject:
    def col(c: OutputColumn) -> JsonObject:
        match c.type:
            case "date":
                return {"type": "string", "format": "date", "description": c.description}
            case "decimal":
                return {"type": "string", "format": "decimal", "description": c.description}
            case other:
                return {"type": other, "description": c.description}

    return {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {c.name: col(c) for c in cols},
                    "required": [c.name for c in cols],
                    "additionalProperties": False,
                },
            },
            "truncated": {"type": "boolean"},
        },
        "required": ["rows", "truncated"],
        "additionalProperties": False,
    }


class Parameteriser:
    def __init__(
        self,
        client: anthropic.Anthropic,
        model: str,
        executor: Executor,
        conninfo: str,
        max_attempts: int = 2,
    ) -> None:
        self._client = client
        self._model = model
        self._executor = executor
        self._conninfo = conninfo
        self._max_attempts = max_attempts

    # -- model step -------------------------------------------------------------------

    def _propose(
        self, request: BuildRequest, original: Execution, feedback: list[Check] | None
    ) -> tuple[Proposal | None, float, str | None, JsonObject, str | None, str | None]:
        sample = [dict(zip(original.columns, r, strict=True)) for r in original.rows[:5]]
        content = {
            "question": request.question,
            "requested_controls": request.controls,
            "data_range": request.data_range,
            "original_sql": request.original_sql,
            "result_columns": original.columns,
            "result_sample": sample,
            "result_row_count": len(original.rows),
        }
        messages: list[BetaMessageParam] = [
            {"role": "user", "content": json.dumps(content, default=str, indent=1)}
        ]
        if feedback:
            failed = [f"{c.name}: {c.detail}" for c in feedback if not c.passed]
            messages.append(
                {
                    "role": "user",
                    "content": "The checker rejected your previous proposal:\n"
                    + "\n".join(failed)
                    + "\nPropose again, following the rules.",
                }
            )
        started = time.perf_counter()
        response = self._client.beta.messages.parse(
            model=self._model,
            max_tokens=16_000,
            system=SYSTEM_PROMPT,
            messages=messages,
            output_format=Proposal,
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        elapsed = (time.perf_counter() - started) * 1000
        usage: JsonObject = {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
        }
        refusal = "refused" if response.stop_reason == "refusal" else None
        return (
            response.parsed_output,
            elapsed,
            response._request_id,
            usage,
            response.model,
            refusal,
        )

    # -- deterministic admission ------------------------------------------------------

    def _admit(
        self, request: BuildRequest, proposal: Proposal, original: Execution
    ) -> tuple[list[Check], QueryDefinition | None, tuple[int, int, bool] | None]:
        checks: list[Check] = []

        def check(name: str, passed: bool, detail: str = "") -> bool:
            checks.append(Check(name=name, passed=passed, detail=detail))
            return passed

        violations = check_allowlist(proposal.sql)
        if not check(
            "allowlist_candidate", not violations, "; ".join(v.message for v in violations)
        ):
            return checks, None, None
        try:
            mapping = check_literal_parameterisation(request.original_sql, proposal.sql)
        except AdmissionError as exc:
            check("literal_parameterisation", False, str(exc))
            return checks, None, None
        check("literal_parameterisation", True, f"{len(mapping.literals)} literal(s) → $n")

        names = [p.name for p in proposal.parameters]
        if not check(
            "parameter_count",
            len(names) == len(mapping.literals) and len(set(names)) == len(names),
            f"{len(names)} declared, {len(mapping.literals)} placeholders",
        ):
            return checks, None, None

        bounds = check_boundary_names(proposal.sql, names)
        if not check("boundary_names", not bounds, "; ".join(v.message for v in bounds)):
            return checks, None, None

        oids = describe_parameters(self._conninfo, proposal.sql)
        bad_types = [
            f"${i} {p.name}: declared {p.type}, Postgres infers oid {oid}"
            for i, (p, oid) in enumerate(zip(proposal.parameters, oids, strict=True), start=1)
            if oid not in COMPATIBLE_OIDS[p.type]
        ]
        if not check("postgres_types", not bad_types, "; ".join(bad_types) or str(oids)):
            return checks, None, None

        try:
            defaults = tuple(
                _coerce(mapping.literals[i], p.type)
                for i, p in enumerate(proposal.parameters, start=1)
            )
        except ValueError as exc:
            check("defaults_from_literals", False, str(exc))
            return checks, None, None
        check("defaults_from_literals", True, repr(defaults))

        candidate = self._executor.execute(proposal.sql, defaults, VALIDATION_LIMITS)
        equal = (
            not original.truncated
            and not candidate.truncated
            and same_result(original.rows, candidate.rows)
        )
        if not check(
            "same_result_at_defaults",
            equal,
            f"original {len(original.rows)} rows, candidate {len(candidate.rows)} rows",
        ):
            return checks, None, None

        declared = [c.name for c in proposal.output_columns]
        type_errors = [
            f"{c.name}: {row[i]!r} is not {c.type}"
            for row in candidate.rows[:200]
            for i, c in enumerate(proposal.output_columns[: len(row)])
            if not _value_type_ok(row[i], c.type)
        ][:3]
        if not check(
            "output_contract",
            declared == candidate.columns and not type_errors,
            f"declared {declared}, actual {candidate.columns}; {'; '.join(type_errors)}",
        ):
            return checks, None, None

        probes = {p.name: p.value for p in proposal.probe_values}
        try:
            probe_params = tuple(_coerce(probes[p.name], p.type) for p in proposal.parameters)
            probe = self._executor.execute(proposal.sql, probe_params, VALIDATION_LIMITS)
        except (KeyError, ValueError, AdmissionError) as exc:
            check("probe_runs", False, f"{type(exc).__name__}: {exc}")
            return checks, None, None
        changed = not same_result(candidate.rows, probe.rows)
        check("probe_runs", True, f"{probe_params!r} → {len(probe.rows)} rows, changed={changed}")

        definition = QueryDefinition(
            id=proposal.query_id,
            dataset_id=request.dataset_id,
            title=proposal.title,
            description=proposal.description,
            sql=proposal.sql,
            parameters=names,
            input_schema={
                "type": "object",
                "properties": {p.name: _schema_for(p) for p in proposal.parameters},
                "required": names,
                "additionalProperties": False,
            },
            output_schema=_output_schema(proposal.output_columns),
            defaults={
                p.name: _json_default(v) for p, v in zip(proposal.parameters, defaults, strict=True)
            },
            assumptions=proposal.assumptions,
            provenance=QueryProvenance(
                ontology_question=request.question,
                original_sql=request.original_sql,
                original_parameters={},
                target_db=request.target_db,
            ),
        )
        return checks, definition, (len(candidate.rows), len(probe.rows), changed)

    # -- loop -------------------------------------------------------------------------

    def build(self, request: BuildRequest) -> BuildOutcome:
        attempts: list[Attempt] = []
        original_violations = check_allowlist(request.original_sql)
        if original_violations:
            check = Check(
                name="allowlist_original",
                passed=False,
                detail="; ".join(v.message for v in original_violations),
            )
            attempts.append(
                Attempt(
                    proposal=None,
                    checks=[check],
                    model_ms=0,
                    request_id=None,
                    usage={},
                    served_by=None,
                )
            )
            return BuildOutcome(status="rejected", attempts=attempts)
        original = self._executor.execute(request.original_sql, None, VALIDATION_LIMITS)
        feedback: list[Check] | None = None
        for _ in range(self._max_attempts):
            proposal, ms, request_id, usage, served_by, refusal = self._propose(
                request, original, feedback
            )
            if proposal is None:
                checks = [Check(name="model_output", passed=False, detail=refusal or "no output")]
                attempts.append(
                    Attempt(
                        proposal=None,
                        checks=checks,
                        model_ms=ms,
                        request_id=request_id,
                        usage=usage,
                        served_by=served_by,
                    )
                )
                feedback = checks
                continue
            if proposal.status == "needs_reask":
                attempts.append(
                    Attempt(
                        proposal=proposal,
                        checks=[Check(name="needs_reask", passed=True, detail=proposal.reason)],
                        model_ms=ms,
                        request_id=request_id,
                        usage=usage,
                        served_by=served_by,
                    )
                )
                return BuildOutcome(
                    status="needs_reask",
                    attempts=attempts,
                    reask_question=proposal.reask_question,
                )
            checks, definition, counts = self._admit(request, proposal, original)
            attempts.append(
                Attempt(
                    proposal=proposal,
                    checks=checks,
                    model_ms=ms,
                    request_id=request_id,
                    usage=usage,
                    served_by=served_by,
                )
            )
            if definition is not None and counts is not None:
                return BuildOutcome(
                    status="admitted",
                    attempts=attempts,
                    definition=definition,
                    default_rows=counts[0],
                    probe_rows=counts[1],
                    probe_changed_result=counts[2],
                )
            feedback = checks
        return BuildOutcome(status="rejected", attempts=attempts)


def _json_default(value: object) -> object:
    match value:
        case dt.date():
            return value.isoformat()
        case Decimal():
            return str(value)
        case _:
            return value


__all__ = ["BuildOutcome", "BuildRequest", "Parameteriser", "Proposal", "Row"]
