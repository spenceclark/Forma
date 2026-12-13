"""Execute admitted SQL as the read-only `forma_runtime` role.

Every execution:
- re-runs the allowlist on the exact text (defence in depth: stored SQL is re-checked);
- runs in an explicit READ ONLY transaction with a per-query `statement_timeout`;
- reads through a server-side cursor (DECLARE ... CURSOR, sent on the extended
  protocol, so the server itself refuses a second statement even if one slipped
  past the parser) and fetches only `max_rows + 1` rows: a large result is never
  transferred, and the extra row reports truncation.
"""

import datetime as dt
import time
from dataclasses import dataclass
from decimal import Decimal

import psycopg
from psycopg import RawCursor, RawServerCursor

from forma.queries.admission import AdmissionError, check_allowlist
from forma.queries.compare import Row
from forma.queries.definition import JsonObject, QueryDefinition, QueryLimits, validate_inputs


@dataclass(frozen=True)
class Execution:
    columns: list[str]
    rows: list[Row]
    truncated: bool
    elapsed_ms: float

    def to_json_rows(self) -> list[JsonObject]:
        return [
            {c: _json_value(v) for c, v in zip(self.columns, row, strict=True)} for row in self.rows
        ]


def _json_value(value: object) -> object:
    """Decimals as strings (no float rounding), dates as ISO strings."""
    match value:
        case Decimal():
            return str(value)
        case dt.datetime() | dt.date():
            return value.isoformat()
        case _:
            return value


class Executor:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def execute(
        self, sql: str, params: tuple[object, ...] | None, limits: QueryLimits
    ) -> Execution:
        violations = check_allowlist(sql)
        if violations:
            v = violations[0]
            raise AdmissionError(v.code, f"{v.message} (+{len(violations) - 1} more)")
        started = time.perf_counter()
        with (
            psycopg.connect(self._conninfo, cursor_factory=RawCursor, autocommit=True) as conn,
            conn.transaction(),
        ):
            with conn.cursor() as setup:
                setup.execute("SET TRANSACTION READ ONLY")
                setup.execute(
                    "SELECT set_config('statement_timeout', $1, true)",
                    (f"{limits.timeout_ms}ms",),
                )
            with RawServerCursor(conn, "forma_run") as cur:
                cur.execute(sql.encode(), params or ())
                fetched: list[Row] = [tuple(r) for r in cur.fetchmany(limits.max_rows + 1)]
                columns = [d.name for d in cur.description or []]
        truncated = len(fetched) > limits.max_rows
        return Execution(
            columns=columns,
            rows=fetched[: limits.max_rows],
            truncated=truncated,
            elapsed_ms=(time.perf_counter() - started) * 1000,
        )

    def run(self, definition: QueryDefinition, raw_json: str | bytes) -> Execution:
        """The runtime path: validated inputs only, bound by position, never interpolated."""
        params = validate_inputs(definition, raw_json)
        return self.execute(definition.sql, params, definition.limits)


# Postgres type OIDs accepted for each declared JSON parameter type.
COMPATIBLE_OIDS: dict[str, frozenset[int]] = {
    "date": frozenset({1082, 1114, 1184}),  # date, timestamp, timestamptz
    "integer": frozenset({20, 21, 23, 1700}),  # int8, int2, int4, numeric
    "decimal": frozenset({1700, 700, 701}),  # numeric, float4, float8
    "string": frozenset({25, 1043, 1042}),  # text, varchar, bpchar
    "boolean": frozenset({16}),
}


def describe_parameters(conninfo: str, sql: str) -> list[int]:
    """Postgres's inferred type OID for each `$n`, from PREPARE + DESCRIBE (nothing runs)."""
    violations = check_allowlist(sql)
    if violations:
        raise AdmissionError(violations[0].code, violations[0].message)
    with psycopg.connect(conninfo, autocommit=True) as conn:
        pg = conn.pgconn
        prepared = pg.prepare(b"forma_describe", sql.encode())
        if prepared.status != psycopg.pq.ExecStatus.COMMAND_OK:
            message = (prepared.error_message or b"").decode(errors="replace").strip()
            raise AdmissionError("prepare_failed", message)
        described = pg.describe_prepared(b"forma_describe")
        return [described.param_type(i) for i in range(described.nparams)]
