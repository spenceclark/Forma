"""Build one app from a natural-language request and store it as a previewable draft.

    plan (Claude) → for each planned query: discover (AO, N asks, majority) →
    parameterise and admit (Claude + deterministic checks) → generate the UI
    (Claude + openui-cli validate) → draft bundle in the store + build evidence

Every model call, AO ask and check is recorded in the build evidence, which is kept
in the store and written to docs/evidence/raw/D/<build_id>.json, failed or not.

Usage (repo root):
  PYTHONUTF8=1 uv run python scripts/build_app.py examples/spike-d/request.json \\
      [--clarification "answer to the planner's question"]
"""

import argparse
import json
import time
import uuid
from pathlib import Path
from typing import Any

import anthropic
from pydantic import BaseModel

from forma.applications.store import Bundle, Store, now
from forma.builder.discover import Discovery, discover
from forma.builder.generate_ui import UiResult, generate_ui
from forma.builder.ontology_adapter import AutoOntologyClient
from forma.builder.parameterise import BuildOutcome, BuildRequest, Parameteriser
from forma.builder.plan import AppPlan, plan_app
from forma.builder.telemetry import ModelCall
from forma.queries.definition import QueryDefinition
from forma.queries.executor import Executor
from forma.settings import REPO_ROOT, get_settings

OUT_DIR = REPO_ROOT / "docs" / "evidence" / "raw" / "D"


class QueryBuild(BaseModel):
    query_id: str
    discoveries: list[Discovery]
    outcomes: list[BuildOutcome]
    definition: QueryDefinition | None
    failure: str | None


class BuildEvidence(BaseModel):
    request: str
    clarification: str | None
    started_at: str
    status: str
    plan: AppPlan | None
    plan_call: ModelCall | None
    queries: list[QueryBuild]
    ui: UiResult | None
    draft_id: str | None
    elapsed_s: float
    totals: dict[str, Any]


def _build_query(
    planned_id: str,
    question: str,
    controls: list[str],
    ao: AutoOntologyClient,
    executor: Executor,
    builder: Parameteriser,
    target_db: str,
) -> QueryBuild:
    qb = QueryBuild(query_id=planned_id, discoveries=[], outcomes=[], definition=None, failure=None)
    for _ in range(2):  # the planned question, then at most one re-ask
        print(f"  [{planned_id}] asking AO: {question}", flush=True)
        found = discover(ao, executor, question, target_db)
        qb.discoveries.append(found)
        votes = [a.rows is not None for a in found.asks]
        print(
            f"  [{planned_id}] coverage={found.coverage} evidence={found.evidence_attributes} "
            f"answers usable={votes} chosen={found.chosen} agreement={found.agreement} "
            f"({found.elapsed_s}s)",
            flush=True,
        )
        if found.sql is None:
            qb.failure = "no grounded majority answer from Auto Ontology"
            return qb
        outcome = builder.build(
            BuildRequest(
                question=question, original_sql=found.sql, controls=controls, target_db=target_db
            )
        )
        qb.outcomes.append(outcome)
        print(f"  [{planned_id}] parameterise: {outcome.status}", flush=True)
        if outcome.status == "admitted" and outcome.definition is not None:
            qb.definition = outcome.definition.model_copy(update={"id": planned_id})
            return qb
        if outcome.status == "needs_reask" and outcome.reask_question:
            question = outcome.reask_question
            continue
        qb.failure = f"parameterisation {outcome.status}"
        return qb
    qb.failure = "still needs a re-ask after one re-ask"
    return qb


