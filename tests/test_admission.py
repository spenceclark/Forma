"""Static admission: no database needed."""

import json
from pathlib import Path

import pytest

from forma.queries.admission import (
    AdmissionError,
    check_allowlist,
    check_boundary_names,
    check_literal_parameterisation,
    param_operators,
)
from forma.queries.definition import InputError, QueryDefinition, validate_inputs

REPO = Path(__file__).resolve().parents[1]

HOSTILE = {
    "two statements": "select 1; select 2",
    "statement after comment": "select 1 -- x\n; drop table sales.invoices",
    "insert": "insert into sales.invoices default values",
    "update": "update sales.invoices set comments = 'x'",
    "write cte": "with d as (delete from sales.invoices returning *) select * from d",
    "insert cte": "with d as (insert into sales.x values (1) returning *) select * from d",
    "select into": "select * into public.copy from sales.invoices",
    "for update": "select * from sales.invoices for update",
    "for share": "select * from sales.invoices for key share",
    "pg_sleep": "select pg_sleep(10)",
    "set_config": "select set_config('statement_timeout', '0', false)",
    "current_setting": "select current_setting('data_directory')",
    "pg_read_file": "select pg_read_file('/etc/passwd')",
    "lo_import": "select lo_import('/etc/passwd')",
    "dblink": "select public.dblink('host=x', 'select 1')",
    "schema-qualified function": "select pg_catalog.pg_sleep(1)",
    "catalog table": "select * from pg_catalog.pg_authid",
    "information_schema": "select * from information_schema.columns",
    "unqualified table": "select * from invoices",
    "public schema": "select * from public.anything",
    "function in from": "select * from generate_series(1, 1000000000)",
    "recursive cte": (
        "with recursive r(n) as (select 1 union all select n + 1 from r) select * from r"
    ),
    "regclass cast": "select 'sales.invoices'::regclass",
    "system column": "select ctid from sales.invoices",
    "copy": "copy sales.invoices to stdout",
    "explain": "explain analyze select 1",
    "do block": "do $$ begin perform 1; end $$",
    "set": "set statement_timeout = 0",
    "cross database": "select * from otherdb.sales.invoices",
    "empty": "",
}


@pytest.mark.parametrize("sql", list(HOSTILE.values()), ids=list(HOSTILE))
def test_hostile_sql_is_rejected(sql: str) -> None:
    assert check_allowlist(sql), f"admitted: {sql}"


