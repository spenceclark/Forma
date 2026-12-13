"""The coverage preflight reads AO up to three times and records every reading."""

from typing import Any, cast

from forma.builder.discover import certified_evidence
from forma.builder.ontology_adapter import AutoOntologyClient


class FakeAO:
    def __init__(self, readings: list[float]) -> None:
        self._readings = list(readings)
        self.calls = 0

    def check_answerable(self, question: str) -> dict[str, Any]:
        self.calls += 1
        return {"data": {"coverage": self._readings.pop(0), "candidates": []}}

    def get_json(self, path: str) -> dict[str, Any]:
        raise AssertionError("no SqlAttribute candidates in these tests")


def _ao(readings: list[float]) -> tuple[FakeAO, AutoOntologyClient]:
    fake = FakeAO(readings)
    return fake, cast("AutoOntologyClient", fake)


def test_stops_at_the_first_full_reading() -> None:
    fake, ao = _ao([0.8333, 1.0, 1.0])
    coverage, _, _, readings = certified_evidence(ao, "q")
    assert (coverage, readings, fake.calls) == (1.0, [0.8333, 1.0], 2)


def test_three_low_readings_fail() -> None:
    fake, ao = _ao([0.8333, 0.8333, 0.5])
    coverage, _, _, readings = certified_evidence(ao, "q")
    assert (coverage, readings, fake.calls) == (0.5, [0.8333, 0.8333, 0.5], 3)
