"""Query definitions: the app-owned, validated contract for one read-only query.

SQL is stored with Postgres positional placeholders ($1, $2, ...) and an ordered
list of parameter names: `$i` binds `parameters[i - 1]`. This is the exact text
that is parsed, validated and executed (psycopg RawCursor, extended protocol),
so nothing is translated between checking and running.

Date ranges use one convention everywhere: half-open, `start_date <= d < end_date`.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, cast

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    create_model,
    model_validator,
)

type JsonObject = dict[str, Any]

QUERY_ID_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
PARAM_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class UnsupportedSchemaError(ValueError):
    """The JSON Schema uses a construct the runtime does not support."""


class QueryLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_rows: Annotated[int, Field(ge=1, le=10_000)] = 500
    timeout_ms: Annotated[int, Field(ge=100, le=30_000)] = 5_000


class QueryProvenance(BaseModel):
    """Where the query came from; kept with the bundle for inspection, never executed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ontology_question: str
    original_sql: str
    original_parameters: dict[str, str | int | float | bool | None]
    target_db: str | None = None
    validation_evidence_id: str | None = None


class QueryDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(pattern=QUERY_ID_PATTERN)]
    dataset_id: str
    title: str
    description: str
    sql: str
    parameters: list[Annotated[str, Field(pattern=PARAM_NAME_PATTERN)]]
    input_schema: JsonObject
    output_schema: JsonObject
    defaults: JsonObject = Field(default_factory=dict)
    limits: QueryLimits = Field(default_factory=QueryLimits)
    assumptions: list[str] = Field(default_factory=list)
    provenance: QueryProvenance

    @model_validator(mode="after")
    def _parameters_match_schema(self) -> QueryDefinition:
        props = self.input_schema.get("properties", {})
        if len(set(self.parameters)) != len(self.parameters):
            raise ValueError("parameters must be unique")
        if set(self.parameters) != set(props):
            raise ValueError(
                f"parameters {sorted(self.parameters)} must equal input_schema properties "
                f"{sorted(props)}"
            )
        return self

    def contract(self) -> JsonObject:
        """What the browser sees: id, description and schemas. Never the SQL."""
        return {
            "query_id": self.id,
            "title": self.title,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
        }


# --------------------------------------------------------------------------------------
# Input validation: a strict Pydantic model built from a closed JSON Schema object
# --------------------------------------------------------------------------------------


def _annotation(prop: object) -> object:
    if not isinstance(prop, dict):
        raise UnsupportedSchemaError("property schema must be an object")
    p = cast("JsonObject", prop)
    kind, fmt = p.get("type"), p.get("format")
    lo, hi = p.get("minimum"), p.get("maximum")
    enum = p.get("enum")
    match kind, fmt:
        case "string", "date":
            lo_d = date.fromisoformat(p["formatMinimum"]) if "formatMinimum" in p else None
            hi_d = date.fromisoformat(p["formatMaximum"]) if "formatMaximum" in p else None
            return Annotated[date, Field(ge=lo_d, le=hi_d)]
        case "string", "decimal":
            return Annotated[Decimal, Field(ge=lo, le=hi)]
        case "string", None if isinstance(enum, list):
            choices = frozenset(str(v) for v in cast("list[object]", enum))

            def _one_of(value: str) -> str:
                if value not in choices:
                    raise ValueError(f"must be one of {sorted(choices)}")
                return value

            return Annotated[str, AfterValidator(_one_of)]
        case "string", None:
            return Annotated[str, Field(max_length=int(p.get("maxLength", 200)))]
        case "integer", None:
            return Annotated[int, Field(ge=lo, le=hi)]
        case "number", None:
            return Annotated[float, Field(ge=lo, le=hi)]
        case "boolean", None:
            return bool
        case _:
            raise UnsupportedSchemaError(f"unsupported type/format {kind!r}/{fmt!r}")


def input_model(name: str, input_schema: JsonObject) -> type[BaseModel]:
    """Strict model: declared types only, required enforced, no extra fields.

    Validate with `model_validate_json` (or `validate_inputs`) so ISO date strings
    are accepted while JSON numbers are never coerced to strings or vice versa.
    """
    closed = input_schema.get("additionalProperties") is False
    if input_schema.get("type") != "object" or not closed:
        raise UnsupportedSchemaError("input_schema must be a closed object")
    props = input_schema.get("properties")
    required = input_schema.get("required", [])
    if not isinstance(props, dict) or not isinstance(required, list):
        raise UnsupportedSchemaError("input_schema needs properties and required")
    fields: dict[str, tuple[object, object]] = {}
    for key, prop in cast("JsonObject", props).items():
        annotation = _annotation(prop)
        fields[key] = (annotation, ...) if key in required else (annotation | None, None)  # pyright: ignore[reportOperatorIssue]
    return create_model(
        f"{name}_input",
        __config__=ConfigDict(extra="forbid", strict=True),
        **cast("dict[str, Any]", fields),
    )


class InputError(ValueError):
    def __init__(self, errors: list[JsonObject]) -> None:
        super().__init__("invalid query inputs")
        self.errors = errors


def validate_inputs(definition: QueryDefinition, raw_json: str | bytes) -> tuple[object, ...]:
    """Validate browser JSON against the definition and return values in `$n` order."""
    model = input_model(definition.id, definition.input_schema)
    try:
        parsed = model.model_validate_json(raw_json)
    except ValidationError as exc:
        raise InputError(
            [{"loc": list(e["loc"]), "type": e["type"], "msg": e["msg"]} for e in exc.errors()]
        ) from exc
    return tuple(getattr(parsed, name) for name in definition.parameters)
