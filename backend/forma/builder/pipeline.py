"""One build, request → draft bundle, emitting coarse stage events as it goes.

    plan (Claude) → for each planned query, in plan order:
        discover (AO, N asks, majority) → parameterise and admit (Claude + checks)
    → generate the UI (Claude + openui-cli validate + binding gate) → draft bundle

Master-detail. A planned query can depend on an item the user picks from another
query's rows (`selected_from`). Its question then carries the placeholder `{selected}`.
The planner cannot know a real id, so after the master query is admitted the pipeline
runs it at its defaults and takes the stable id from its first row: the single integer
output column whose name contains "id". That concrete id goes into the detail question,
becomes the detail query's default after parameterisation, and so the app opens with the
master's first row selected.

Every model call, AO ask, check and event is kept in the build evidence (store +
`evidence_dir/<build_id>.json`), whatever the outcome.
"""

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import anthropic
from pydantic import BaseModel

from forma.applications.store import Bundle, Store, now
from forma.builder.discover import Discovery, discover
from forma.builder.generate_ui import Selection, UiResult, generate_ui
from forma.builder.ontology_adapter import AutoOntologyClient
from forma.builder.parameterise import BuildOutcome, BuildRequest, Parameteriser
from forma.builder.plan import AppPlan, PlannedQuery, plan_app
from forma.builder.telemetry import ModelCall
from forma.queries.definition import QueryDefinition
from forma.queries.executor import Executor
from forma.queries.shape import row_properties

SELECTED = "{selected}"

type Stage = Literal[
    "planning", "clarify", "discovering", "preparing", "building", "validating", "done", "failed"
]


class BuildEvent(BaseModel):
    at: str
    stage: Stage
    message: str
    query_id: str | None = None
    level: Literal["info", "ok", "error"] = "info"


type EventSink = Callable[[BuildEvent], None]


class QueryBuild(BaseModel):
    query_id: str
    discoveries: list[Discovery]
    outcomes: list[BuildOutcome]
    definition: QueryDefinition | None
    failure: str | None
    selected: dict[str, Any] | None = None


class BuildEvidence(BaseModel):
    request: str
    clarification: str | None
    clarification_source: Literal["user"] | None
    dataset_id: str
    started_at: str
    status: str
    plan: AppPlan | None
    plan_call: ModelCall | None
    queries: list[QueryBuild]
    ui: UiResult | None
    draft_id: str | None
    failure: str | None
    events: list[BuildEvent]
    elapsed_s: float
    totals: dict[str, Any]


class BuildResult(BaseModel):
    status: Literal["draft", "needs_clarification", "failed"]
    build_id: str
    draft_id: str | None
    clarifying_question: str | None
    failure: str | None


@dataclass
class PipelineDeps:
    client: anthropic.Anthropic
    builder_model: str
    ui_model: str
    executor: Executor
    parameteriser: Parameteriser
    store: Store
    ao_factory: Callable[[], AutoOntologyClient]
    target_db: str
    evidence_dir: Path


class BuildFailed(Exception):
    """A stage could not complete; the message is shown to the user."""


def selection_key(definition: QueryDefinition, row: dict[str, Any]) -> tuple[str, Any]:
    """The master query's stable id column and its value in `row`."""
    props = row_properties(definition.output_schema)
    ids = [c for c, p in props.items() if p.get("type") == "integer" and "id" in c.lower()]
    if len(ids) != 1:
        raise BuildFailed(
            f"query {definition.id!r} must return exactly one integer id column for selection; "
            f"it returns {sorted(props)}"
        )
    return ids[0], row[ids[0]]


def _call_records(evidence: BuildEvidence) -> list[ModelCall]:
    calls = [evidence.plan_call] if evidence.plan_call else []
    for q in evidence.queries:
        for o in q.outcomes:
            calls += [
                ModelCall(
                    stage="parameterise",
                    model=a.served_by or "?",
                    request_id=a.request_id,
                    input_tokens=int(a.usage.get("input_tokens", 0)),
                    output_tokens=int(a.usage.get("output_tokens", 0)),
                    ms=a.model_ms,
                    stop_reason=None,
                )
                for a in o.attempts
                if a.request_id
            ]
    return calls + (evidence.ui.calls if evidence.ui else [])


