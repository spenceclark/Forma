"""Master-detail resolution in the pipeline: pure functions, no Claude or AO."""

from pathlib import Path
from typing import Any

import pytest

from forma.builder.pipeline import BuildEvidence, BuildFailed, Pipeline, QueryBuild, selection_key
from forma.builder.plan import AppPlan, PlannedQuery
from forma.queries.definition import QueryDefinition

C1 = Path(__file__).resolve().parents[1] / "examples" / "spike-c" / "definitions" / "c1_total.json"


def _definition(qid: str, cols: dict[str, str], defaults: dict[str, Any]) -> QueryDefinition:
    base = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8"))
    props = {c: {"type": t} for c, t in cols.items()}
    schema = {
        "type": "object",
        "properties": {
            "rows": {"type": "array", "items": {"type": "object", "properties": props}},
            "truncated": {"type": "boolean"},
        },
    }
    return base.model_copy(update={"id": qid, "output_schema": schema, "defaults": defaults})


def _plan(*queries: PlannedQuery) -> AppPlan:
    return AppPlan(
        status="ok",
        title="t",
        purpose="p",
        queries=list(queries),
        ambiguities=[],
        clarifying_question="",
    )


def _q(qid: str, question: str, selected_from: str | None = None) -> PlannedQuery:
    return PlannedQuery(
        query_id=qid, question=question, controls=[], purpose="p", selected_from=selected_from
    )


def test_selection_key_takes_the_single_integer_id_column() -> None:
    master = _definition(
        "top", {"customerid": "integer", "customername": "string", "sales": "decimal"}, {}
    )
    row = {"customerid": 149, "customername": "Tailspin", "sales": "10.00"}
    assert selection_key(master, row) == ("customerid", 149)


@pytest.mark.parametrize(
    "cols",
    [{"name": "string", "sales": "decimal"}, {"customer_id": "integer", "invoice_id": "integer"}],
    ids=["no-id", "two-ids"],
)
def test_selection_key_refuses_ambiguous_or_missing_ids(cols: dict[str, str]) -> None:
    with pytest.raises(BuildFailed, match="exactly one integer id"):
        selection_key(_definition("top", cols, {}), dict.fromkeys(cols, 1))


def test_selected_from_must_be_an_earlier_query_with_one_placeholder() -> None:
    ok = _plan(_q("top", "top customers"), _q("detail", "invoices for customer {selected}", "top"))
    Pipeline._check_selections(ok)  # pyright: ignore[reportPrivateUsage]
    bad = [
        _plan(_q("detail", "invoices for {selected}", "top"), _q("top", "top customers")),
        _plan(_q("top", "x"), _q("detail", "invoices for customer 5", "top")),
        _plan(_q("top", "x"), _q("detail", "invoices for customer {selected}")),
    ]
    for plan in bad:
        with pytest.raises(BuildFailed):
            Pipeline._check_selections(plan)  # pyright: ignore[reportPrivateUsage]


def _evidence(queries: list[QueryBuild]) -> BuildEvidence:
    return BuildEvidence(
        request="r",
        clarification=None,
        clarification_source=None,
        dataset_id="wwi",
        started_at="",
        status="running",
        plan=None,
        plan_call=None,
        queries=queries,
        ui=None,
        draft_id=None,
        failure=None,
        events=[],
        elapsed_s=0,
        totals={},
    )


def test_selections_find_the_detail_input_by_its_default() -> None:
    detail = _definition(
        "detail", {"n": "integer"}, {"customer_id": 149, "start_date": "2015-01-01"}
    )
    qb = QueryBuild(
        query_id="detail",
        discoveries=[],
        outcomes=[],
        definition=detail,
        failure=None,
        selected={"from_query": "top", "column": "customerid", "value": 149},
    )
    [s] = Pipeline._selections(_evidence([qb]), {"detail": detail})  # pyright: ignore[reportPrivateUsage]
    assert (s.input, s.from_query, s.from_column, s.initial) == (
        "customer_id",
        "top",
        "customerid",
        149,
    )


def test_selections_fail_when_no_input_defaults_to_the_selected_id() -> None:
    detail = _definition("detail", {"n": "integer"}, {"customer_id": 7})
    qb = QueryBuild(
        query_id="detail",
        discoveries=[],
        outcomes=[],
        definition=detail,
        failure=None,
        selected={"from_query": "top", "column": "customerid", "value": 149},
    )
    with pytest.raises(BuildFailed, match="expected one input"):
        Pipeline._selections(_evidence([qb]), {"detail": detail})  # pyright: ignore[reportPrivateUsage]


def test_the_selected_id_is_always_a_control(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spike E build 2: the planner listed only "date range", so the id stayed a literal."""
    from types import SimpleNamespace
    from typing import cast

    import forma.builder.pipeline as pl
    from forma.builder.discover import AskRecord, Discovery
    from forma.builder.parameterise import BuildOutcome, BuildRequest
    from forma.queries.executor import RunResult

    master = _definition("top", {"customerid": "integer", "name": "string"}, {})
    seen: list[BuildRequest] = []

    class FakeParameteriser:
        def build(self, request: BuildRequest) -> BuildOutcome:
            seen.append(request)
            return BuildOutcome(status="rejected", attempts=[])

    def fake_discover(*_: object, **__: object) -> Discovery:
        ask = AskRecord(
            n=1, elapsed_s=0, status="ok", sql="SELECT 1", admitted=True, rows=1, error=None
        )
        return Discovery(
            question="q",
            coverage=1.0,
            evidence=None,
            evidence_attributes=[],
            asks=[ask],
            chosen=0,
            elapsed_s=0,
        )

    monkeypatch.setattr(pl, "discover", fake_discover)
    executor = SimpleNamespace(
        run_shaped=lambda *_: RunResult(
            rows=[{"customerid": 996, "name": "x"}], truncated=False, elapsed_ms=1
        )
    )
    deps = SimpleNamespace(executor=executor, parameteriser=FakeParameteriser(), target_db="wwi")
    pipeline = Pipeline(cast("pl.PipelineDeps", deps))
    planned = _q("detail", "invoices for customer ID {selected} in 2015", "top")
    qb = pipeline._build_query(  # pyright: ignore[reportPrivateUsage]
        _evidence([]), cast("pl.AutoOntologyClient", object()), planned, {"top": master}
    )
    assert qb.selected == {"from_query": "top", "column": "customerid", "value": 996}
    [request] = seen
    assert request.question == "invoices for customer ID 996 in 2015"
    assert any("customerid" in c and "996" in c for c in request.controls)
