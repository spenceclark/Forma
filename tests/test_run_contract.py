"""The run request contract and app scoping, on the Spike B run endpoint.

Spike D replaces the stub's canned data with the real executor behind the same route
and request model; these tests pin the contract both must keep: the body carries only
`params`, and a query is reachable only through the app that declares it.
"""

import datetime as dt
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from forma.api.stub_runtime import app
from forma.queries.compare import matches_reference, same_result

client = TestClient(app)
RUN = "/api/apps/spike-b-sales/queries/sales_by_customer/run"
GOOD = {"start_date": "2016-01-01", "end_date": "2016-01-31"}


def test_valid_request_runs() -> None:
    response = client.post(RUN, json={"params": GOOD})
    assert response.status_code == 200
    assert response.json()["rows"]


@pytest.mark.parametrize(
    "extra",
    [
        {"sql": "SELECT * FROM sales.invoices"},
        {"query": "SELECT 1"},
        {"conninfo": "host=evil dbname=postgres user=postgres"},
        {"definition": {"sql": "SELECT 1", "parameters": []}},
        {"app_id": "spike-b-sales-renamed"},
    ],
    ids=["sql", "query", "conninfo", "definition", "app_id"],
)
def test_body_fields_other_than_params_are_refused(extra: dict[str, object]) -> None:
    response = client.post(RUN, json={"params": GOOD, **extra})
    assert response.status_code == 422


def test_sql_inside_params_is_refused_by_the_contract() -> None:
    response = client.post(RUN, json={"params": {**GOOD, "sql": "SELECT 1"}})
    assert response.status_code == 422


def test_query_of_another_app_is_not_reachable() -> None:
    other = "/api/apps/spike-b-sales/queries/q_rev_by_cust_v7/run"
    response = client.post(other, json={"params": GOOD})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_query"


def test_unknown_app_is_not_reachable() -> None:
    response = client.post("/api/apps/nope/queries/sales_by_customer/run", json={"params": GOOD})
    assert response.status_code == 404


# -- comparison semantics (no database) ----------------------------------------------


def test_duplicates_are_preserved() -> None:
    assert not same_result([(1,), (1,)], [(1,)])
    assert not same_result([(1,), (1,), (2,)], [(1,), (2,), (2,)])


def test_nulls_and_decimals() -> None:
    assert same_result([(None, Decimal("1.50"))], [(None, Decimal("1.5"))])
    assert not same_result([(None,)], [(0,)])
    assert not same_result([(Decimal("1.50"),)], [(Decimal("1.51"),)])


def test_order_is_ignored_but_columns_are_not() -> None:
    assert same_result([(1, "a"), (2, "b")], [(2, "b"), (1, "a")])
    assert not same_result([(1, "a")], [("a", 1)])


def test_reference_match_allows_projection_and_rounding() -> None:
    actual = [(437, dt.date(2015, 5, 5), Decimal("3122.004"))]
    expected = [(dt.date(2015, 5, 5), Decimal("3122.00"))]
    assert matches_reference(actual, expected)
    assert not matches_reference(actual, expected, rounded=False)