class Pipeline:
    def __init__(self, deps: PipelineDeps, emit: EventSink | None = None) -> None:
        self._d = deps
        self._emit_to = emit

    def _emit(
        self,
        evidence: BuildEvidence,
        stage: Stage,
        message: str,
        query_id: str | None = None,
        level: Literal["info", "ok", "error"] = "info",
    ) -> None:
        event = BuildEvent(at=now(), stage=stage, message=message, query_id=query_id, level=level)
        evidence.events.append(event)
        if self._emit_to:
            self._emit_to(event)

    def run(
        self, request: str, clarification: str | None = None, dataset_id: str = "wwi"
    ) -> BuildResult:
        started = time.perf_counter()
        ev = BuildEvidence(
            request=request,
            clarification=clarification,
            clarification_source="user" if clarification else None,
            dataset_id=dataset_id,
            started_at=now(),
            status="running",
            plan=None,
            plan_call=None,
            queries=[],
            ui=None,
            draft_id=None,
            failure=None,
            events=[],
            elapsed_s=0,
            totals={},
        )
        status: Literal["draft", "needs_clarification", "failed"] = "failed"
        try:
            status = self._run(ev, request, clarification)
        except BuildFailed as exc:
            ev.failure = str(exc)
        except Exception as exc:
            ev.failure = f"internal error: {type(exc).__name__}: {exc}"
        if status == "failed":
            self._emit(ev, "failed", ev.failure or "build failed", level="error")
        return self._finish(ev, status, started)

    # -- stages ---------------------------------------------------------------------------

    def _run(
        self, ev: BuildEvidence, request: str, clarification: str | None
    ) -> Literal["draft", "needs_clarification", "failed"]:
        d = self._d
        self._emit(ev, "planning", "Understanding the request")
        plan, call = plan_app(d.client, d.builder_model, request, clarification)
        ev.plan, ev.plan_call = plan, call
        if plan.status == "needs_clarification":
            if clarification:
                raise BuildFailed(
                    "The request is still ambiguous after one clarification: "
                    + plan.clarifying_question
                )
            self._emit(ev, "clarify", plan.clarifying_question)
            return "needs_clarification"
        self._check_selections(plan)
        self._emit(ev, "planning", f"Planned {len(plan.queries)} data questions", level="ok")

        admitted: dict[str, QueryDefinition] = {}
        with d.ao_factory() as ao:
            for planned in plan.queries:
                qb = self._build_query(ev, ao, planned, admitted)
                ev.queries.append(qb)
                if qb.failure or qb.definition is None:
                    raise BuildFailed(f"{planned.query_id}: {qb.failure}")
                admitted[planned.query_id] = qb.definition

        definitions = list(admitted.values())
        selections = self._selections(ev, admitted)
        self._emit(ev, "building", "Building the interface")
        ev.ui = generate_ui(
            d.client,
            d.ui_model,
            request,
            {
                "title": plan.title,
                "purpose": plan.purpose,
                "queries": [q.model_dump() for q in plan.queries],
            },
            definitions,
            selections=selections,
            on_attempt=lambda n, ok, errors: self._emit(
                ev,
                "validating",
                f"Interface check {n}: " + ("passed" if ok else f"{len(errors)} problems"),
                level="ok" if ok else "error",
            ),
        )
        if not ev.ui.ok or ev.ui.program is None:
            last = ev.ui.attempts[-1].errors[:3] if ev.ui.attempts else []
            raise BuildFailed("The interface did not pass validation: " + "; ".join(last))
        ev.draft_id = f"draft-{uuid.uuid4().hex[:8]}"
        self._emit(ev, "done", "Preview ready", level="ok")
        return "draft"

    @staticmethod
    def _check_selections(plan: AppPlan) -> None:
        order = [q.query_id for q in plan.queries]
        for q in plan.queries:
            if q.selected_from is None:
                if SELECTED in q.question:
                    raise BuildFailed(f"{q.query_id}: {SELECTED} without selected_from")
                continue
            if q.selected_from not in order or order.index(q.selected_from) >= order.index(
                q.query_id
            ):
                raise BuildFailed(f"{q.query_id}: selected_from must name an earlier query")
            if q.question.count(SELECTED) != 1:
                raise BuildFailed(f"{q.query_id}: the question must contain {SELECTED} once")

    def _build_query(
        self,
        ev: BuildEvidence,
        ao: AutoOntologyClient,
        planned: PlannedQuery,
        admitted: dict[str, QueryDefinition],
    ) -> QueryBuild:
        d = self._d
        qid = planned.query_id
        qb = QueryBuild(query_id=qid, discoveries=[], outcomes=[], definition=None, failure=None)
        question = planned.question
        controls = list(planned.controls)
        if planned.selected_from:
            master = admitted[planned.selected_from]
            result = d.executor.run_shaped(master, json.dumps(master.defaults))
            if not result.rows:
                qb.failure = f"{planned.selected_from} has no rows at its defaults to select from"
                return qb
            column, value = selection_key(master, result.rows[0])
            qb.selected = {"from_query": master.id, "column": column, "value": value}
            question = question.replace(SELECTED, str(value))
            # The selection is always a control, whatever the planner listed: without it the
            # parameteriser keeps the id as a literal and the app is stuck on one item.
            controls.append(
                f"the item selected from {master.id} rows: its {column} (here the literal "
                f"{value!r}) must become an input"
            )
        for _ in range(2):  # the planned question, then at most one re-ask
            self._emit(ev, "discovering", f"Asking the ontology: {question}", qid)
            found = discover(ao, d.executor, question, d.target_db)
            qb.discoveries.append(found)
            if found.sql is None:
                qb.failure = (
                    f"the ontology gave no agreed answer (coverage readings "
                    f"{found.coverage_readings}, "
                    f"agreement {found.agreement})"
                )
                return qb
            self._emit(ev, "discovering", f"Answers agree: {found.agreement}", qid, "ok")
            self._emit(ev, "preparing", "Turning the answer into a reusable query", qid)
            outcome = d.parameteriser.build(
                BuildRequest(
                    question=question,
                    original_sql=found.sql,
                    controls=controls,
                    target_db=d.target_db,
                )
            )
            qb.outcomes.append(outcome)
            if outcome.status == "admitted" and outcome.definition is not None:
                qb.definition = outcome.definition.model_copy(update={"id": qid})
                self._emit(ev, "preparing", "Query admitted", qid, "ok")
                return qb
            if outcome.status == "needs_reask" and outcome.reask_question:
                self._emit(ev, "preparing", "Asking again with a reusable shape", qid)
                question = outcome.reask_question
                continue
            qb.failure = f"the query was not admitted ({outcome.status})"
            return qb
        qb.failure = "still needs a re-ask after one re-ask"
        return qb

    @staticmethod
    def _selections(ev: BuildEvidence, admitted: dict[str, QueryDefinition]) -> list[Selection]:
        out: list[Selection] = []
        for qb in ev.queries:
            if qb.selected is None:
                continue
            detail = admitted[qb.query_id]
            inputs = [k for k, v in detail.defaults.items() if v == qb.selected["value"]]
            if len(inputs) != 1:
                raise BuildFailed(
                    f"{qb.query_id}: expected one input defaulting to the selected id "
                    f"{qb.selected['value']!r}; found {inputs}"
                )
            out.append(
                Selection(
                    query_id=qb.query_id,
                    input=inputs[0],
                    from_query=qb.selected["from_query"],
                    from_column=qb.selected["column"],
                    initial=qb.selected["value"],
                )
            )
        return out

    # -- evidence -----------------------------------------------------------------------

    def _finish(
        self,
        ev: BuildEvidence,
        status: Literal["draft", "needs_clarification", "failed"],
        started: float,
    ) -> BuildResult:
        d = self._d
        ev.status = status
        ev.elapsed_s = round(time.perf_counter() - started, 1)
        calls = _call_records(ev)
        asks = [a for q in ev.queries for disc in q.discoveries for a in disc.asks]
        ev.totals = {
            "claude_calls": len(calls),
            "claude_input_tokens": sum(c.input_tokens for c in calls),
            "claude_output_tokens": sum(c.output_tokens for c in calls),
            "claude_cache_write_tokens": sum(c.cache_write_tokens for c in calls),
            "claude_cache_read_tokens": sum(c.cache_read_tokens for c in calls),
            "claude_ms": round(sum(c.ms for c in calls)),
            "ao_asks": len(asks),
            "ao_ask_seconds": round(sum(a.elapsed_s for a in asks), 1),
            "ao_ask_seconds_max": max((a.elapsed_s for a in asks), default=0),
        }
        body = ev.model_dump_json(indent=2)
        build_id = d.store.record_build(status, body)
        d.evidence_dir.mkdir(parents=True, exist_ok=True)
        (d.evidence_dir / f"{build_id}.json").write_text(body, encoding="utf-8")
        if status == "draft" and ev.draft_id and ev.plan and ev.ui and ev.ui.program:
            assumptions = list(ev.plan.ambiguities)
            for q in ev.queries:
                if q.definition:
                    assumptions += [f"{q.query_id}: {a}" for a in q.definition.assumptions]
            d.store.save_draft(
                Bundle(
                    app_id=ev.draft_id,
                    title=ev.plan.title,
                    description=ev.plan.purpose,
                    original_request=ev.request,
                    assumptions=assumptions,
                    created_at=now(),
                    dataset_id=ev.dataset_id,
                    ui_source=ev.ui.program,
                    queries=[q.definition for q in ev.queries if q.definition],
                    openui_versions=ev.ui.openui_versions,
                    validation={
                        "ok": True,
                        "warnings": ev.ui.attempts[-1].warnings,
                        "unchecked": ev.ui.attempts[-1].unchecked,
                    },
                    build_id=build_id,
                )
            )
        return BuildResult(
            status=status,
            build_id=build_id,
            draft_id=ev.draft_id if status == "draft" else None,
            clarifying_question=ev.plan.clarifying_question
            if status == "needs_clarification" and ev.plan
            else None,
            failure=ev.failure,
        )


def default_deps(evidence_dir: Path) -> PipelineDeps:
    """The real dependencies, from `.env`: Claude, AO over REST, WWI as forma_runtime."""
    from forma.settings import REPO_ROOT, get_settings

    s = get_settings()
    key = s.anthropic_api_key
    client = anthropic.Anthropic(api_key=key.get_secret_value() if key else None)
    conninfo = s.wwi_conninfo("forma_runtime", s.wwi_runtime_password)
    executor = Executor(conninfo)
    return PipelineDeps(
        client=client,
        builder_model=s.forma_builder_model,
        ui_model=s.forma_ui_model,
        executor=executor,
        parameteriser=Parameteriser(client, s.forma_builder_model, executor, conninfo),
        store=Store(REPO_ROOT / s.forma_library_path),
        ao_factory=lambda: AutoOntologyClient(s),
        target_db=s.wwi_db_name,
        evidence_dir=evidence_dir,
    )
