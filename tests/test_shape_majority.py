"""Output shaping against the contract, majority voting, zero-parameter queries."""

import datetime as dt
from decimal import Decimal

import pytest

from forma.queries.compare import majority
from forma.queries.definition import QueryDefinition, validate_inputs
from forma.queries.shape import ShapeError, shape_rows


def _schema(**cols: dict[str, str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "rows": {"type": "array", "items": {"type": "object", "properties": cols}},
            "truncated": {"type": "boolean"},
        },
    }


DATE = {"type": "string", "format": "date"}
DEC = {"type": "string", "format": "decimal"}
INT = {"type": "integer"}
STR = {"type": "string"}


def test_values_are_converted_to_declared_types() -> None:
    utc_midnight = dt.datetime(2015, 1, 1, tzinfo=dt.UTC)
    rows = shape_rows(
        ["month", "mo", "amount", "name"],
        [(utc_midnight, Decimal("1"), Decimal("5061954.63"), "x"), (None, None, None, None)],
        _schema(month=DATE, mo=INT, amount=DEC, name=STR),
    )
    assert rows[0] == {"month": "2015-01-01", "mo": 1, "amount": "5061954.63", "name": "x"}
    assert rows[1] == {"month": None, "mo": None, "amount": None, "name": None}


@pytest.mark.parametrize(
    ("value", "prop"),
    [
        (dt.datetime(2015, 1, 1, 12, 30, tzinfo=dt.UTC), DATE),
        ("2015-01-01", DATE),
        (Decimal("1.5"), INT),
        (True, INT),
        ("12.50", DEC),
        (7, STR),
    ],
    ids=["datetime-not-midnight", "str-as-date", "fractional-as-int", "bool-as-int",
         "str-as-decimal", "int-as-string"],
)  # fmt: skip
def test_values_that_do_not_fit_are_refused(value: object, prop: dict[str, str]) -> None:
    with pytest.raises(ShapeError):
        shape_rows(["c"], [(value,)], _schema(c=prop))


def test_columns_must_match_and_be_unique() -> None:
    with pytest.raises(ShapeError, match="duplicate"):
        shape_rows(["sum", "sum"], [(1, 2)], _schema(sum=INT))
    with pytest.raises(ShapeError, match="declared"):
        shape_rows(["a", "b"], [(1, 2)], _schema(b=INT, a=INT))


def test_majority_ignores_labels_and_column_order() -> None:
    a = [("Clothing", Decimal("10.00"))]
    b = [(Decimal("10.001"), "Clothing")]  # same values, other order, rounding noise
    c = [("Clothing", Decimal("11.50"))]
    assert majority([a, b, c], min_votes=2) == 0
    assert majority([c, a, b], min_votes=2) == 1


def test_majority_fails_without_enough_agreement() -> None:
    a, b = [(1,)], [(2,)]
    assert majority([a, b, None], min_votes=2) is None  # no SQL is no vote
    assert majority([a, a, b, b], min_votes=2) is None  # a tie is not a majority
    assert majority([None, None, None], min_votes=1) is None
    assert majority([a, None, None], min_votes=1) == 0


def test_zero_parameter_definition() -> None:
    d = QueryDefinition.model_validate(
        {
            "id": "stock_groups",
            "dataset_id": "wwi",
            "title": "Stock groups",
            "description": "All stock groups",
            "sql": "SELECT sg.stockgroupname FROM warehouse.stockgroups sg",
            "parameters": [],
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            "output_schema": _schema(stockgroupname=STR),
            "provenance": {
                "ontology_question": "q",
                "original_sql": "SELECT sg.stockgroupname FROM warehouse.stockgroups sg",
                "original_parameters": {},
            },
        }
    )
    assert validate_inputs(d, "{}") == ()
