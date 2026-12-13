"""The two saved apps' queries against the fixture (skipped when the database is down).

The bundles are the published ones, exported to examples/apps/. Correctness uses the
Phase F reference SQL and matching rule (scripts/f_reference.py, evaluate_trials.py).
"""

import json
import sys
from pathlib import Path

import psycopg
import pytest

from forma.applications.store import Bundle
from forma.queries.definition import InputError, QueryDefinition, validate_inputs
from forma.queries.executor import Executor
from forma.settings import REPO_ROOT, get_settings

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from evaluate_trials import evaluate
from f_reference import connect

BUNDLES = {
    "sales-dashboard": 1,
    "customer-explorer-invoiced-sales-excluding-tax-a8ff": 2,
}


def _bundle(app_id: str) -> Bundle:
    path = REPO_ROOT / "examples" / "apps" / f"{app_id}.bundle.json"
    return Bundle.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _executor() -> Executor:
    s = get_settings()
    return Executor(s.wwi_conninfo("forma_runtime", s.wwi_runtime_password))


def _db_up() -> bool:
    s = get_settings()
    try:
        with psycopg.connect(
            s.wwi_conninfo("forma_runtime", s.wwi_runtime_password), connect_timeout=2
        ):
            return True
    except psycopg.Error:
        return False


def _queries() -> list[QueryDefinition]:
    return [q for app_id in BUNDLES for q in _bundle(app_id).queries]


needs_db = pytest.mark.skipif(not _db_up(), reason="business database not reachable")


@needs_db
@pytest.mark.parametrize("app_id", list(BUNDLES))
def test_saved_app_matches_the_reference(app_id: str) -> None:
    with connect() as db:
        result = evaluate(_bundle(app_id), BUNDLES[app_id], _executor(), db)
    assert result["correct"], result
    assert result["extras"] == []


@needs_db
@pytest.mark.parametrize("query", _queries(), ids=lambda q: q.id)
def test_an_empty_range_returns_no_rows_or_nulls(query: QueryDefinition) -> None:
    params = {
        name: ("2030-01-01" if v == "2015-01-01" else "2030-02-01" if v == "2016-01-01" else v)
        for name, v in query.defaults.items()
    }
    rows = _executor().run_shaped(query, json.dumps(params)).rows
    # An aggregate over nothing is one row of NULLs, never a zero.
    assert all(v is None for r in rows for v in r.values()), rows


BAD_VALUES = ["2015-13-01", "yesterday", 20150101, None, "2015-01-01; select 1"]


@pytest.mark.parametrize("query", _queries(), ids=lambda q: q.id)
def test_invalid_inputs_are_rejected_before_the_database(query: QueryDefinition) -> None:
    good = dict(query.defaults)
    validate_inputs(query, json.dumps(good))
    for name in query.parameters:
        for bad in BAD_VALUES if isinstance(good[name], str) else ["996", 1.5, None, True]:
            with pytest.raises(InputError):
                validate_inputs(query, json.dumps({**good, name: bad}))
        with pytest.raises(InputError):
            validate_inputs(query, json.dumps({k: v for k, v in good.items() if k != name}))
    with pytest.raises(InputError):
        validate_inputs(query, json.dumps({**good, "extra": 1}))
