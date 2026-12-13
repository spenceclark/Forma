"""Serialise result rows exactly as a query's output contract declares them.

The contract is what the UI was generated against, so every value is converted to its
declared JSON type or the row is refused: never passed through as whatever the driver
returned. Used by admission (on every validation row) and by the runtime.

    date     date, or a datetime at midnight (date_trunc returns timestamptz) -> "YYYY-MM-DD"
    decimal  Decimal/int/float -> decimal string (never a float)
    integer  int, or an integral Decimal (EXTRACT returns numeric) -> int
    number   int/float/Decimal -> float
    string   str only
    boolean  bool only
    null     allowed for any column
"""

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, cast

from forma.queries.compare import Row

type JsonObject = dict[str, Any]


class ShapeError(ValueError):
    """Rows do not fit the declared output contract."""


def row_properties(output_schema: JsonObject) -> dict[str, JsonObject]:
    try:
        props = output_schema["properties"]["rows"]["items"]["properties"]
    except (KeyError, TypeError) as exc:
        raise ShapeError("output_schema has no rows.items.properties") from exc
    return cast("dict[str, JsonObject]", props)


def _convert(column: str, value: object, prop: JsonObject) -> object:
    if value is None:
        return None
    kind, fmt = prop.get("type"), prop.get("format")
    fail = ShapeError(f"{column}: {value!r} ({type(value).__name__}) is not {kind}/{fmt}")
    match kind, fmt:
        case "string", "date":
            if isinstance(value, dt.datetime):
                if value.timetz().replace(tzinfo=None) != dt.time():
                    raise fail
                return value.date().isoformat()
            if isinstance(value, dt.date):
                return value.isoformat()
            raise fail
        case "string", "decimal":
            if isinstance(value, bool) or not isinstance(value, Decimal | int | float):
                raise fail
            return str(value if isinstance(value, Decimal) else Decimal(str(value)))
        case "integer", _:
            if isinstance(value, bool):
                raise fail
            if isinstance(value, int):
                return value
            if isinstance(value, Decimal) and value == value.to_integral_value():
                return int(value)
            raise fail
        case "number", _:
            if isinstance(value, bool) or not isinstance(value, Decimal | int | float):
                raise fail
            return float(value)
        case "string", _:
            if not isinstance(value, str):
                raise fail
            return value
        case "boolean", _:
            if not isinstance(value, bool):
                raise fail
            return value
        case _:
            raise fail


def shape_rows(
    columns: Sequence[str], rows: Sequence[Row], output_schema: JsonObject
) -> list[JsonObject]:
    """Rows as JSON objects in the contract's types; raises ShapeError on any mismatch."""
    props = row_properties(output_schema)
    if len(set(columns)) != len(columns):
        raise ShapeError(f"duplicate result column names {list(columns)}")
    if list(columns) != list(props):
        raise ShapeError(f"result columns {list(columns)} != declared {list(props)}")
    return [
        {c: _convert(c, v, props[c]) for c, v in zip(columns, row, strict=True)} for row in rows
    ]
