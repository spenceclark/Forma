"""Build-time call records: every model call and every Auto Ontology ask is logged."""

import time
from typing import Protocol

from pydantic import BaseModel


class _Usage(Protocol):
    @property
    def input_tokens(self) -> int: ...
    @property
    def output_tokens(self) -> int: ...


class _Response(Protocol):
    @property
    def usage(self) -> _Usage: ...
    @property
    def model(self) -> str: ...
    @property
    def stop_reason(self) -> str | None: ...


class ModelCall(BaseModel):
    stage: str
    model: str
    request_id: str | None
    input_tokens: int
    output_tokens: int
    ms: float
    stop_reason: str | None


def record_call(stage: str, response: _Response, started: float) -> ModelCall:
    return ModelCall(
        stage=stage,
        model=response.model,
        request_id=getattr(response, "_request_id", None),
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        ms=round((time.perf_counter() - started) * 1000, 1),
        stop_reason=response.stop_reason,
    )
