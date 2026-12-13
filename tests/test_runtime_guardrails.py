"""Runtime guardrails against the real business database (skipped when it is down).

These run as `forma_runtime`, the role the runtime uses, and check that privileges,
not only session defaults, stop writes: each write is retried after the caller turns
the read-only default off.
"""

import json
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import errors

from forma.queries.admission import AdmissionError
from forma.queries.definition import InputError, QueryDefinition, QueryLimits
from forma.queries.executor import Executor
from forma.settings import get_settings


def _conninfo() -> str:
    s = get_settings()
    return s.wwi_conninfo("forma_runtime", s.wwi_runtime_password)


def _db_up() -> bool:
    try:
        with psycopg.connect(_conninfo(), connect_timeout=2):
            return True
    except psycopg.Error:
        return False


pytestmark = pytest.mark.skipif(not _db_up(), reason="business database not reachable")


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(_conninfo(), autocommit=True) as c:
        yield c


@pytest.fixture
def executor() -> Executor:
    return Executor(_conninfo())


# -- role privileges --------------------------------------------------------------------

WRITES = {
    "insert": "INSERT INTO sales.customercategories (customercategoryid, customercategoryname, "
    "lasteditedby, validfrom, validto) VALUES (999, 'x', 1, now(), now())",
    "update": "UPDATE sales.customers SET customername = customername WHERE customerid = 1",
    "delete": "DELETE FROM sales.invoicelines WHERE invoicelineid = -1",
    "truncate": "TRUNCATE sales.invoicelines",
    "create temp": "CREATE TEMP TABLE t (x int)",
    "create in public": "CREATE TABLE public.t (x int)",
    "create in sales": "CREATE TABLE sales.t (x int)",
    "create function": "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS 'select 1'",
}


@pytest.mark.parametrize("statement", list(WRITES.values()), ids=list(WRITES))
def test_writes_fail_on_privileges_even_with_read_only_turned_off(
    conn: psycopg.Connection, statement: str
) -> None:
    conn.execute("SET default_transaction_read_only = off")
    conn.execute("BEGIN READ WRITE")
    try:
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute(statement.encode())
    finally:
        conn.execute("ROLLBACK")


def test_excluded_columns_are_not_readable(conn: psycopg.Connection) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute("SELECT hashedpassword FROM application.people LIMIT 1")
    assert conn.execute("SELECT fullname FROM application.people LIMIT 1").fetchone()


def test_other_databases_are_not_reachable() -> None:
    s = get_settings()
    other = _conninfo().replace(f"dbname={s.wwi_db_name}", "dbname=postgres")
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        psycopg.connect(other, connect_timeout=2)


def test_role_timeout_is_not_a_hard_limit(conn: psycopg.Connection) -> None:
    """Documented: the role's 5 s default can be raised by the session itself.

    The guard is that only admitted, single SELECT statements reach the database
    (no SET, no set_config) and the executor sets the timeout per transaction.
    """
    conn.execute("SET statement_timeout = 0")
    row = conn.execute("SHOW statement_timeout").fetchone()
    assert row is not None
    assert row[0] == "0"


# -- executor ---------------------------------------------------------------------------


def test_executor_refuses_unadmitted_sql_before_reaching_the_database(
    executor: Executor,
) -> None:
    with pytest.raises(AdmissionError):
        executor.execute("SELECT pg_sleep(30)", None, QueryLimits())


def test_server_refuses_two_statements_on_the_extended_protocol(
    conn: psycopg.Connection,
) -> None:
    """Defence in depth if a second statement ever got past the parser."""
    with pytest.raises(errors.SyntaxError, match="multiple commands"), conn.cursor() as cur:
        cur.execute(b"SELECT 1; SELECT 2", (), prepare=True)


def test_timeout_cancels_a_slow_admitted_query(executor: Executor) -> None:
    slow = "SELECT count(*) FROM sales.invoicelines a CROSS JOIN sales.invoicelines b"
    with pytest.raises(errors.QueryCanceled):
        executor.execute(slow, None, QueryLimits(timeout_ms=300))


def test_row_cap_stops_reading_instead_of_transferring_everything(executor: Executor) -> None:
    """A 52-billion-row cross join: only a streaming read can return 7 rows in time."""
    huge = (
        "SELECT a.invoicelineid, b.invoicelineid "
        "FROM sales.invoicelines a CROSS JOIN sales.invoicelines b"
    )
    result = executor.execute(huge, None, QueryLimits(max_rows=7, timeout_ms=2_000))
    assert len(result.rows) == 7
    assert result.truncated


def test_row_cap_truncates_and_says_so(executor: Executor) -> None:
    result = executor.execute(
        "SELECT invoiceid FROM sales.invoices ORDER BY invoiceid", None, QueryLimits(max_rows=7)
    )
    assert len(result.rows) == 7
    assert result.truncated


def _name_lookup() -> QueryDefinition:
    return QueryDefinition.model_validate(
        {
            "id": "customers_by_name",
            "dataset_id": "wwi",
            "title": "Customers by name",
            "description": "d",
            "sql": "SELECT c.customerid, c.customername FROM sales.customers c "
            "WHERE c.customername = $1",
            "parameters": ["customer_name"],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "required": ["customer_name"],
                "properties": {"customer_name": {"type": "string", "maxLength": 100}},
            },
            "output_schema": {"type": "object"},
            "provenance": {
                "ontology_question": "q",
                "original_sql": "SELECT c.customerid, c.customername FROM sales.customers c "
                "WHERE c.customername = 'Tailspin Toys (Head Office)'",
                "original_parameters": {},
            },
        }
    )


@pytest.mark.parametrize(
    "value",
    [
        "' OR '1'='1",
        "x'; DROP TABLE sales.invoices; --",
        "Tailspin Toys (Head Office)' --",
        "$1",
        "%(x)s",
    ],
)
def test_string_values_are_bound_not_interpolated(executor: Executor, value: str) -> None:
    result = executor.run(_name_lookup(), json.dumps({"customer_name": value}))
    assert result.rows == []


def test_bound_string_still_finds_the_real_row(executor: Executor) -> None:
    result = executor.run(
        _name_lookup(), json.dumps({"customer_name": "Tailspin Toys (Head Office)"})
    )
    assert len(result.rows) == 1


def test_oversized_string_is_rejected_before_the_database(executor: Executor) -> None:
    with pytest.raises(InputError):
        executor.run(_name_lookup(), json.dumps({"customer_name": "x" * 101}))
