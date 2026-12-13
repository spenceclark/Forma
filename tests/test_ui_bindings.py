"""The UI gate on top of openui-cli validate: queries used, arguments bound, defaults."""

from pathlib import Path
from typing import Any

from forma.builder.generate_ui import _binding_errors  # pyright: ignore[reportPrivateUsage]
from forma.queries.compare import agreement
from forma.queries.definition import QueryDefinition

C1 = Path(__file__).resolve().parents[1] / "examples" / "spike-c" / "definitions" / "c1_total.json"
DEF = QueryDefinition.model_validate_json(C1.read_text(encoding="utf-8"))
QID = DEF.id


def _report(args: dict[str, Any], state: dict[str, Any], tool: str = QID) -> dict[str, Any]:
    return {"queries": [{"statementId": "q", "tool": tool, "args": args}], "state": state}


GOOD_ARGS = {"start_date": "$start", "end_date": "$end"}


def _good_state() -> dict[str, Any]:
    return {"$start": DEF.defaults["start_date"], "$end": DEF.defaults["end_date"]}


def test_a_bound_program_at_the_defaults_passes() -> None:
    assert _binding_errors(_report(GOOD_ARGS, _good_state()), [DEF]) == []


def test_an_unused_query_is_an_error() -> None:
    errors = _binding_errors(_report(GOOD_ARGS, _good_state(), tool="other"), [DEF])
    assert errors == [f"query {QID!r} is never used"]


def test_a_literal_argument_is_an_error() -> None:
    args = {"start_date": "2015-01-01", "end_date": "$end"}
    errors = _binding_errors(_report(args, _good_state()), [DEF])
    assert len(errors) == 1
    assert "bind it to a $variable" in errors[0]


def test_a_variable_must_start_at_the_admitted_default() -> None:
    state = {**_good_state(), "$end": "2015-12-31"}
    errors = _binding_errors(_report(GOOD_ARGS, state), [DEF])
    assert len(errors) == 1
    assert "$end starts as '2015-12-31'" in errors[0]


def test_agreement_counts_votes_per_answer() -> None:
    a, b = [(1,)], [(2,)]
    assert agreement([a, a, b, None]) == [2, 2, 1, None]
