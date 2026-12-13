"""Admitted query contracts → a validated OpenUI program.

1. `openui-cli prompt` turns the contracts into OpenUI's system prompt (ToolSpecs plus
   Forma's rules); no model involved.
2. One Claude call writes the program from the request, the plan and the defaults.
3. `openui-cli validate` checks it statically (components, tools, argument names,
   plucks, Forma's read-only rules). On top, deterministic checks here:
   - every query the plan admitted is used;
   - every Query argument is bound to a `$variable` (a control), never a literal;
   - each such `$variable` starts at the admitted default for that input.
4. Errors go back to Claude; at most two repairs.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anthropic
from pydantic import BaseModel

from forma.builder.telemetry import ModelCall, record_call
from forma.queries.definition import QueryDefinition
from forma.settings import REPO_ROOT

FRONTEND = REPO_ROOT / "frontend"

EXTRA_RULES = [
    "Date range controls: an input named end_* is EXCLUSIVE (the first day NOT included); "
    "label its picker so (for example 'To (not included)'). start_* is inclusive.",
    "Every Query argument must be a $variable bound to a control. Start each $variable at "
    "exactly the initial value given for that input.",
    "Use every listed tool at least once. Show a short CardHeader title and subtitle "
    "that state what the figures are (for example whether amounts exclude tax).",
    'Show amounts with @FormatMoney(value, "USD") and counts or quantities with '
    '@FormatNumber(value, decimals). Never build money text by hand (no "$" + ...): a '
    'total over an empty range is null and these functions show it as "No data".',
    "Selections: when an input is listed under selections, keep it in one $variable that "
    "starts at exactly the given initial id, and let the user change it from the from_query "
    'table with a button column: Col("", @Each(rows, "r", Button("View", '
    '@Set($var, r.<from_column>), "tertiary", "normal", "small")), "action"). '
    "Show which item is selected (its name, looked up with @Filter on the from_query rows) "
    "above the detail parts.",
    "Output only the program: no prose and no code fences.",
]


class Selection(BaseModel):
    """A detail query input chosen from a master query's rows (master-detail)."""

    query_id: str
    input: str
    from_query: str
    from_column: str
    initial: Any


class CliError(RuntimeError):
    """The OpenUI CLI failed for a reason other than an invalid program."""


class UiAttempt(BaseModel):
    program: str
    ok: bool
    errors: list[str]
    warnings: list[Any]
    unchecked: list[Any]


class UiResult(BaseModel):
    ok: bool
    program: str | None
    attempts: list[UiAttempt]
    calls: list[ModelCall]
    prompt_chars: int
    openui_versions: dict[str, str]
    cli_ms: list[float]


def _cli(args: list[str]) -> tuple[int, dict[str, Any], float]:
    npx = shutil.which("npx")
    if npx is None:
        raise CliError("npx not found on PATH")
    started = time.perf_counter()
    proc = subprocess.run(
        [npx, "tsx", "tools/openui-cli.ts", *args],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "OPENUI_TELEMETRY_DISABLED": "1", "DO_NOT_TRACK": "1"},
        check=False,
    )
    ms = round((time.perf_counter() - started) * 1000, 1)
    if proc.returncode not in (0, 1):
        raise CliError(f"openui-cli exit {proc.returncode}: {proc.stderr[-2000:]}")
    return proc.returncode, json.loads(proc.stdout), ms


def _strip_fences(text: str) -> str:
    text = text.strip()
    match = re.match(r"^```[a-zA-Z]*\n(.*?)\n```$", text, re.DOTALL)
    return match.group(1).strip() if match else text


