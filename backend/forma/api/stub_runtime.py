"""Spike B stub of the runtime query endpoint.

Serves app bundles stored as JSON under ``examples/spike-b/`` and answers
``POST /api/apps/{app_id}/queries/{query_id}/run`` with canned rows that depend on the
parameters. No database and no model: the point is to exercise the OpenUI renderer, the
per-app tool provider and the request contract.

Each request re-reads the bundle files, so the browser always gets what is on disk.

Run with::

    uv run uvicorn forma.api.stub_runtime:app --port 8100
"""

import asyncio
import hashlib
import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, create_model

from forma.settings import REPO_ROOT

BUNDLE_DIR = REPO_ROOT / "examples" / "spike-b"
ROW_CAP = 10
DATA_START = date(2013, 1, 1)
DATA_END = date(2016, 5, 31)

type JsonObject = dict[str, JsonValue]


# --------------------------------------------------------------------------------------
# Bundle and contract models
# --------------------------------------------------------------------------------------


class QueryContract(BaseModel):
    """A query as the browser and the runtime see it: id, schemas, description."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    title: str
    description: str
    input_schema: JsonObject
    output_schema: JsonObject
    # Spike-only: names the canned data generator, standing in for the SQL definition.
    stub_fixture: str | None = None


class AppBundle(BaseModel):
    """What is persisted for one app: the OpenUI program plus its query contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    format: Literal["forma.bundle/spike-b"]
    app_id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
    title: str
    created_at: str
    ui_source: str
    queries: list[QueryContract]
    openui_versions: dict[str, str]
    validation: JsonObject


class RunRequest(BaseModel):
    """The only thing the run endpoint accepts besides the ids in its path."""

    model_config = ConfigDict(extra="forbid")

    params: JsonObject


class RunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[JsonObject]
    truncated: bool


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[JsonObject] = []


class StubCall(BaseModel):
    """One recorded run request, for tests that count re-queries."""

    seq: int
    app_id: str
    query_id: str
    params: JsonObject
    status: int
    delay_ms: int
    received_at: str


def load_bundles(directory: Path = BUNDLE_DIR) -> dict[str, AppBundle]:
    bundles: dict[str, AppBundle] = {}
    for path in sorted(directory.glob("*.bundle.json")):
        bundle = AppBundle.model_validate_json(path.read_text(encoding="utf-8"))
        if bundle.app_id in bundles:
            msg = f"duplicate app_id {bundle.app_id!r} in {path.name}"
            raise ValueError(msg)
        bundles[bundle.app_id] = bundle
    return bundles


# --------------------------------------------------------------------------------------
# Input validation: a Pydantic model built from the contract's JSON Schema
# --------------------------------------------------------------------------------------


class UnsupportedSchemaError(ValueError):
    pass


def _python_type(prop: JsonValue) -> type:
    if not isinstance(prop, dict):
        raise UnsupportedSchemaError("property schema must be an object")
    kind = prop.get("type")
    fmt = prop.get("format")
    match kind, fmt:
        case "string", "date":
            return date
        case "string", "decimal":
            return Decimal
        case "string", None:
            return str
        case "integer", None:
            return int
        case "number", None:
            return float
        case "boolean", None:
            return bool
        case _:
            raise UnsupportedSchemaError(f"unsupported type/format {kind!r}/{fmt!r}")


def input_model(contract: QueryContract) -> type[BaseModel]:
    """Strict model for a contract's inputs: declared types only, required enforced, no extras."""
    schema = contract.input_schema
    if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        raise UnsupportedSchemaError("input_schema must be a closed object")
    props = schema.get("properties")
    required = schema.get("required", [])
    if not isinstance(props, dict) or not isinstance(required, list):
        raise UnsupportedSchemaError("input_schema needs properties and required")
    # Optional inputs may be omitted (default None) but, when sent, must have the declared type.
    fields: dict[str, tuple[type, object]] = {}
    for name, prop in props.items():
        py_type = _python_type(prop)
        if name in required:
            fields[name] = (py_type, ...)
        else:
            fields[name] = (py_type, None)
    return create_model(
        f"{contract.query_id}_input",
        __config__=ConfigDict(extra="forbid", strict=True),
        # cast: pyright matches a **dict against create_model's dunder keyword params too.
        **cast("dict[str, Any]", fields),
    )


