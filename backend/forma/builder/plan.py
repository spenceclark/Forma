"""Request → structured app plan: purpose, at most five data questions, controls.

The plan's questions go to Auto Ontology. They are written in business language with
concrete default values ("from 2015-01-01 up to but not including 2016-01-01") because
Auto Ontology turns concrete values into SQL literals, which the parameteriser later
replaces with controls. If a business definition is ambiguous the planner asks exactly
one clarifying question instead of guessing.
"""

import json
import time
from typing import Annotated, Literal

import anthropic
from pydantic import BaseModel, Field, model_validator

from forma.builder.telemetry import ModelCall, record_call

QUERY_ID = r"^[a-z][a-z0-9_]{0,63}$"


class PlannedQuery(BaseModel):
    query_id: Annotated[str, Field(pattern=QUERY_ID)]
    question: str
    controls: list[str]
    purpose: str
    selected_from: str | None


class AppPlan(BaseModel):
    status: Literal["ok", "needs_clarification"]
    title: str
    purpose: str
    queries: list[PlannedQuery]
    ambiguities: list[str]
    clarifying_question: str

    @model_validator(mode="after")
    def _limits(self) -> AppPlan:
        if self.status == "ok" and not 1 <= len(self.queries) <= 5:
            raise ValueError("a plan has 1 to 5 queries")
        ids = [q.query_id for q in self.queries]
        if len(set(ids)) != len(ids):
            raise ValueError(f"query ids must be unique: {ids}")
        return self


PLAN_PROMPT = """\
You plan a read-only business mini-app over a company database. You do not write SQL \
and you do not see the schema: a separate semantic engine answers each data question \
you write with SQL.

Produce:
- title and purpose for the app.
- queries: one to five data questions, the fewest that the requested screen needs. \
Each question must be answerable on its own by the engine and must:
  * be plain business language with no SQL, table or column names;
  * state every business definition the user gave, in the user's words;
  * use concrete default values, never placeholders: write a date range as "for \
<records> dated from YYYY-MM-DD up to but not including YYYY-MM-DD", naming the \
records and the date the user meant (start inclusive, end exclusive), and a monthly \
series as "for each calendar month, with the month's first day as a date";
  * ask for exactly the grain the component needs (a single total, one row per \
group, one row per month).
  * master-detail: when a query shows details of one item the user picks from another \
query's rows (a customer, a product), that other query must return the item's stable \
ID as well as its name, and the detail question must contain the placeholder \
{selected} exactly once where the concrete ID goes (for example "... for the customer \
with customer ID {selected} ..."). Set selected_from to the other query's query_id and \
list that query earlier, and include the selected item in its controls. Otherwise \
selected_from is null and no {selected} appears.
  query_id is a unique snake_case id; controls lists the user-adjustable inputs this \
query needs, in words (for example "date range"); purpose says which part of the \
screen it feeds.
- ambiguities: business terms whose definition you had to assume.
- If a business definition that changes the numbers is genuinely ambiguous and the \
request does not settle it, set status to "needs_clarification", ask exactly one \
question in clarifying_question, and leave queries empty. Otherwise status is "ok" and \
clarifying_question is "".
"""


def plan_app(
    client: anthropic.Anthropic,
    model: str,
    request: str,
    clarification: str | None = None,
) -> tuple[AppPlan, ModelCall]:
    content: dict[str, str] = {"request": request}
    if clarification:
        content["answer_to_your_clarifying_question"] = clarification
    started = time.perf_counter()
    response = client.beta.messages.parse(
        model=model,
        max_tokens=16_000,
        system=PLAN_PROMPT,
        messages=[{"role": "user", "content": json.dumps(content, indent=1)}],
        output_format=AppPlan,
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    call = record_call("plan", response, started)
    if response.parsed_output is None:
        raise RuntimeError(f"planner returned no plan (stop_reason={response.stop_reason})")
    return response.parsed_output, call