def main(request_path: Path, clarification: str | None) -> None:
    started = time.perf_counter()
    spec = json.loads(request_path.read_text(encoding="utf-8"))
    settings = get_settings()
    key = settings.anthropic_api_key
    client = anthropic.Anthropic(api_key=key.get_secret_value() if key else None)
    conninfo = settings.wwi_conninfo("forma_runtime", settings.wwi_runtime_password)
    executor = Executor(conninfo)
    builder = Parameteriser(client, settings.forma_builder_model, executor, conninfo)
    store = Store(REPO_ROOT / settings.forma_library_path)
    evidence = BuildEvidence(
        request=spec["request"],
        clarification=clarification,
        started_at=now(),
        status="running",
        plan=None,
        plan_call=None,
        queries=[],
        ui=None,
        draft_id=None,
        elapsed_s=0,
        totals={},
    )

    def finish(status: str) -> None:
        evidence.status = status
        evidence.elapsed_s = round(time.perf_counter() - started, 1)
        calls = (
            ([evidence.plan_call] if evidence.plan_call else [])
            + [
                a_call
                for q in evidence.queries
                for o in q.outcomes
                for a_call in (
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
                )
            ]
            + (evidence.ui.calls if evidence.ui else [])
        )
        asks = [a for q in evidence.queries for d in q.discoveries for a in d.asks]
        evidence.totals = {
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
        body = evidence.model_dump_json(indent=2)
        build_id = store.record_build(status, body)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / f"{build_id}.json").write_text(body, encoding="utf-8")
        print(
            f"BUILD {status}: {build_id} draft={evidence.draft_id} "
            f"{evidence.elapsed_s}s totals={evidence.totals}",
            flush=True,
        )
        if evidence.draft_id and evidence.plan and evidence.ui and evidence.ui.program:
            bundle = Bundle(
                app_id=evidence.draft_id,
                title=evidence.plan.title,
                description=evidence.plan.purpose,
                created_at=now(),
                dataset_id=spec.get("dataset_id", "wwi"),
                ui_source=evidence.ui.program,
                queries=[q.definition for q in evidence.queries if q.definition],
                openui_versions=evidence.ui.openui_versions,
                validation={
                    "ok": True,
                    "warnings": evidence.ui.attempts[-1].warnings,
                    "unchecked": evidence.ui.attempts[-1].unchecked,
                },
                build_id=build_id,
            )
            store.save_draft(bundle)
            print(f"DRAFT {bundle.app_id} saved; preview at /?app={bundle.app_id}", flush=True)

    print("planning…", flush=True)
    plan, call = plan_app(client, settings.forma_builder_model, spec["request"], clarification)
    evidence.plan, evidence.plan_call = plan, call
    print(json.dumps(plan.model_dump(), indent=1), flush=True)
    if plan.status == "needs_clarification":
        print(f"CLARIFY: {plan.clarifying_question}", flush=True)
        finish("needs_clarification")
        return

    with AutoOntologyClient(settings) as ao:
        for planned in plan.queries:
            qb = _build_query(
                planned.query_id,
                planned.question,
                planned.controls,
                ao,
                executor,
                builder,
                settings.wwi_db_name,
            )
            evidence.queries.append(qb)
            if qb.failure:
                print(f"  [{planned.query_id}] FAILED: {qb.failure}", flush=True)
                finish("failed_discovery")
                return

    definitions = [q.definition for q in evidence.queries if q.definition]
    print("generating UI…", flush=True)
    evidence.ui = generate_ui(
        client,
        settings.forma_ui_model,
        spec["request"],
        {
            "title": plan.title,
            "purpose": plan.purpose,
            "queries": [q.model_dump() for q in plan.queries],
        },
        definitions,
    )
    for i, attempt in enumerate(evidence.ui.attempts, 1):
        print(f"  ui attempt {i}: ok={attempt.ok} errors={attempt.errors[:6]}", flush=True)
    if not evidence.ui.ok:
        finish("failed_ui")
        return
    evidence.draft_id = f"draft-{uuid.uuid4().hex[:8]}"
    finish("draft")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("request", type=Path)
    parser.add_argument("--clarification", default=None)
    args = parser.parse_args()
    main(args.request, args.clarification)
