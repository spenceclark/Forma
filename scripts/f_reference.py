"""Phase F reference results: hand-written SQL, run as the database owner.

Frozen with docs/evidence/F-criteria.md before the first trial. Each reference returns
rows of canonical strings: amounts at 2 decimal places, months as YYYY-MM, dates as
YYYY-MM-DD.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal, LiteralString

import psycopg

from forma.settings import get_settings

type Kind = Literal["money", "month", "date", "text", "int"]

AMOUNT: LiteralString = "sum(il.extendedprice - il.taxamount)"
LINES: LiteralString = """from sales.invoices i
  join sales.invoicelines il on il.invoiceid = i.invoiceid
  where i.invoicedate >= %(s)s and i.invoicedate < %(e)s"""


@dataclass(frozen=True)
class Reference:
    app: int
    name: str
    kinds: tuple[Kind, ...]
    ordered: bool
    sql: LiteralString
    needs_customer: bool = False


REFERENCES = [
    Reference(1, "total", ("money",), False, f"select {AMOUNT} {LINES}"),
    Reference(
        1,
        "monthly",
        ("month", "money"),
        False,
        f"select date_trunc('month', i.invoicedate)::date, {AMOUNT} {LINES} group by 1",
    ),
    Reference(
        1,
        "by_stock_group",
        ("text", "money"),
        False,
        f"""select sg.stockgroupname, {AMOUNT}
  from sales.invoices i
  join sales.invoicelines il on il.invoiceid = i.invoiceid
  join warehouse.stockitemstockgroups sisg on sisg.stockitemid = il.stockitemid
  join warehouse.stockgroups sg on sg.stockgroupid = sisg.stockgroupid
  where i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by 1""",
    ),
    Reference(
        2,
        "top_customers",
        ("text", "money"),
        True,
        f"""select c.customername, {AMOUNT}
  from sales.invoices i
  join sales.invoicelines il on il.invoiceid = i.invoiceid
  join sales.customers c on c.customerid = i.customerid
  where i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by c.customerid, c.customername order by 2 desc, c.customerid limit 20""",
    ),
    Reference(
        2,
        "customer_monthly",
        ("month", "money"),
        False,
        f"""select date_trunc('month', i.invoicedate)::date, {AMOUNT} {LINES}
  and i.customerid = %(c)s group by 1""",
        needs_customer=True,
    ),
    Reference(
        2,
        "customer_invoices",
        ("date", "money"),
        False,
        f"""select i.invoicedate, {AMOUNT} {LINES}
  and i.customerid = %(c)s group by i.invoiceid, i.invoicedate""",
        needs_customer=True,
    ),
]

RANGES = [("2015-01-01", "2016-01-01"), ("2016-01-01", "2016-04-01"), ("2013-06-01", "2013-07-01")]

TOP_IDS: LiteralString = f"""select i.customerid
  from sales.invoices i
  join sales.invoicelines il on il.invoiceid = i.invoiceid
  where i.invoicedate >= %(s)s and i.invoicedate < %(e)s
  group by i.customerid order by {AMOUNT} desc, i.customerid limit 20"""


def canon(kind: Kind, value: object) -> str | None:
    """A value as the comparison sees it; None when it cannot be of this kind."""
    if value is None:
        return "NULL"
    match kind:
        case "money":
            try:
                return str(Decimal(str(value)).quantize(Decimal("0.01")))
            except ArithmeticError:
                return None
        case "month":
            text = value.isoformat() if isinstance(value, date) else str(value)
            if len(text) >= 10 and text[7] == "-" and text[8:10] == "01":
                return text[:7]
            return text if len(text) == 7 and text[4] == "-" else None
        case "date":
            text = value.isoformat() if isinstance(value, date) else str(value)
            return text[:10] if len(text) >= 10 and text[4] == "-" else None
        case "int":
            return str(value) if isinstance(value, int) or str(value).isdigit() else None
        case "text":
            return str(value)


def connect() -> psycopg.Connection[tuple[Any, ...]]:
    s = get_settings()
    return psycopg.connect(s.wwi_conninfo("postgres", s.wwi_db_admin_password))


def top_ids(db: psycopg.Connection[tuple[Any, ...]], start: str, end: str) -> list[int]:
    return [r[0] for r in db.execute(TOP_IDS, {"s": start, "e": end}).fetchall()]


def reference_rows(
    db: psycopg.Connection[tuple[Any, ...]], ref: Reference, params: dict[str, Any]
) -> list[tuple[str, ...]]:
    rows = db.execute(ref.sql, params).fetchall()
    out: list[tuple[str, ...]] = []
    for row in rows:
        values = tuple(canon(k, v) for k, v in zip(ref.kinds, row, strict=True))
        assert all(v is not None for v in values), (ref.name, row)
        out.append(tuple(v for v in values if v is not None))
    return out


def parameter_sets(db: psycopg.Connection[tuple[Any, ...]], app: int) -> list[dict[str, Any]]:
    """{s, e} for app 1; {s, e, c} for app 2 (first and twentieth customer of each range)."""
    sets: list[dict[str, Any]] = []
    for start, end in RANGES:
        if app == 1:
            sets.append({"s": start, "e": end})
        else:
            ids = top_ids(db, start, end)
            sets.extend({"s": start, "e": end, "c": c} for c in (ids[0], ids[-1]))
    return sets
