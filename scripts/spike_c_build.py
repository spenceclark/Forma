"""Spike C: parameterise real Auto Ontology SQL and admit it deterministically.

For each case in examples/spike-c/cases.json:
1. take the SQL Auto Ontology returned in Spike A;
2. run the builder (Claude proposes, deterministic checks admit or reject, one retry);
3. if the builder says `needs_reask`, ask Auto Ontology the suggested question once
   and build again from the new SQL;
4. evaluate the admitted definition against the hand-written oracle at the defaults
   and at the probe values. The oracle never feeds the builder.

Writes docs/evidence/raw/C/<case>.json and examples/spike-c/definitions/<case>.json.

Usage (repo root):  PYTHONUTF8=1 uv run python scripts/spike_c_build.py [case_id ...]
"""

import datetime as dt
import json
import sys
import time
from typing import Any

import anthropic
import psycopg
from pydantic import BaseModel

from forma.builder.ontology_adapter import AutoOntologyClient
from forma.builder.parameterise import BuildOutcome, BuildRequest, Parameteriser
from forma.queries.compare import Row, matches_reference
from forma.queries.definition import QueryDefinition
from forma.queries.executor import Executor
from forma.settings import REPO_ROOT, get_settings

CASES = REPO_ROOT / "examples" / "spike-c" / "cases.json"
RAW_A = REPO_ROOT / "docs" / "evidence" / "raw" / "A"
OUT_DIR = REPO_ROOT / "docs" / "evidence" / "raw" / "C"
DEF_DIR = REPO_ROOT / "examples" / "spike-c" / "definitions"


class OracleResult(BaseModel):
    values: dict[str, str]
    rows: int
    matched: list[str]


class CaseReport(BaseModel):
    case_id: str
    expect: str
    rounds: list[BuildOutcome]
    reask: dict[str, Any] | None = None
    oracle_defaults: OracleResult | None = None
    oracle_probe: OracleResult | None = None
    verdict: str
    elapsed_s: float


def _roles(definition: QueryDefinition, values: dict[str, object]) -> dict[str, object]:
    """Map the definition's parameter names onto the oracle's roles."""
    roles: dict[str, object] = {}
    for name, value in values.items():
        if name.startswith(("start_", "first_")):
            roles["start"] = value
        elif name.startswith("end_"):
            roles["end"] = value
        elif name.startswith("last_") and isinstance(value, dt.date):
            roles["end"] = value + dt.timedelta(days=1)
        elif "customer" in name:
            roles["customer_id"] = value
    return roles


def _evaluate(
    conninfo: str,
    executor: Executor,
    definition: QueryDefinition,
    oracle: dict[str, str],
    raw_params: dict[str, object],
) -> OracleResult:
    execution = executor.run(definition, json.dumps(raw_params, default=str))
    typed = dict(
        zip(
            definition.parameters,
            [
                dt.date.fromisoformat(v) if isinstance(v, str) and len(v) == 10 else v
                for v in (raw_params[p] for p in definition.parameters)
            ],
            strict=True,
        )
    )
    roles = _roles(definition, typed)
    matched: list[str] = []
    # A fresh autocommit connection: forma_runtime ends sessions left idle in a
    # transaction for 30 s, and an Auto Ontology re-ask takes longer than that.
    with psycopg.connect(conninfo, autocommit=True) as conn:
        for name, sql in oracle.items():
            expected: list[Row] = [tuple(r) for r in conn.execute(sql.encode(), roles)]
            if matches_reference(execution.rows, expected):
                matched.append(name)
    return OracleResult(
        values={k: str(v) for k, v in raw_params.items()}, rows=len(execution.rows), matched=matched
    )


def main(selected: list[str]) -> None:
    settings = get_settings()
    conninfo = settings.wwi_conninfo("forma_runtime", settings.wwi_runtime_password)
    key = settings.anthropic_api_key
    client = anthropic.Anthropic(api_key=key.get_secret_value() if key else None)
    executor = Executor(conninfo)
    builder = Parameteriser(client, settings.forma_builder_model, executor, conninfo)
    ao = AutoOntologyClient(settings)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DEF_DIR.mkdir(parents=True, exist_ok=True)

    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    for case in cases:
        if selected and case["id"] not in selected:
            continue
        started = time.perf_counter()
        source = json.loads((RAW_A / case["source"]).read_text(encoding="utf-8"))
        request = BuildRequest(
            question=source["question"],
            original_sql=source["ao"]["answer"]["sql_code"],
            controls=case["controls"],
            target_db=source["ao"].get("target_db"),
        )
        print(f"=== {case['id']}: {case['expect']}", flush=True)
        rounds = [builder.build(request)]
        reask: dict[str, Any] | None = None
        if rounds[-1].status == "needs_reask" and rounds[-1].reask_question:
            question = rounds[-1].reask_question
            print(f"  needs_reask → asking AO: {question}", flush=True)
            answer = ao.ask(question, target_db=request.target_db)
            sql = answer.answer.sql_code if answer.answer else None
            reask = {
                "question": question,
                "status": answer.status,
                "sql": sql,
                "elapsed_s": answer.elapsed_s,
            }
            if sql:
                rounds.append(
                    builder.build(
                        request.model_copy(update={"question": question, "original_sql": sql})
                    )
                )
        final = rounds[-1]
        report = CaseReport(
            case_id=case["id"],
            expect=case["expect"],
            rounds=rounds,
            reask=reask,
            verdict="",
            elapsed_s=0,
        )
        if final.status == "admitted" and final.definition is not None:
            d = final.definition
            out_path = DEF_DIR / f"{case['id']}.json"
            out_path.write_text(d.model_dump_json(indent=2), encoding="utf-8")
            proposal = final.attempts[-1].proposal
            probe = {p.name: p.value for p in proposal.probe_values} if proposal else {}
            probe_params: dict[str, object] = {}
            for name in d.parameters:
                kind = d.input_schema["properties"][name]["type"]
                probe_params[name] = int(probe[name]) if kind == "integer" else probe[name]
            report.oracle_defaults = _evaluate(conninfo, executor, d, case["oracle"], d.defaults)
            report.oracle_probe = _evaluate(conninfo, executor, d, case["oracle"], probe_params)
            report.verdict = (
                f"admitted; oracle at defaults {report.oracle_defaults.matched or 'none'}, "
                f"at probe {report.oracle_probe.matched or 'none'}"
            )
        else:
            report.verdict = final.status
        report.elapsed_s = round(time.perf_counter() - started, 1)
        for i, r in enumerate(rounds, start=1):
            for j, a in enumerate(r.attempts, start=1):
                failed = [c.name for c in a.checks if not c.passed]
                print(
                    f"  round {i} attempt {j}: {r.status} "
                    f"model {a.model_ms / 1000:.1f}s failed={failed}",
                    flush=True,
                )
        print(f"  VERDICT: {report.verdict}", flush=True)
        (OUT_DIR / f"{case['id']}.json").write_text(
            report.model_dump_json(indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    main(sys.argv[1:])
