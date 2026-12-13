"""Builder routes: start a build, follow its stages, Save or Discard the draft.

Mounted only when the server runs without --runtime-only (`create_app` imports this
module inside that branch), so the runtime never loads the builder, the Anthropic SDK or
the Auto Ontology client.

A build runs in a background thread, one at a time; its state stays in memory and can
be re-read (GET) after a page reload. Stage events are also streamed as Server-Sent
Events. One clarification round is allowed: the answer is sent with a new build of
the same request and recorded in the build evidence as user-provided.
"""

import json
import re
import threading
import uuid
from collections.abc import Callable, Iterator
from typing import Any, Literal, Protocol

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from forma.applications.store import Store, now
from forma.builder.pipeline import BuildEvent, BuildResult, EventSink, Pipeline, default_deps
from forma.settings import REPO_ROOT

EVIDENCE_DIR = REPO_ROOT / "docs" / "evidence" / "raw" / "E"
KEEPALIVE_S = 15.0


class Runner(Protocol):
    def run(
        self, request: str, clarification: str | None = None, dataset_id: str = "wwi"
    ) -> BuildResult: ...


type RunnerFactory = Callable[[EventSink], Runner]


def default_runner(emit: EventSink) -> Runner:
    return Pipeline(default_deps(EVIDENCE_DIR), emit=emit)


class StartBuild(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: str = Field(min_length=10, max_length=4000)
    clarification: str | None = Field(default=None, max_length=1000)
    dataset_id: Literal["wwi"] = "wwi"


class SaveDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")


class Job(BaseModel):
    job_id: str
    request: str
    clarification: str | None
    started_at: str
    status: Literal["running", "draft", "needs_clarification", "failed"]
    events: list[BuildEvent]
    result: BuildResult | None


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message, "details": []}}
    )


def slug_app_id(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48] or "app"
    return f"{base}-{uuid.uuid4().hex[:4]}"


class BuildManager:
    def __init__(self, runner_factory: RunnerFactory) -> None:
        self._factory = runner_factory
        self._jobs: dict[str, Job] = {}
        self._cond = threading.Condition()
        self._current: str | None = None

    def start(self, body: StartBuild) -> Job | None:
        with self._cond:
            if self._current and self._jobs[self._current].status == "running":
                return None
            job = Job(
                job_id=f"job-{uuid.uuid4().hex[:10]}",
                request=body.request,
                clarification=body.clarification,
                started_at=now(),
                status="running",
                events=[],
                result=None,
            )
            self._jobs[job.job_id] = job
            self._current = job.job_id
        threading.Thread(target=self._run, args=(job, body), daemon=True).start()
        return job

    def _run(self, job: Job, body: StartBuild) -> None:
        def emit(event: BuildEvent) -> None:
            with self._cond:
                job.events.append(event)
                self._cond.notify_all()

        try:
            result = self._factory(emit).run(body.request, body.clarification, body.dataset_id)
        except Exception as exc:
            result = BuildResult(
                status="failed",
                build_id="",
                draft_id=None,
                clarifying_question=None,
                failure=f"internal error: {type(exc).__name__}",
            )
        with self._cond:
            job.result = result
            job.status = result.status
            self._cond.notify_all()

    def get(self, job_id: str) -> Job | None:
        with self._cond:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    def current(self) -> Job | None:
        with self._cond:
            return self.get(self._current) if self._current else None

    def stream(self, job_id: str, after: int) -> Iterator[str]:
        index = after
        while True:
            with self._cond:
                job = self._jobs[job_id]
                if len(job.events) <= index and job.status == "running":
                    self._cond.wait(timeout=KEEPALIVE_S)
                fresh = job.events[index:]
                finished = job.status != "running"
                result = job.result
            for event in fresh:
                index += 1
                yield f"id: {index}\nevent: stage\ndata: {event.model_dump_json()}\n\n"
            if finished and result is not None:
                end = json.dumps({"status": job.status, "result": result.model_dump()})
                yield f"event: end\ndata: {end}\n\n"
                return
            if not fresh:
                yield ": keepalive\n\n"


def register_builder_routes(
    app: FastAPI, store: Store, runner_factory: RunnerFactory | None = None
) -> BuildManager:
    manager = BuildManager(runner_factory or default_runner)

    @app.post("/api/builds", status_code=202, response_model=None)
    def start_build(body: StartBuild) -> dict[str, Any] | JSONResponse:
        job = manager.start(body)
        if job is None:
            return _error(409, "build_running", "a build is already running; wait for it")
        return job.model_dump()

    @app.get("/api/builds/current", response_model=None)
    def current_build() -> dict[str, Any] | None:
        job = manager.current()
        return job.model_dump() if job else None

    @app.get("/api/builds/{job_id}", response_model=None)
    def get_build(job_id: str) -> dict[str, Any] | JSONResponse:
        job = manager.get(job_id)
        return job.model_dump() if job else _error(404, "unknown_build", job_id)

    @app.get("/api/builds/{job_id}/events", response_model=None)
    def build_events(job_id: str, after: int = 0) -> StreamingResponse | JSONResponse:
        if manager.get(job_id) is None:
            return _error(404, "unknown_build", job_id)
        return StreamingResponse(
            manager.stream(job_id, max(after, 0)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/drafts/{draft_id}/save", response_model=None)
    def save_draft(draft_id: str, body: SaveDraft) -> dict[str, Any] | JSONResponse:
        draft = store.get(draft_id, include_drafts=True)
        if draft is None or not draft_id.startswith("draft-"):
            return _error(404, "unknown_draft", draft_id)
        try:
            bundle = store.publish(draft_id, body.app_id or slug_app_id(draft.title))
        except KeyError:
            return _error(404, "unknown_draft", draft_id)
        except Exception as exc:
            return _error(409, "not_saved", f"{type(exc).__name__}: {exc}")
        return {"app_id": bundle.app_id, "title": bundle.title}

    @app.post("/api/drafts/{draft_id}/discard", response_model=None)
    def discard_draft(draft_id: str) -> dict[str, Any] | JSONResponse:
        if store.get(draft_id, include_drafts=True) is None or not draft_id.startswith("draft-"):
            return _error(404, "unknown_draft", draft_id)
        store.discard(draft_id)
        return {"discarded": draft_id}

    return manager
