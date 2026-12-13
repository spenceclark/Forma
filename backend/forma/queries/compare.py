"""Result comparison: rows as multisets, with values normalised for type noise.

Two comparisons:
- `same_result`: strict. Same column count and order, same multiset of rows, values
  equal exactly (numbers compared as Decimals). Used for original-vs-parameterised.
- `matches_reference`: lenient on shape. Every injective projection of the actual
  columns is tried against the reference; numbers may be compared rounded to 2 dp.
  Used to check a candidate against an evaluation reference.
"""

import datetime as dt
import itertools
from collections import Counter
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

type Row = tuple[object, ...]


def normalise(value: object, rounded: bool = False) -> object:
    match value:
        case bool():
            return value
        case int() | Decimal() | float():
            d = Decimal(str(value))
            return d.quantize(Decimal("0.01"), ROUND_HALF_UP) if rounded else d.normalize()
        case dt.datetime():
            return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
        case dt.date():
            return value.isoformat()
        case _:
            return value


def _bag(rows: Sequence[Row], cols: tuple[int, ...], rounded: bool) -> Counter[Row]:
    return Counter(tuple(normalise(r[c], rounded) for c in cols) for r in rows)


def same_result(a: Sequence[Row], b: Sequence[Row]) -> bool:
    if len(a) != len(b):
        return False
    if not a:
        return True
    if len(a[0]) != len(b[0]):
        return False
    cols = tuple(range(len(a[0])))
    return _bag(a, cols, rounded=False) == _bag(b, cols, rounded=False)


def matches_reference(actual: Sequence[Row], expected: Sequence[Row], rounded: bool = True) -> bool:
    if not expected:
        return not actual
    if len(actual) != len(expected):
        return False
    width_e = len(expected[0])
    width_a = len(actual[0]) if actual else 0
    target = _bag(expected, tuple(range(width_e)), rounded)
    return any(
        _bag(actual, perm, rounded) == target
        for perm in itertools.permutations(range(width_a), width_e)
    )


# --------------------------------------------------------------------------------------
# Agreement across repeated asks
# --------------------------------------------------------------------------------------


def value_signature(rows: Sequence[Row]) -> Counter[tuple[str, ...]]:
    """Rows as multisets of rounded values: column order and labels are ignored.

    Two answers to the same question agree when they return the same values, even if
    one aliases a column differently or orders columns differently.
    """
    return Counter(tuple(sorted(str(normalise(v, rounded=True)) for v in row)) for row in rows)


def majority(results: Sequence[Sequence[Row] | None], min_votes: int) -> int | None:
    """Index of a result that at least `min_votes` results agree with, else None.

    `None` entries (no SQL, refused or failed SQL) count as votes for nothing.
    Ties between two groups of equal size return None.
    """
    groups: list[tuple[Counter[tuple[str, ...]], list[int]]] = []
    for i, rows in enumerate(results):
        if rows is None:
            continue
        sig = value_signature(rows)
        for existing, members in groups:
            if existing == sig:
                members.append(i)
                break
        else:
            groups.append((sig, [i]))
    sizes = sorted((len(m) for _, m in groups), reverse=True)
    if not sizes or sizes[0] < min_votes or (len(sizes) > 1 and sizes[0] == sizes[1]):
        return None
    return next(m[0] for _, m in groups if len(m) == sizes[0])


def agreement(results: Sequence[Sequence[Row] | None]) -> list[int | None]:
    """For each result, how many results (itself included) share its values; None if no vote."""
    sigs = [value_signature(rows) if rows is not None else None for rows in results]
    return [None if s is None else sum(s == other for other in sigs) for s in sigs]
