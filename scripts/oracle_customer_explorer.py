"""Check the saved customer explorer against independent SQL (admin role, own queries).

Runs each of the app's three queries through the runtime API and compares every row
with a reference query written by hand, for several date ranges and customers.

Usage (repo root, runtime on :8101 or FORMA_RUNTIME_URL):
  uv run python scripts/oracle_customer_explorer.py <app_id>
"""

import json
import os
import sys
import urllib.request
from decimal import Decimal
from typing import Any, LiteralString

import psycopg

from forma.settings import get_settings

BASE = os.environ.get("FORMA_RUNTIME_URL", "http://127.0.0.1:8101")
RANGES = [("2015-01-01", "2016-01-01"), ("2016-01-01", "2016-04-01"), ("2013-06-01", "2013-07-01")]

TOP: LiteralString = """select i.customerid, c.customername, sum(il.extendedprice - il.taxamount)
  from sales.invoices i join sales.invoicelines il on il.invoiceid = i.invoiceid
  join sales.customers c on c.customerid = i.customerid
  where i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by 1, 2 order by 3 desc, 1 limit 20"""
MONTHLY: LiteralString = """select date_trunc('month', i.invoicedate)::date,
  sum(il.extendedprice - il.taxamount)
  from sales.invoices i join sales.invoicelines il on il.invoiceid = i.invoiceid
  where i.customerid = %(c)s and i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by 1 order by 1"""
INVOICES: LiteralString = """select i.invoiceid, i.invoicedate, sum(il.extendedprice - il.taxamount)
  from sales.invoices i join sales.invoicelines il on il.invoiceid = i.invoiceid
  where i.customerid = %(c)s and i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by 1, 2 order by 2, 1"""
DETAIL: tuple[tuple[str, LiteralString], ...] = (
    ("customer_monthly_sales", MONTHLY),
    ("customer_invoices", INVOICES),
)


def run(app: str, query: str, params: dict[str, Any]) -> list[tuple[str, ...]]:
    req = urllib.request.Request(
        f"{BASE}/api/apps/{app}/queries/{query}/run",
        data=json.dumps({"params": params}).encode(),
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(req) as res:
        body = json.load(res)
    assert body["truncated"] is False
    return [tuple(str(v) for v in row.values()) for row in body["rows"]]


def norm(rows: list[tuple[Any, ...]]) -> list[tuple[str, ...]]:
    return [
        tuple(str(v.quantize(Decimal("0.01")) if isinstance(v, Decimal) else v) for v in r)
        for r in rows
    ]


def main(app: str) -> None:
    s = get_settings()
    checks = failures = 0
    with psycopg.connect(s.wwi_conninfo("postgres", s.wwi_db_admin_password)) as db:
        for start, end in RANGES:
            p = {"s": start, "e": end}
            ref_top = norm(db.execute(TOP, p).fetchall())
            app_top = run(app, "top_customers", {"start_date": start, "end_date": end})
            ids_equal = [r[0] for r in app_top] == [r[0] for r in ref_top]
            checks += 1
            failures += app_top != ref_top
            print(
                f"{start}..{end} top_customers: {len(app_top)} rows, "
                f"{'equal' if app_top == ref_top else 'DIFFERENT'} (ids in order {ids_equal})"
            )
            picks = [ref_top[0][0], ref_top[-1][0]] if ref_top else []
            for cid in picks:
                for qid, sql in DETAIL:
                    ref = norm(db.execute(sql, {**p, "c": int(cid)}).fetchall())
                    got = run(
                        app, qid, {"customer_id": int(cid), "start_date": start, "end_date": end}
                    )
                    checks += 1
                    failures += got != ref
                    print(
                        f"   customer {cid} {qid}: {len(got)} rows, "
                        f"{'equal' if got == ref else 'DIFFERENT'}"
                    )
    print(f"{checks - failures}/{checks} result sets equal to the reference")


if __name__ == "__main__":
    main(sys.argv[1])
