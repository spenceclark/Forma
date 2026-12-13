"""Static admission checks for read-only SQL, using Postgres's own grammar (pglast).

Three checks, all on the parse tree of the exact text that will be executed:

1. `parse_single_select`: exactly one statement, and it is a SELECT.
2. `check_allowlist`: every node in the whole tree is an approved construct.
   Write CTEs, SELECT INTO, locking clauses, functions in FROM, unapproved
   functions or casts, and relations outside the approved schemas are rejected.
   Anything not explicitly allowed is rejected.
3. `check_literal_parameterisation`: the candidate equals the original except
   that some literals became `$n` placeholders. Returns `$n` → original literal.
   Joins, grain, measures and filters cannot change through this path.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, cast

import pglast
from pglast.parser import ParseError

type Node = dict[str, Any]
type Literal = str | int | float | bool | None

APPROVED_SCHEMAS = frozenset({"application", "purchasing", "sales", "warehouse", "website"})

ALLOWED_FUNCTIONS = frozenset(
    {
        # aggregates
        "sum", "avg", "min", "max", "count",
        # windows
        "row_number", "rank", "dense_rank", "lag", "lead",
        # numeric
        "round", "trunc", "abs", "floor", "ceil", "ceiling",
        # conditional
        "coalesce", "nullif", "greatest", "least",
        # dates
        "date_trunc", "date_part", "extract", "make_date", "to_char",
        # text
        "lower", "upper", "trim", "length", "concat",
    }
)  # fmt: skip

ALLOWED_TYPES = frozenset(
    {
        "date", "int2", "int4", "int8", "integer", "int", "bigint", "smallint",
        "numeric", "decimal", "float8", "float4", "text", "varchar", "bool",
        "timestamp", "interval",
    }
)  # fmt: skip

ALLOWED_NODES = frozenset(
    {
        "SelectStmt", "ResTarget", "ColumnRef", "String", "A_Star", "A_Const",
        "Integer", "Float", "Boolean", "A_Expr", "BoolExpr", "NullTest",
        "BooleanTest", "FuncCall", "TypeCast", "TypeName", "JoinExpr", "RangeVar",
        "Alias", "SortBy", "WithClause", "CommonTableExpr", "SubLink",
        "RangeSubselect", "CaseExpr", "CaseWhen", "CoalesceExpr", "MinMaxExpr",
        "WindowDef", "ParamRef", "GroupingSet",
    }
)  # fmt: skip


class AdmissionError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass
class Violation:
    code: str
    message: str


@dataclass
class ParameterMapping:
    """Result of the literal-parameterisation check: `$n` → the literal it replaced."""

    literals: dict[int, Literal] = field(default_factory=dict)
    casts: dict[int, str | None] = field(default_factory=dict)


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------


def _strip(node: object) -> object:
    """Serialisable tree without source locations, so equal SQL compares equal."""
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in cast("Node", node).items() if k != "location"}
    if isinstance(node, list | tuple):
        return [_strip(v) for v in cast("list[object]", node)]
    return node


def parse_single_select(sql: str) -> Node:
    try:
        statements = pglast.parse_sql(sql)
    except ParseError as exc:
        raise AdmissionError("parse_error", str(exc)) from exc
    if len(statements) != 1:
        raise AdmissionError("statement_count", f"expected 1 statement, got {len(statements)}")
    stmt = statements[0].stmt
    if stmt is None:
        raise AdmissionError("empty_statement", "no statement")
    tree = cast("Node", _strip(stmt(skip_none=True)))
    if tree.get("@") != "SelectStmt":
        raise AdmissionError("not_select", f"statement is {tree.get('@')}")
    return tree


# --------------------------------------------------------------------------------------
# Allowlist
# --------------------------------------------------------------------------------------


def _walk(node: object) -> Iterator[Node]:
    if isinstance(node, dict):
        n = cast("Node", node)
        if "@" in n:
            yield n
        for value in n.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in cast("list[object]", node):
            yield from _walk(value)


def _names(items: object) -> list[str]:
    out: list[str] = []
    for item in cast("list[Node]", items or []):
        if item.get("@") == "String":
            out.append(str(item.get("sval", "")).lower())
    return out


def _cte_names(tree: Node) -> set[str]:
    return {
        str(n.get("ctename", "")).lower() for n in _walk(tree) if n.get("@") == "CommonTableExpr"
    }


def check_allowlist(sql: str) -> list[Violation]:
    """All violations in the statement; an empty list means it may be executed."""
    try:
        tree = parse_single_select(sql)
    except AdmissionError as exc:
        return [Violation(exc.code, str(exc))]
    ctes = _cte_names(tree)
    out: list[Violation] = []
    for n in _walk(tree):
        tag = str(n["@"])
        if tag not in ALLOWED_NODES:
            out.append(Violation("node_not_allowed", f"{tag} is not an approved construct"))
            continue
        match tag:
            case "SelectStmt":
                if n.get("intoClause"):
                    out.append(Violation("select_into", "SELECT INTO creates a table"))
                if n.get("lockingClause"):
                    out.append(Violation("locking_clause", "FOR UPDATE/SHARE takes row locks"))
            case "WithClause" if n.get("recursive"):
                out.append(Violation("recursive_cte", "recursive CTEs are not allowed"))
            case "CommonTableExpr":
                inner = cast("Node", n.get("ctequery", {}))
                if inner.get("@") != "SelectStmt":
                    out.append(
                        Violation("write_cte", f"CTE {n.get('ctename')} is {inner.get('@')}")
                    )
            case "RangeVar":
                schema = str(n.get("schemaname", "")).lower()
                rel = str(n.get("relname", "")).lower()
                if n.get("catalogname"):
                    out.append(Violation("cross_database", "database-qualified names"))
                if schema and schema not in APPROVED_SCHEMAS:
                    out.append(Violation("schema_not_approved", f"{schema}.{rel}"))
                if not schema and rel not in ctes:
                    out.append(Violation("unqualified_relation", f"{rel} must be schema-qualified"))
            case "FuncCall":
                parts = _names(n.get("funcname"))
                name = parts[-1] if parts else ""
                qualifier = parts[:-1]
                if qualifier not in ([], ["pg_catalog"]):
                    out.append(Violation("function_schema", ".".join(parts)))
                if name not in ALLOWED_FUNCTIONS:
                    out.append(Violation("function_not_allowed", name))
                if n.get("agg_distinct") and name not in {"count", "sum", "avg"}:
                    out.append(Violation("distinct_aggregate", name))
            case "TypeName":
                parts = _names(n.get("names"))
                if not parts or parts[-1] not in ALLOWED_TYPES:
                    out.append(Violation("type_not_allowed", ".".join(parts) or "?"))
            case "ColumnRef":
                for part in _names(n.get("fields")):
                    if part.startswith("pg_") or part in {"xmin", "xmax", "ctid", "oid"}:
                        out.append(Violation("system_column", part))
            case _:
                pass
    return out


# --------------------------------------------------------------------------------------
# Literal → parameter equivalence
# --------------------------------------------------------------------------------------


def _const_value(node: Node) -> Literal:
    if node.get("isnull"):
        return None
    val = cast("Node", node.get("val", {}))
    match val.get("@"):
        case "Integer":
            return int(val.get("ival", 0))
        case "Float":
            return float(str(val.get("fval")))
        case "String":
            return str(val.get("sval", ""))
        case "Boolean":
            return bool(val.get("boolval", False))
        case other:
            raise AdmissionError("unknown_const", f"unrecognised constant {other}")


def _type_name(node: Node) -> str | None:
    parts = _names(cast("Node", node.get("typeName", {})).get("names"))
    return parts[-1] if parts else None


class _Mismatch(Exception):
    def __init__(self, path: str, detail: str) -> None:
        super().__init__(f"{path}: {detail}")


def _match(original: object, candidate: object, path: str, mapping: ParameterMapping) -> None:
    if isinstance(candidate, dict) and cast("Node", candidate).get("@") in {"ParamRef", "TypeCast"}:
        cand = cast("Node", candidate)
        param, cast_to = None, None
        if cand["@"] == "ParamRef":
            param = cand
        elif cast("Node", cand.get("arg", {})).get("@") == "ParamRef":
            param, cast_to = cast("Node", cand["arg"]), _type_name(cand)
        if param is not None:
            _bind(original, int(param.get("number", 0)), cast_to, path, mapping)
            return
    if type(original) is not type(candidate):
        raise _Mismatch(path, f"{type(original).__name__} vs {type(candidate).__name__}")
    if isinstance(original, dict):
        o, c = cast("Node", original), cast("Node", candidate)
        if o.keys() != c.keys():
            raise _Mismatch(path, f"keys {sorted(o)} vs {sorted(c)}")
        for key in o:
            _match(o[key], c[key], f"{path}.{key}", mapping)
    elif isinstance(original, list):
        o_list, c_list = cast("list[object]", original), cast("list[object]", candidate)
        if len(o_list) != len(c_list):
            raise _Mismatch(path, f"{len(o_list)} vs {len(c_list)} items")
        for i, (a, b) in enumerate(zip(o_list, c_list, strict=True)):
            _match(a, b, f"{path}[{i}]", mapping)
    elif original != candidate:
        raise _Mismatch(path, f"{original!r} vs {candidate!r}")


def _bind(
    original: object, number: int, cast_to: str | None, path: str, mapping: ParameterMapping
) -> None:
    if not isinstance(original, dict):
        raise _Mismatch(path, "placeholder does not replace a literal")
    o = cast("Node", original)
    original_cast: str | None = None
    if o.get("@") == "TypeCast" and cast("Node", o.get("arg", {})).get("@") == "A_Const":
        original_cast, o = _type_name(o), cast("Node", o["arg"])
    if o.get("@") != "A_Const":
        raise _Mismatch(path, f"${number} replaces {o.get('@')}, not a literal")
    if cast_to != original_cast:
        # Adding, dropping or changing a cast changes how Postgres types the value.
        raise _Mismatch(path, f"${number} cast {cast_to} differs from original {original_cast}")
    value = _const_value(o)
    if number in mapping.literals and mapping.literals[number] != value:
        raise _Mismatch(path, f"${number} replaces both {mapping.literals[number]!r} and {value!r}")
    mapping.literals[number] = value
    mapping.casts[number] = cast_to or original_cast


def check_literal_parameterisation(original_sql: str, candidate_sql: str) -> ParameterMapping:
    """Raise AdmissionError unless candidate == original with literals → `$n`."""
    original = parse_single_select(original_sql)
    candidate = parse_single_select(candidate_sql)
    if any(n.get("@") == "ParamRef" for n in _walk(original)):
        raise AdmissionError("original_has_params", "original SQL must be fully literal")
    mapping = ParameterMapping()
    try:
        _match(original, candidate, "$", mapping)
    except _Mismatch as exc:
        raise AdmissionError("not_literal_parameterisation", str(exc)) from exc
    numbers = sorted(mapping.literals)
    if numbers != list(range(1, len(numbers) + 1)):
        raise AdmissionError("placeholder_gaps", f"placeholders must be $1..$n, got {numbers}")
    return mapping


# --------------------------------------------------------------------------------------
# How each placeholder is used: the comparison operators around `$n`
# --------------------------------------------------------------------------------------

_FLIP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "=": "=", "<>": "<>", "!=": "!="}


def _param_node(node: object) -> Node | None:
    """The ParamRef in `$n` or `$n::type`, else None."""
    if not isinstance(node, dict):
        return None
    n = cast("Node", node)
    if n.get("@") == "TypeCast":
        n = cast("Node", n.get("arg", {}))
    return n if n.get("@") == "ParamRef" else None


def param_operators(sql: str) -> dict[int, set[str]]:
    """For each `$n`, the operators it is compared with, written as `column <op> $n`.

    BETWEEN contributes `>=` for its lower bound and `<=` for its upper bound.
    Any other use (inside a function call, in the select list) is reported as `other`.
    """
    tree = parse_single_select(sql)
    seen: dict[int, set[str]] = {}
    placed: set[int] = set()

    def record(node: object, op: str) -> None:
        param = _param_node(node)
        if param is not None:
            seen.setdefault(int(param.get("number", 0)), set()).add(op)
            placed.add(id(param))

    for n in _walk(tree):
        if n.get("@") != "A_Expr":
            continue
        kind = cast("Node", n.get("kind", {})).get("name")
        ops = _names(n.get("name"))
        op = ops[0] if ops else "?"
        if kind == "AEXPR_OP":
            record(n.get("rexpr"), op)
            record(n.get("lexpr"), _FLIP.get(op, op))
        elif kind in {"AEXPR_BETWEEN", "AEXPR_NOT_BETWEEN"}:
            prefix = "" if kind == "AEXPR_BETWEEN" else "not "
            bounds = cast("list[object]", n.get("rexpr", []))
            for bound, bound_op in zip(bounds, (">=", "<="), strict=False):
                record(bound, prefix + bound_op)
    for n in _walk(tree):
        if n.get("@") == "ParamRef" and id(n) not in placed:
            seen.setdefault(int(n.get("number", 0)), set()).add("other")
    return seen


BOUNDARY_RULES: dict[str, frozenset[str]] = {
    "start_": frozenset({">="}),
    "first_": frozenset({">="}),
    "end_": frozenset({"<"}),
    "last_": frozenset({"<="}),
}


def check_boundary_names(sql: str, names: list[str]) -> list[Violation]:
    """Names promise semantics: `end_*` is exclusive (<), `last_*` inclusive (<=)."""
    ops = param_operators(sql)
    out: list[Violation] = []
    for i, name in enumerate(names, start=1):
        for prefix, allowed in BOUNDARY_RULES.items():
            if name.startswith(prefix) and not ops.get(i, set()) <= allowed:
                out.append(
                    Violation(
                        "boundary_name",
                        f"${i} {name!r} is used with {sorted(ops.get(i, set()))}; "
                        f"a {prefix}* parameter must use {sorted(allowed)}",
                    )
                )
    return out
