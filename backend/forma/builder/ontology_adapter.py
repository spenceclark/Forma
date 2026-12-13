"""Client for Auto Ontology's public REST API (build time only).

Uses the Next.js gateway (port 3000) with a fixed API token; never the
internal FastAPI port. Response models are deliberately permissive until Spike A
has captured real payloads: unknown fields are kept, and every raw SSE event is
preserved so provenance and evidence never depend on our parsing.
"""

import json
import time
from collections.abc import Iterator
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from forma.settings import Settings, get_settings

type JsonObject = dict[str, Any]


class OntologyError(RuntimeError):
    """Auto Ontology returned an error event or an unusable response."""


class Answer(BaseModel):
    model_config = ConfigDict(extra="allow")

    response: str | None = None
    sql_code: str | None = None
    sql_response_from_db: Any = None
    thoughts: Any = None


class QuestionResult(BaseModel):
    """Everything Auto Ontology said about one question, kept as provenance."""

    question: str
    target_db: str | None
    answer: Answer | None
    error: str | None
    sql_events: list[JsonObject] = Field(default_factory=list)
    raw_events: list[JsonObject] = Field(default_factory=list)
    elapsed_s: float
    status: Literal["answered", "error", "no_result"]


class AutoOntologyClient:
    def __init__(self, settings: Settings | None = None, timeout_s: float = 900.0) -> None:
        s = settings or get_settings()
        if s.ao_api_token is None or not s.ao_api_token.get_secret_value():
            raise OntologyError("AO_API_TOKEN is not set in .env")
        self._http = httpx.Client(
            base_url=s.ao_base_url,
            headers={"x-api-key": s.ao_api_token.get_secret_value()},
            timeout=httpx.Timeout(timeout_s, connect=10.0),
        )

    def __enter__(self) -> AutoOntologyClient:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    # --- discovery endpoints (plain JSON) ---------------------------------

    def get_json(self, path: str, params: dict[str, str] | None = None) -> JsonValue:
        response = self._http.get(path, params=params)
        response.raise_for_status()
        return response.json()

    def search_terms(self, query: str) -> JsonValue:
        return self.get_json("/api/terms", {"query": query})

    def check_answerable(self, question: str) -> JsonValue:
        response = self._http.post("/api/question-entity-coverage", json={"question": question})
        response.raise_for_status()
        return response.json()

    # --- ontology curation (catalog:edit) ----------------------------------

    def send_json(self, method: str, path: str, body: JsonObject) -> JsonValue:
        """POST/PUT/PATCH with a JSON body; raises with AO's detail on 4xx/5xx."""
        response = self._http.request(method, path, json=body)
        if response.is_error:
            msg = f"{method} {path} → {response.status_code}: {response.text[:500]}"
            raise httpx.HTTPStatusError(msg, request=response.request, response=response)
        return response.json()

    # --- question answering (SSE) ------------------------------------------

    def _events(self, body: JsonObject) -> Iterator[JsonObject]:
        with self._http.stream("POST", "/api/chat/completions", json=body) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line.removeprefix("data:").strip()
                if payload == "[DONE]":
                    return
                event: Any = json.loads(payload)
                if isinstance(event, dict):
                    yield event

    def ask(
        self, question: str, target_db: str | None = None, evidence: str | None = None
    ) -> QuestionResult:
        """Ask one question. `evidence` is AO's separate, authoritative context field."""
        body: JsonObject = {"question": question}
        if target_db is not None:
            body["target_db"] = target_db
        if evidence is not None:
            body["evidence"] = evidence
        started = time.perf_counter()
        raw: list[JsonObject] = []
        sql_events: list[JsonObject] = []
        answer: Answer | None = None
        error: str | None = None
        for event in self._events(body):
            raw.append(event)
            match event.get("type"):
                case "sql":
                    sql_events.append(event)
                case "result":
                    answer = Answer.model_validate(event.get("answer") or {})
                case "error":
                    error = str(event.get("message"))
                case _:
                    pass
        status: Literal["answered", "error", "no_result"] = (
            "error" if error else "answered" if answer else "no_result"
        )
        return QuestionResult(
            question=question,
            target_db=target_db,
            answer=answer,
            error=error,
            sql_events=sql_events,
            raw_events=raw,
            elapsed_s=round(time.perf_counter() - started, 2),
            status=status,
        )
