"""Controlled change to the disposable WWI fixture, made outside the app (Spike D).

Clones the largest 2015 invoice (with its lines and its customer transaction) to a new
invoice dated 2015-12-15 under fixed ids from 9_000_001, so every table a sales query
might read changes consistently. `revert` deletes exactly those rows.

Runs as the database owner role, never as `forma_runtime` and never through the app.

Usage (repo root):  uv run python scripts/fixture_change.py status|apply|revert
"""

import sys

import psycopg
from psycopg import sql

from forma.settings import get_settings

NEW_ID = 9_000_001
NEW_DATE = "2015-12-15"

STATUS = """
SELECT
  (SELECT sum(il.extendedprice - il.taxamount) FROM sales.invoicelines il
     JOIN sales.invoices i ON i.invoiceid = il.invoiceid
    WHERE i.invoicedate >= '2015-01-01' AND i.invoicedate < '2016-01-01') AS lines_ex_tax_2015,
  (SELECT sum(ct.amountexcludingtax) FROM sales.customertransactions ct
    WHERE ct.transactiondate >= '2015-01-01' AND ct.transactiondate < '2016-01-01')
    AS transactions_ex_tax_2015,
  (SELECT count(*) FROM sales.invoices WHERE invoiceid >= %(id)s) AS cloned_invoices
"""


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'sales' AND table_name = %s ORDER BY ordinal_position",
        (table,),
    ).fetchall()
    return [r[0] for r in rows]


def _clone(
    conn: psycopg.Connection,
    table: str,
    overrides: dict[str, sql.Composable],
    where: sql.Composable,
) -> int:
    cols = _columns(conn, table)
    select = [overrides.get(c, sql.Identifier(c)) for c in cols]
    query = sql.SQL("INSERT INTO sales.{t} ({cols}) SELECT {sel} FROM sales.{t} WHERE {w}").format(
        t=sql.Identifier(table),
        cols=sql.SQL(", ").join(map(sql.Identifier, cols)),
        sel=sql.SQL(", ").join(select),
        w=where,
    )
    return conn.execute(query).rowcount


def main(action: str) -> None:
    s = get_settings()
    with psycopg.connect(s.wwi_conninfo("postgres", s.wwi_db_admin_password)) as conn:
        if action == "apply":
            src = conn.execute(
                "SELECT i.invoiceid FROM sales.invoices i JOIN sales.invoicelines il "
                "ON il.invoiceid = i.invoiceid WHERE i.invoicedate >= '2015-01-01' "
                "AND i.invoicedate < '2016-01-01' GROUP BY i.invoiceid "
                "ORDER BY sum(il.extendedprice - il.taxamount) DESC, i.invoiceid LIMIT 1"
            ).fetchone()
            assert src is not None
            source = sql.Literal(src[0])
            new = sql.Literal(NEW_ID)
            day = sql.SQL("DATE {}").format(sql.Literal(NEW_DATE))
            n_inv = _clone(
                conn,
                "invoices",
                {"invoiceid": new, "invoicedate": day},
                sql.SQL("invoiceid = {}").format(source),
            )
            n_lines = _clone(
                conn,
                "invoicelines",
                {
                    "invoicelineid": sql.SQL(
                        "{} + row_number() OVER (ORDER BY invoicelineid) - 1"
                    ).format(new),
                    "invoiceid": new,
                },
                sql.SQL("invoiceid = {}").format(source),
            )
            n_tx = _clone(
                conn,
                "customertransactions",
                {"customertransactionid": new, "invoiceid": new, "transactiondate": day},
                sql.SQL("invoiceid = {}").format(source),
            )
            print(
                f"cloned invoice {src[0]} -> {NEW_ID} dated {NEW_DATE}: "
                f"{n_inv} invoice, {n_lines} lines, {n_tx} transaction"
            )
        elif action == "revert":
            n_tx = conn.execute(
                "DELETE FROM sales.customertransactions WHERE customertransactionid >= %s",
                (NEW_ID,),
            ).rowcount
            n_lines = conn.execute(
                "DELETE FROM sales.invoicelines WHERE invoiceid >= %s", (NEW_ID,)
            ).rowcount
            n_inv = conn.execute(
                "DELETE FROM sales.invoices WHERE invoiceid >= %s", (NEW_ID,)
            ).rowcount
            print(f"deleted {n_inv} invoice, {n_lines} lines, {n_tx} transaction")
        row = conn.execute(STATUS, {"id": NEW_ID}).fetchone()
        assert row is not None
        lines, transactions, cloned = row
        print(
            f"status: lines ex tax 2015 = {lines}, transactions ex tax 2015 = {transactions}, "
            f"cloned invoices = {cloned}"
        )


if __name__ == "__main__":
    if sys.argv[1:] not in (["status"], ["apply"], ["revert"]):
        raise SystemExit(__doc__)
    main(sys.argv[1])