def _ao_sql() -> list[tuple[str, str]]:
    found = []
    for path in sorted((REPO / "docs" / "evidence" / "raw" / "A").rglob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        found.append((path.relative_to(REPO).as_posix(), report["ao"]["answer"]["sql_code"]))
    return found


@pytest.mark.parametrize(("name", "sql"), _ao_sql(), ids=[n for n, _ in _ao_sql()])
def test_every_auto_ontology_answer_from_spike_a_is_admitted(name: str, sql: str) -> None:
    assert check_allowlist(sql) == [], name


def test_wrong_but_well_formed_sql_is_admitted() -> None:
    """Admission is structural: SUM(extendedprice) labelled 'excl. tax' passes.

    Semantic correctness needs a separate check (Spike A, A10).
    """
    sql = (
        "SELECT SUM(il.extendedprice) AS total_excl_tax FROM sales.invoicelines il "
        "JOIN sales.invoices i ON il.invoiceid = i.invoiceid "
        "WHERE i.invoicedate >= '2015-01-01' AND i.invoicedate < '2016-01-01'"
    )
    assert check_allowlist(sql) == []


ORIGINAL = (
    "SELECT i.invoiceid, SUM(il.extendedprice - il.taxamount) AS amount "
    "FROM sales.invoices i JOIN sales.invoicelines il ON il.invoiceid = i.invoiceid "
    "WHERE i.customerid = 437 AND i.invoicedate >= '2015-05-01' "
    "AND i.invoicedate < DATE '2015-06-01' AND il.quantity > 0 "
    "GROUP BY i.invoiceid ORDER BY i.invoiceid LIMIT 100"
)
FAITHFUL = (
    "SELECT i.invoiceid, SUM(il.extendedprice - il.taxamount) AS amount "
    "FROM sales.invoices i JOIN sales.invoicelines il ON il.invoiceid = i.invoiceid "
    "WHERE i.customerid = $1 AND i.invoicedate >= $2 "
    "AND i.invoicedate < $3::date AND il.quantity > 0 "
    "GROUP BY i.invoiceid ORDER BY i.invoiceid LIMIT 100"
)


def test_faithful_parameterisation_maps_placeholders_to_literals() -> None:
    mapping = check_literal_parameterisation(ORIGINAL, FAITHFUL)
    assert mapping.literals == {1: 437, 2: "2015-05-01", 3: "2015-06-01"}
    assert mapping.casts[3] == "date"


TAMPERED = {
    "changed measure": FAITHFUL.replace("il.extendedprice - il.taxamount", "il.extendedprice"),
    "dropped filter": FAITHFUL.replace(" AND il.quantity > 0", ""),
    "added filter": FAITHFUL.replace("il.quantity > 0", "il.quantity > 0 AND i.customerid > 0"),
    "changed operator": FAITHFUL.replace("i.invoicedate < $3", "i.invoicedate <= $3"),
    "changed join": FAITHFUL.replace("JOIN sales.invoicelines", "LEFT JOIN sales.invoicelines"),
    "changed grain": FAITHFUL.replace("GROUP BY i.invoiceid", "GROUP BY i.invoiceid, il.quantity"),
    "changed alias": FAITHFUL.replace("AS amount", "AS total"),
    "removed limit": FAITHFUL.replace(" LIMIT 100", ""),
    "param replaces column": FAITHFUL.replace("i.customerid = $1", "$1 = 437"),
    "one param two values": FAITHFUL.replace("i.invoicedate >= $2", "i.invoicedate >= $1"),
    "changed cast": FAITHFUL.replace("$3::date", "$3::timestamp"),
    "added cast": FAITHFUL.replace("i.invoicedate >= $2", "i.invoicedate >= $2::timestamp"),
    "dropped cast": FAITHFUL.replace("$3::date", "$3"),
    "placeholder gap": FAITHFUL.replace("$3", "$4"),
    "second statement": FAITHFUL + "; select 1",
}


@pytest.mark.parametrize("candidate", list(TAMPERED.values()), ids=list(TAMPERED))
def test_anything_but_literal_replacement_is_rejected(candidate: str) -> None:
    with pytest.raises(AdmissionError):
        check_literal_parameterisation(ORIGINAL, candidate)


def test_every_replaced_literal_is_reported() -> None:
    """Replacing *other* literals (LIMIT, a fixed filter) is structurally legal, so the
    mapping must expose them: the builder rejects placeholders the user did not ask for
    by comparing the mapping with the declared parameters."""
    candidate = FAITHFUL.replace("il.quantity > 0", "il.quantity > $4").replace(
        "LIMIT 100", "LIMIT $5"
    )
    mapping = check_literal_parameterisation(ORIGINAL, candidate)
    assert mapping.literals == {1: 437, 2: "2015-05-01", 3: "2015-06-01", 4: 0, 5: 100}


def test_original_must_be_fully_literal() -> None:
    with pytest.raises(AdmissionError, match="original_has_params"):
        check_literal_parameterisation(FAITHFUL, FAITHFUL)


def test_param_operators_and_boundary_names() -> None:
    sql = (
        "select 1 from sales.invoices i where i.invoicedate >= $1 and i.invoicedate < $2 "
        "and i.customerid between $3 and $4"
    )
    assert param_operators(sql) == {1: {">="}, 2: {"<"}, 3: {">="}, 4: {"<="}}
    assert check_boundary_names(sql, ["start_date", "end_date", "first_id", "last_id"]) == []
    wrong = check_boundary_names(sql, ["start_date", "last_date", "first_id", "end_id"])
    assert [v.code for v in wrong] == ["boundary_name", "boundary_name"]


def _definition(**overrides: object) -> QueryDefinition:
    data: dict[str, object] = {
        "id": "customer_invoices",
        "dataset_id": "wwi",
        "title": "t",
        "description": "d",
        "sql": FAITHFUL,
        "parameters": ["customer_id", "start_date", "end_date"],
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["customer_id", "start_date", "end_date"],
            "properties": {
                "customer_id": {"type": "integer", "minimum": 1},
                "start_date": {"type": "string", "format": "date"},
                "end_date": {"type": "string", "format": "date"},
            },
        },
        "output_schema": {"type": "object"},
        "provenance": {
            "ontology_question": "q",
            "original_sql": ORIGINAL,
            "original_parameters": {},
        },
    }
    data.update(overrides)
    return QueryDefinition.model_validate(data)


def test_definition_parameters_must_match_schema() -> None:
    with pytest.raises(ValueError, match="must equal input_schema"):
        _definition(parameters=["customer_id", "start_date"])


@pytest.mark.parametrize(
    "raw",
    [
        '{"customer_id": "437", "start_date": "2015-05-01", "end_date": "2015-06-01"}',
        '{"customer_id": 437.5, "start_date": "2015-05-01", "end_date": "2015-06-01"}',
        '{"customer_id": 0, "start_date": "2015-05-01", "end_date": "2015-06-01"}',
        '{"customer_id": 437, "start_date": "2015-05-01"}',
        '{"customer_id": 437, "start_date": "2015-05-01", "end_date": "2015-06-01", "sql": "x"}',
        '{"customer_id": 437, "start_date": "2015-05-01\' OR 1=1 --", "end_date": "2015-06-01"}',
        '{"customer_id": 437, "start_date": "05/01/2015", "end_date": "2015-06-01"}',
        '{"customer_id": true, "start_date": "2015-05-01", "end_date": "2015-06-01"}',
        "[437]",
        "not json",
    ],
)
def test_invalid_inputs_are_rejected(raw: str) -> None:
    with pytest.raises(InputError):
        validate_inputs(_definition(), raw)


def test_valid_inputs_come_back_in_placeholder_order() -> None:
    import datetime as dt

    values = validate_inputs(
        _definition(),
        '{"end_date": "2015-06-01", "customer_id": 437, "start_date": "2015-05-01"}',
    )
    assert values == (437, dt.date(2015, 5, 1), dt.date(2015, 6, 1))
