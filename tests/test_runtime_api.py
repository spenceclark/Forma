"""The real runtime route, store and runtime-only isolation."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from forma.api.runtime import RuntimeSettings, create_app
from forma.applications.store import Bundle, Store
from forma.queries.definition import QueryDefinition

REPO = Path(__file__).resolve().parents[1]
C1 = REPO / "examples" / "spike-c" / "definitions" / "c1_total.json"


def test_runtime_module_imports_no_builder_or_model_sdk() -> None:
    code = (
        "import sys, forma.api.runtime, forma.api.__main__; "
        "bad = sorted(m for m in sys.modules if m.startswith(('forma.builder', 'anthropic'))); "
        "print(bad)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=REPO
    )
    assert out.stdout.strip() == "[]"


def _db_up() -> bool:
    try:
        with psycopg.connect(RuntimeSettings().conninfo(), connect_timeout=2):
            return True
    except psycopg.Error:
        return False


needs_db = pytest.mark.skipif(not _db_up(), reason="business database not reachable")


def _bundle(app_id: str, build_id: str) -> Bundle:
    d = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8"))
    return Bundle(
        app_id=app_id, title="t", description="d", created_at="2026-12-13T00:00:00Z",
        dataset_id="wwi", ui_source="root = Stack([])", queries=[d],
        openui_versions={}, validation={"ok": True}, build_id=build_id,
    )  # fmt: skip


@pytest.fixture
def store_path(tmp_path: Path) -> Path:
    path = tmp_path / "library.db"
    store = Store(path)
    build = store.record_build("ok", "{}")
    store.save_draft(_bundle("draft-abc", build))
    store.publish("draft-abc", "sales")
    store.save_draft(_bundle("draft-other", build))
    return path


def _client(store_path: Path, runtime_only: bool = True) -> TestClient:
    settings = RuntimeSettings(
        forma_library_path=store_path, forma_runtime_log=store_path.parent / "run.jsonl"
    )
    return TestClient(create_app(settings, runtime_only=runtime_only))


RUN = "/api/apps/sales/queries/total_sales_excl_tax_by_date_range/run"
GOOD = {"start_date": "2015-01-01", "end_date": "2016-01-01"}


@needs_db
def test_run_returns_contract_shaped_rows(store_path: Path) -> None:
    response = _client(store_path).post(RUN, json={"params": GOOD})
    assert response.status_code == 200
    assert response.json() == {
        "rows": [{"total_invoiced_sales_excl_tax": "53991490.45"}],
        "truncated": False,
    }
    log = (store_path.parent / "run.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(log[-1])["status"] == 200


@pytest.mark.parametrize(
    "body",
    [
        {"params": GOOD, "sql": "SELECT 1"},
        {"params": GOOD, "conninfo": "host=x"},
        {"params": GOOD, "definition": {}},
        {"sql": "SELECT 1"},
        {"params": "SELECT 1"},
    ],
    ids=["sql", "conninfo", "definition", "only-sql", "params-not-object"],
)
def test_anything_but_params_is_refused(store_path: Path, body: dict[str, object]) -> None:
    response = _client(store_path).post(RUN, json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@needs_db
def test_sql_inside_params_is_refused(store_path: Path) -> None:
    response = _client(store_path).post(RUN, json={"params": {**GOOD, "sql": "SELECT 1"}})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_params"


def test_scoping(store_path: Path) -> None:
    client = _client(store_path)
    other = client.post("/api/apps/sales/queries/sales_by_customer/run", json={"params": {}})
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "unknown_query"
    assert client.post(RUN.replace("/sales/", "/nope/"), json={"params": GOOD}).status_code == 404


def test_drafts_are_hidden_in_runtime_only_mode(store_path: Path) -> None:
    runtime = _client(store_path, runtime_only=True)
    assert [a["app_id"] for a in runtime.get("/api/apps").json()] == ["sales"]
    assert runtime.get("/api/apps/draft-other/bundle").status_code == 404
    preview = _client(store_path, runtime_only=False)
    assert preview.get("/api/apps/draft-other/bundle").status_code == 200


def test_browser_view_never_contains_sql(store_path: Path) -> None:
    view = _client(store_path).get("/api/apps/sales/bundle").json()
    text = json.dumps(view)
    sql = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8")).sql
    assert sql not in text
    assert "customertransactions" not in text
    for key in ('"sql"', '"provenance"', '"original_sql"', '"limits"'):
        assert key not in text
    assert view["queries"][0]["query_id"] == "total_sales_excl_tax_by_date_range"


def test_csp_header(store_path: Path) -> None:
    response = _client(store_path).get("/api/health")
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_store_is_insert_only(store_path: Path) -> None:
    db = sqlite3.connect(store_path)
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE apps SET bundle_json = '{}'")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE drafts SET bundle_json = '{}'")
    db.close()
    with pytest.raises(sqlite3.IntegrityError):
        Store(store_path).publish("draft-abc", "sales")


def test_bundle_query_ids_must_be_unique() -> None:
    d = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="unique"):
        Bundle.model_validate({**_bundle("x", "b").model_dump(), "queries": [d, d]})


def _zero_param(
    query_id: str, sql: str, cols: dict[str, str], limits: dict[str, int]
) -> QueryDefinition:
    props = {c: {"type": t} for c, t in cols.items()}
    return QueryDefinition.model_validate(
        {
            "id": query_id,
            "dataset_id": "wwi",
            "title": query_id,
            "description": query_id,
            "sql": sql,
            "parameters": [],
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            "output_schema": {
                "type": "object",
                "properties": {
                    "rows": {"type": "array", "items": {"type": "object", "properties": props}},
                    "truncated": {"type": "boolean"},
                },
            },
            "limits": limits,
            "provenance": {
                "ontology_question": "q",
                "original_sql": sql,
                "original_parameters": {},
            },
        }
    )


CROSS = "FROM sales.invoicelines a CROSS JOIN sales.invoicelines b"


@pytest.fixture
def limits_client(tmp_path: Path) -> TestClient:
    store = Store(tmp_path / "library.db")
    build = store.record_build("ok", "{}")
    slow = _zero_param("slow", f"SELECT count(*) AS n {CROSS}", {"n": "integer"},
                       {"timeout_ms": 300})  # fmt: skip
    many = _zero_param(
        "many", f"SELECT a.invoicelineid AS a_id, b.invoicelineid AS b_id {CROSS}",
        {"a_id": "integer", "b_id": "integer"}, {"max_rows": 7, "timeout_ms": 2000},
    )  # fmt: skip
    bundle = _bundle("limits", build).model_copy(update={"queries": [slow, many]})
    store.save_draft(bundle)
    store.publish("limits", "limits-app")
    settings = RuntimeSettings(
        forma_library_path=tmp_path / "library.db", forma_runtime_log=tmp_path / "run.jsonl"
    )
    return TestClient(create_app(settings, runtime_only=True))


@needs_db
def test_real_route_times_out_with_a_structured_error(limits_client: TestClient) -> None:
    response = limits_client.post("/api/apps/limits-app/queries/slow/run", json={"params": {}})
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "query_timeout"


@needs_db
def test_real_route_caps_rows_and_says_so(limits_client: TestClient) -> None:
    response = limits_client.post("/api/apps/limits-app/queries/many/run", json={"params": {}})
    assert response.status_code == 200
    body = response.json()
    assert body["truncated"] is True
    assert len(body["rows"]) == 7
    assert set(body["rows"][0]) == {"a_id", "b_id"}
