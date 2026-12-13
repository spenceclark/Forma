"""Builder routes with a fake pipeline: no Claude, no Auto Ontology."""

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from forma.api.runtime import RuntimeSettings, create_app
from forma.applications.store import Bundle, Store, now
from forma.builder.pipeline import BuildEvent, BuildResult, EventSink
from forma.queries.definition import QueryDefinition

C1 = Path(__file__).resolve().parents[1] / "examples" / "spike-c" / "definitions" / "c1_total.json"


class FakeRunner:
    """Emits stage events, then stores a draft, asks to clarify, or fails."""

    def __init__(self, store: Store, emit: EventSink, gate: threading.Event | None) -> None:
        self._store, self._emit, self._gate = store, emit, gate

    def run(
        self, request: str, clarification: str | None = None, dataset_id: str = "wwi"
    ) -> BuildResult:
        self._emit(BuildEvent(at=now(), stage="planning", message="Understanding the request"))
        if self._gate:
            self._gate.wait(5)
        build_id = self._store.record_build("x", "{}")
        if "ambiguous" in request and not clarification:
            return BuildResult(
                status="needs_clarification",
                build_id=build_id,
                draft_id=None,
                clarifying_question="Which amount?",
                failure=None,
            )
        if "fail" in request:
            return BuildResult(
                status="failed",
                build_id=build_id,
                draft_id=None,
                clarifying_question=None,
                failure="no agreed answer",
            )
        d = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8"))
        draft_id = f"draft-{len(request):08x}"
        self._store.save_draft(
            Bundle(
                app_id=draft_id,
                title="Sales Overview",
                description="d",
                original_request=request,
                created_at=now(),
                dataset_id=dataset_id,
                ui_source="root = Stack([])",
                queries=[d],
                openui_versions={},
                validation={"ok": True},
                build_id=build_id,
            )
        )
        self._emit(BuildEvent(at=now(), stage="done", message="Preview ready", level="ok"))
        return BuildResult(
            status="draft",
            build_id=build_id,
            draft_id=draft_id,
            clarifying_question=None,
            failure=None,
        )


def _client(tmp_path: Path, runtime_only: bool = False, gate: threading.Event | None = None):
    path = tmp_path / "library.db"
    store = Store(path)
    settings = RuntimeSettings(forma_library_path=path, forma_runtime_log=tmp_path / "run.jsonl")
    app = create_app(
        settings,
        runtime_only=runtime_only,
        builder_runner=lambda emit: FakeRunner(store, emit, gate),
    )
    return TestClient(app), store


def _wait(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(100):
        job = client.get(f"/api/builds/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("build did not finish")


def test_build_then_save_publishes_to_the_library(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    job = client.post("/api/builds", json={"request": "Show me sales by month please"}).json()
    done = _wait(client, job["job_id"])
    assert done["status"] == "draft"
    draft_id = done["result"]["draft_id"]
    assert client.get("/api/apps").json() == []  # drafts are not in the library
    assert client.get(f"/api/apps/{draft_id}/bundle").status_code == 200  # but previewable
    saved = client.post(f"/api/drafts/{draft_id}/save", json={}).json()
    assert saved["app_id"].startswith("sales-overview-")
    assert [a["app_id"] for a in client.get("/api/apps").json()] == [saved["app_id"]]
    again = client.post(f"/api/drafts/{draft_id}/save", json={"app_id": saved["app_id"]})
    assert again.status_code == 409


def test_events_stream_as_sse_and_end_with_the_result(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    job = client.post("/api/builds", json={"request": "Show me sales by month please"}).json()
    with client.stream("GET", f"/api/builds/{job['job_id']}/events") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    assert "event: stage" in text
    assert '"stage":"done"' in text
    assert text.rstrip().splitlines()[-1].startswith('data: {"status": "draft"')


def test_one_build_at_a_time(tmp_path: Path) -> None:
    gate = threading.Event()
    client, _ = _client(tmp_path, gate=gate)
    first = client.post("/api/builds", json={"request": "Show me sales by month please"})
    second = client.post("/api/builds", json={"request": "Show me sales by month again"})
    assert first.status_code == 202
    assert second.status_code == 409
    gate.set()
    _wait(client, first.json()["job_id"])
    assert client.get("/api/builds/current").json()["job_id"] == first.json()["job_id"]


def test_clarification_round_trip(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    request = "An ambiguous sales dashboard request"
    job = _wait(client, client.post("/api/builds", json={"request": request}).json()["job_id"])
    assert job["status"] == "needs_clarification"
    assert job["result"]["clarifying_question"] == "Which amount?"
    body = {"request": request, "clarification": "Excluding tax"}
    job2 = _wait(client, client.post("/api/builds", json=body).json()["job_id"])
    assert job2["status"] == "draft"
    assert job2["clarification"] == "Excluding tax"


def test_failure_is_reported(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    job = client.post("/api/builds", json={"request": "This build will fail"}).json()
    done = _wait(client, job["job_id"])
    assert done["status"] == "failed"
    assert done["result"]["failure"] == "no agreed answer"


def test_discard_hides_the_draft_and_blocks_save(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    job = client.post("/api/builds", json={"request": "Show me sales by month please"}).json()
    draft_id = _wait(client, job["job_id"])["result"]["draft_id"]
    assert client.post(f"/api/drafts/{draft_id}/discard").status_code == 200
    assert client.get(f"/api/apps/{draft_id}/bundle").status_code == 404
    assert client.post(f"/api/drafts/{draft_id}/save", json={}).status_code == 404


def test_runtime_only_has_no_builder_routes(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, runtime_only=True)
    assert client.post("/api/builds", json={"request": "Show me sales"}).status_code in (404, 405)
    assert client.post("/api/drafts/draft-1/save", json={}).status_code in (404, 405)


def test_inspect_shows_sql_only_in_builder_mode(tmp_path: Path) -> None:
    client, store = _client(tmp_path)
    job = client.post("/api/builds", json={"request": "Show me sales by month please"}).json()
    draft_id = _wait(client, job["job_id"])["result"]["draft_id"]
    app_id = client.post(f"/api/drafts/{draft_id}/save", json={}).json()["app_id"]
    builder_view = client.get(f"/api/apps/{app_id}/inspect").json()
    assert builder_view["sql_shown"] is True
    assert "SELECT" in builder_view["queries"][0]["sql"]
    runtime = TestClient(
        create_app(
            RuntimeSettings(
                forma_library_path=tmp_path / "library.db", forma_runtime_log=tmp_path / "run.jsonl"
            ),
            runtime_only=True,
        )
    )
    runtime_view = runtime.get(f"/api/apps/{app_id}/inspect").json()
    assert runtime_view["sql_shown"] is False
    assert "sql" not in runtime_view["queries"][0]
    assert "original_sql" not in runtime_view["queries"][0]
    assert runtime_view["original_request"] == "Show me sales by month please"
    del store


@pytest.mark.parametrize("body", [{"request": "short"}, {"request": "x" * 20, "sql": "SELECT 1"}])
def test_bad_build_requests_are_refused(tmp_path: Path, body: dict[str, object]) -> None:
    client, _ = _client(tmp_path)
    assert client.post("/api/builds", json=body).status_code == 422