def _binding_errors(report: dict[str, Any], definitions: list[QueryDefinition]) -> list[str]:
    errors: list[str] = []
    by_id = {d.id: d for d in definitions}
    state: dict[str, Any] = report.get("state", {})
    used = {q.get("tool") for q in report.get("queries", [])}
    errors += [f"query {qid!r} is never used" for qid in by_id if qid not in used]
    for q in report.get("queries", []):
        d = by_id.get(q.get("tool"))
        if d is None:
            continue
        for arg, expr in (q.get("args") or {}).items():
            if not isinstance(expr, str) or not expr.startswith("$"):
                errors.append(
                    f"{q['statementId']}: argument {arg} is {expr!r}; bind it to a $variable"
                )
                continue
            want = d.defaults.get(arg)
            if state.get(expr) != want:
                errors.append(
                    f"{expr} starts as {state.get(expr)!r}; it feeds {d.id}.{arg}, "
                    f"so it must start as {want!r}"
                )
    return errors


def generate_ui(
    client: anthropic.Anthropic,
    model: str,
    request: str,
    plan_summary: dict[str, Any],
    definitions: list[QueryDefinition],
    max_repairs: int = 2,
    selections: list[Selection] | None = None,
    on_attempt: Callable[[int, bool, list[str]], None] | None = None,
) -> UiResult:
    with tempfile.TemporaryDirectory(prefix="forma-ui-") as tmp:
        tmp_dir = Path(tmp)
        contract_paths: list[str] = []
        for d in definitions:
            path = tmp_dir / f"{d.id}.json"
            path.write_text(json.dumps(d.contract(), indent=2), encoding="utf-8")
            contract_paths.append(str(path))
        rules = tmp_dir / "rules.json"
        rules.write_text(json.dumps(EXTRA_RULES), encoding="utf-8")
        _, prompt_doc, prompt_ms = _cli(
            ["prompt", "--contracts", *contract_paths, "--rules", str(rules)]
        )
        cli_ms = [prompt_ms]
        system_prompt: str = prompt_doc["system_prompt"]
        brief = {
            "request": request,
            "plan": plan_summary,
            "initial_values": {d.id: d.defaults for d in definitions},
            "query_assumptions": {d.id: d.assumptions for d in definitions},
            "selections": [s.model_dump() for s in selections or []],
        }
        messages: list[anthropic.types.MessageParam] = [
            {"role": "user", "content": json.dumps(brief, indent=1)}
        ]
        attempts: list[UiAttempt] = []
        calls: list[ModelCall] = []
        for _ in range(max_repairs + 1):
            started = time.perf_counter()
            response = client.beta.messages.create(
                model=model,
                max_tokens=16_000,
                system=[
                    {
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=messages,  # pyright: ignore[reportArgumentType]
                output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            calls.append(record_call("ui", response, started))
            text = "".join(b.text for b in response.content if b.type == "text")
            program = _strip_fences(text)
            program_path = tmp_dir / "app.openui"
            program_path.write_text(program, encoding="utf-8")
            _, report, ms = _cli(
                ["validate", "--program", str(program_path), "--contracts", *contract_paths]
            )
            cli_ms.append(ms)
            errors = [
                f"{e.get('code')}: {e.get('message')}" if isinstance(e, dict) else str(e)
                for e in report.get("errors", [])
            ]
            if report.get("ok"):
                errors += _binding_errors(report, definitions)
            attempt = UiAttempt(
                program=program,
                ok=not errors,
                errors=errors,
                warnings=report.get("warnings", []),
                unchecked=report.get("unchecked", []),
            )
            attempts.append(attempt)
            if on_attempt:
                on_attempt(len(attempts), attempt.ok, attempt.errors)
            if attempt.ok:
                return UiResult(
                    ok=True, program=program, attempts=attempts, calls=calls,
                    prompt_chars=len(system_prompt),
                    openui_versions=prompt_doc.get("openui_versions", {}), cli_ms=cli_ms,
                )  # fmt: skip
            messages.append({"role": "assistant", "content": text})
            messages.append(
                {
                    "role": "user",
                    "content": "The validator rejected the program:\n- "
                    + "\n- ".join(errors)
                    + "\nReturn the corrected full program only.",
                }
            )
        return UiResult(
            ok=False, program=None, attempts=attempts, calls=calls,
            prompt_chars=len(system_prompt),
            openui_versions=prompt_doc.get("openui_versions", {}), cli_ms=cli_ms,
        )  # fmt: skip