# --------------------------------------------------------------------------------------
# Canned data
# --------------------------------------------------------------------------------------

# Customers (id, name, first purchase date, average daily spend in cents).
CUSTOMERS: tuple[tuple[int, str, date, int], ...] = (
    (1, "Tailspin Toys (Head Office)", date(2013, 1, 1), 41_250),
    (2, "Tailspin Toys (Sylvanite, MT)", date(2013, 1, 1), 18_830),
    (3, "Tailspin Toys (Peeples Valley, AZ)", date(2013, 2, 4), 22_310),
    (401, "Wingtip Toys (Head Office)", date(2013, 1, 1), 39_990),
    (402, "Wingtip Toys (Kapa'a, HI)", date(2013, 3, 15), 15_075),
    (801, "Eric Torres", date(2013, 6, 1), 9_120),
    (802, "Cosmina Vlad", date(2013, 9, 9), 7_445),
    (803, "Bala Dixit", date(2014, 1, 6), 11_960),
    (804, "Aleksandrs Riekstins", date(2014, 4, 21), 6_330),
    (805, "Ratan Poddar", date(2014, 11, 3), 13_500),
    (806, "Shi Tu", date(2015, 2, 2), 8_210),
    (1001, "Tailspin Toys (Medicine Lodge, KS)", date(2015, 7, 1), 20_480),
)


