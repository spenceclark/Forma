"""The runtime API: list apps, serve a bundle's browser view, run an app's query.

This module must never import `forma.builder`, the Anthropic SDK or the Auto Ontology
client: the saved app runs with no inference. `python -m forma.api --runtime-only`
asserts that at startup, and a test checks it in a fresh interpreter.

The run endpoint accepts only `{params}` for an `{app_id, query_id}` pair. The SQL,
connection and definitions come from the stored bundle, never from the request.
"""

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from forma.applications.store import Store
from forma.queries.admission import AdmissionError
from forma.queries.definition import InputError
from forma.queries.executor import Executor
from forma.queries.shape import ShapeError

if TYPE_CHECKING:  # type only: builder modules are never loaded in runtime-only mode
    from forma.api.builder import RunnerFactory

REPO_ROOT = Path(__file__).resolve().parents[3]

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class RuntimeSettings(BaseSettings):
    """Only what the runtime needs: the business DB as `forma_runtime`, and the store."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    wwi_db_host: str = "localhost"
    wwi_db_port: int = 5433
    wwi_db_name: str = "wideworldimporters"
    wwi_runtime_password: SecretStr | None = None
    forma_library_path: Path = Path("var/library.db")
    forma_runtime_log: Path = Path("var/runtime_log.jsonl")
    forma_max_concurrent_queries: int = 8

    def conninfo(self) -> str:
        pw = self.wwi_runtime_password.get_secret_value() if self.wwi_runtime_password else ""
        return (
            f"host={self.wwi_db_host} port={self.wwi_db_port} dbname={self.wwi_db_name} "
            f"user=forma_runtime password={pw}"
        )


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    params: dict[str, Any]


def _error(status: int, code: str, message: str, details: list[Any] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or []}},
    )


type Reply = dict[str, Any] | JSONResponse


def _under(root: Path, path: Path) -> Path:
    return path if path.is_absolute() else root / path


class _Csp(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


def create_app(
    settings: RuntimeSettings | None = None,
    runtime_only: bool = True,
    static_dir: Path | None = None,
    builder_runner: RunnerFactory | None = None,
) -> FastAPI:
    s = settings or RuntimeSettings()
    root = REPO_ROOT
    store = Store(_under(root, s.forma_library_path))
    executor = Executor(s.conninfo())
    gate = threading.BoundedSemaphore(s.forma_max_concurrent_queries)
    log_path = _under(root, s.forma_runtime_log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_lock = threading.Lock()
    include_drafts = not runtime_only

    app = FastAPI(title="Forma runtime", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(_Csp)
    app.state.runtime_only = runtime_only

    def log_run(entry: dict[str, Any]) -> None:
        entry["at"] = datetime.now(UTC).isoformat(timespec="milliseconds")
        with log_lock, log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")

    @app.exception_handler(RequestValidationError)
    async def _body_errors(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return _error(422, "invalid_request", "the request body is not {params: {...}}", details)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "runtime_only": runtime_only}

    @app.get("/api/apps")
    def list_apps() -> list[dict[str, Any]]:
        return store.list()

    @app.get("/api/apps/{app_id}/bundle", response_model=None)
    def get_bundle(app_id: str) -> dict[str, Any] | JSONResponse:
        bundle = store.get(app_id, include_drafts=include_drafts)
        if bundle is None:
            return _error(404, "unknown_app", f"unknown app {app_id!r}")
        return bundle.browser_view()

    @app.post("/api/apps/{app_id}/queries/{query_id}/run", response_model=None)
    def run_query(app_id: str, query_id: str, body: RunRequest) -> dict[str, Any] | JSONResponse:
        started = time.perf_counter()
        entry: dict[str, Any] = {"app_id": app_id, "query_id": query_id, "params": body.params}

        def done(status: int, result: Reply) -> Reply:
            entry["status"] = status
            entry["ms"] = round((time.perf_counter() - started) * 1000, 1)
            log_run(entry)
            return result

        bundle = store.get(app_id, include_drafts=include_drafts)
        if bundle is None:
            return done(404, _error(404, "unknown_app", f"unknown app {app_id!r}"))
        definition = bundle.query(query_id)
        if definition is None:
            return done(
                404, _error(404, "unknown_query", f"app {app_id!r} has no query {query_id!r}")
            )
        if not gate.acquire(timeout=10):
            return done(503, _error(503, "busy", "too many queries running; retry shortly"))
        try:
            result = executor.run_shaped(definition, json.dumps(body.params))
        except InputError as exc:
            return done(422, _error(422, "invalid_params", "inputs do not match", exc.errors))
        except psycopg.errors.QueryCanceled:
            return done(504, _error(504, "query_timeout", "the query took too long"))
        except ShapeError as exc:
            entry["error"] = str(exc)
            return done(500, _error(500, "output_contract", "result does not fit its contract"))
        except AdmissionError as exc:
            entry["error"] = str(exc)
            return done(500, _error(500, "not_admitted", "stored query failed admission"))
        except psycopg.Error as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            return done(502, _error(502, "database_error", "the database could not run it"))
        finally:
            gate.release()
        entry["rows"] = len(result.rows)
        entry["truncated"] = result.truncated
        entry["db_ms"] = round(result.elapsed_ms, 1)
        return done(200, {"rows": result.rows, "truncated": result.truncated})

    @app.get("/api/apps/{app_id}/inspect", response_model=None)
    def inspect(app_id: str) -> dict[str, Any] | JSONResponse:
        """Read-only provenance for the inspection drawer. SQL only outside runtime-only mode."""
        bundle = store.get(app_id, include_drafts=include_drafts)
        if bundle is None:
            return _error(404, "unknown_app", f"unknown app {app_id!r}")
        evidence = store.build_evidence(bundle.build_id) or {}
        discoveries: dict[str, Any] = {
            q.get("query_id"): q.get("discoveries", []) for q in evidence.get("queries", [])
        }
        queries: list[dict[str, Any]] = []
        for q in bundle.queries:
            asked = discoveries.get(q.id, [])
            item: dict[str, Any] = {
                **q.contract(),
                "parameters": q.parameters,
                "defaults": q.defaults,
                "limits": q.limits.model_dump(),
                "assumptions": q.assumptions,
                "ontology_question": q.provenance.ontology_question,
                "ontology_answers": [
                    {
                        "question": d.get("question"),
                        "coverage": d.get("coverage"),
                        "certified_definitions": d.get("evidence_attributes", []),
                        "agreement": d.get("agreement", []),
                    }
                    for d in asked
                ],
            }
            if not runtime_only:
                item["sql"] = q.sql
                item["original_sql"] = q.provenance.original_sql
            queries.append(item)
        return {
            "app_id": bundle.app_id,
            "title": bundle.title,
            "original_request": bundle.original_request or evidence.get("request", ""),
            "assumptions": bundle.assumptions
            or (evidence.get("plan") or {}).get("ambiguities", []),
            "build_id": bundle.build_id,
            "clarification": evidence.get("clarification"),
            "openui_versions": bundle.openui_versions,
            "sql_shown": not runtime_only,
            "queries": queries,
        }

    if not runtime_only:
        from forma.api.builder import register_builder_routes

        register_builder_routes(app, store, builder_runner)
    if static_dir is not None:
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
    return app