def _noise(*parts: object) -> int:
    digest = hashlib.sha256(json.dumps([str(p) for p in parts]).encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _cents(cents: int) -> str:
    return str((Decimal(cents) / 100).quantize(Decimal("0.01")))


class BusinessRuleError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def sales_by_customer(params: BaseModel) -> RunResponse:
    values = params.model_dump()
    start, end = values["start_date"], values["end_date"]
    if not isinstance(start, date) or not isinstance(end, date):
        raise BusinessRuleError("bad_params", "start_date and end_date must be dates")
    if end < start:
        raise BusinessRuleError("invalid_range", "end_date is before start_date")
    lo, hi = max(start, DATA_START), min(end, DATA_END)
    rows: list[JsonObject] = []
    if lo <= hi:
        for cid, name, first, daily in CUSTOMERS:
            active_from = max(lo, first)
            if active_from > hi:
                continue
            days = (hi - active_from).days + 1
            cents = days * daily + _noise(cid, active_from, hi) % 100_000
            rows.append({"customer_id": cid, "customer_name": name, "sales_amount": _cents(cents)})
    rows.sort(key=lambda r: Decimal(str(r["sales_amount"])), reverse=True)
    return RunResponse(rows=rows[:ROW_CAP], truncated=len(rows) > ROW_CAP)


def customer_invoices(params: BaseModel) -> RunResponse:
    cid = params.model_dump()["customer_id"]
    if not isinstance(cid, int):
        raise BusinessRuleError("bad_params", "customer_id must be an integer")
    match = next((c for c in CUSTOMERS if c[0] == cid), None)
    if match is None:
        return RunResponse(rows=[], truncated=False)
    _, _, first, daily = match
    count = 3 + cid % 5
    rows: list[JsonObject] = []
    for i in range(count):
        day = DATA_END - timedelta(days=(i * 37 + _noise(cid, i) % 30))
        if day < first:
            break
        cents = daily * (5 + _noise(cid, "amt", i) % 20) + _noise(cid, "c", i) % 100
        rows.append(
            {
                "invoice_id": 70_000 + cid * 10 + i,
                "invoice_date": day.isoformat(),
                "amount": _cents(cents),
            }
        )
    return RunResponse(rows=rows, truncated=False)


FIXTURES: dict[str, Callable[[BaseModel], RunResponse]] = {
    "sales_by_customer": sales_by_customer,
    "customer_invoices": customer_invoices,
}


def _delay_ms(params: JsonObject) -> int:
    """Base latency plus param-dependent jitter, so rapid changes can return out of order."""
    base = int(os.environ.get("FORMA_STUB_LATENCY_MS", "150"))
    jitter = int(os.environ.get("FORMA_STUB_JITTER_MS", "600"))
    return base + (_noise(json.dumps(params, sort_keys=True)) % jitter if jitter > 0 else 0)


# --------------------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------------------

app = FastAPI(title="Forma stub runtime (Spike B)", docs_url=None, redoc_url=None)

_calls: list[StubCall] = []
_calls_lock = threading.Lock()


def _record(app_id: str, query_id: str, params: JsonObject, status: int, delay: int) -> None:
    with _calls_lock:
        _calls.append(
            StubCall(
                seq=len(_calls) + 1,
                app_id=app_id,
                query_id=query_id,
                params=params,
                status=status,
                delay_ms=delay,
                received_at=datetime.now(UTC).isoformat(),
            )
        )


def _error(
    status: int, code: str, message: str, details: list[JsonObject] | None = None
) -> JSONResponse:
    body = ErrorBody(code=code, message=message, details=details or [])
    return JSONResponse(status_code=status, content={"error": body.model_dump()})


def _get_bundle(app_id: str) -> AppBundle:
    bundle = load_bundles().get(app_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"unknown app {app_id!r}")
    return bundle


@app.get("/api/health")
def health() -> dict[str, bool]:
    """The shell asks this on load (since Spike E); the stub is runtime-only."""
    return {"ok": True, "runtime_only": True}


@app.get("/api/apps")
def list_apps() -> list[dict[str, str]]:
    return [{"app_id": b.app_id, "title": b.title} for b in load_bundles().values()]


@app.get("/api/apps/{app_id}/bundle")
def get_bundle(app_id: str) -> AppBundle:
    return _get_bundle(app_id)


@app.post("/api/apps/{app_id}/queries/{query_id}/run", response_model=RunResponse)
async def run_query(app_id: str, query_id: str, request: RunRequest) -> RunResponse | JSONResponse:
    bundles = load_bundles()
    bundle = bundles.get(app_id)
    if bundle is None:
        _record(app_id, query_id, request.params, 404, 0)
        return _error(404, "unknown_app", f"unknown app {app_id!r}")
    contract = next((q for q in bundle.queries if q.query_id == query_id), None)
    if contract is None:
        _record(app_id, query_id, request.params, 404, 0)
        return _error(404, "unknown_query", f"app {app_id!r} has no query {query_id!r}")
    fixture = FIXTURES.get(contract.stub_fixture or contract.query_id)
    if fixture is None:
        _record(app_id, query_id, request.params, 500, 0)
        return _error(500, "no_fixture", f"no stub data for {query_id!r}")

    delay = _delay_ms(request.params)
    await asyncio.sleep(delay / 1000)
    try:
        params = input_model(contract).model_validate_json(json.dumps(request.params))
    except ValidationError as exc:
        _record(app_id, query_id, request.params, 422, delay)
        details: list[JsonObject] = [
            {"loc": [str(p) for p in err["loc"]], "msg": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return _error(
            422, "invalid_params", "parameters do not match the query's input schema", details
        )
    try:
        result = fixture(params)
    except BusinessRuleError as exc:
        _record(app_id, query_id, request.params, 422, delay)
        return _error(422, exc.code, exc.message)
    _record(app_id, query_id, request.params, 200, delay)
    return result


@app.get("/api/_stub/calls")
def list_calls() -> list[StubCall]:
    with _calls_lock:
        return list(_calls)


@app.delete("/api/_stub/calls")
def reset_calls() -> dict[str, int]:
    with _calls_lock:
        n = len(_calls)
        _calls.clear()
    return {"cleared": n}
