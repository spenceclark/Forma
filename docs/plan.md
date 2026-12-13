# Forma — implementation plan

Plan for *The Application Nobody Built* (spec: `the-application-nobody-built-spec.md`, kept local and untracked via `.gitignore`).
Drafted 13 Dec 2026. Section references (§) point at the spec.

**Shape:** a gated investigation, not a waterfall build. Spikes A and B run in parallel, then C, then D. Product screens, the second app, evals and the article start only after D passes. Each spike ends with an evidence note in `docs/evidence/` (§9) and a go/stop decision. If a gate fails, we stop and write up the missing capability (§14). We do not paper over it with hand-written apps.

```
 A (Auto Ontology + WWI) ──┐
                           ├─► C (parameterise + guardrails) ─► D (vertical slice) ─► E (product) ─► F (evals) ─► G (article)
 B (OpenUI, no model)  ────┘                                                         └─ app 2, then app 3 (stretch)
```

---

## 0. Known facts and open questions

### Environment (checked)
- Windows 11, 32 GB RAM, RTX 3070 with 8 GB of VRAM, about 113 GB free on `E:`.
- Docker 29.8 with Compose v5.5, uv 0.12, Node 24 / npm 11, gh.
- Python on PATH is 3.10. **Our code uses Python 3.14, managed by uv.** Auto Ontology's backend pins `>=3.12,<3.14`, but it runs in its own container, so that doesn't affect us. The Eval seed script runs in that repo's own uv environment (3.13).
- **pnpm and psql are not installed.** Use npm, and run `psql` via `docker exec`.
- Not yet checked: whether the Docker daemon is running, and how much memory WSL2 gets. This is the first step of Spike A.
- 8 GB of VRAM cannot self-host Auto Ontology's default ~30B models, so **inference is hosted**: NVIDIA's hosted models (build.nvidia.com) inside Auto Ontology, and Claude for our own stages (see §1).

### Upstream facts (from docs read 13 Dec; still to be pinned and verified)
| Topic | What the docs say | Still unknown (who answers it) |
|---|---|---|
| AO deploy | Docker Compose: web on 3000, backend on 3001, ingestion on 3002, MCP on 3003, Postgres 17 + pgvector on 5432, pgAdmin on 5050. All of these ports are published on the host. Apache-2.0. | RAM/disk footprint and WSL2 quirks (A) |
| AO models | Four roles. With one `nvapi-` key in `DEFAULT_MODELS_API_KEY`, all of them default to hosted NIM: `nemotron-3.5-lightning-30b-a3b` for REASONING and NON_REASONING, `nemotron-3.5-embed-1b` for EMBED, and `nemotron-3.5-rerank-8b` for RERANK (compile only). AO's code has hosted-NIM-specific handling: `guided_json` structured output, and the embedding `input_type` passage/query fields. | Cost per compile and per question; rate limits on the hosted tier (A) |
| AO MCP | Read-only tools such as `ask_question`, `search_terms` and `describe_table`. **Strictly OAuth**: the docs say there is no way to give the server itself a token. | — (we use REST instead, see §1) |
| AO REST | Takes a fixed token (`auto_ontology_…`) in `x-api-key` or as `Authorization: Bearer`. The token is minted once in the UI and acts as the user who minted it. Every MCP tool has a REST equivalent: `GET /api/terms`, `/api/terms/{id}`, `…/column-attributes`, `…/sql-attributes`, `/api/exploration/tables/{id}/details`, `POST /api/question-entity-coverage`. `POST /api/chat/completions` takes `{question, target_db?}` and responds as SSE; its `result` event carries `answer.{response, sql_code, sql_response_from_db, thoughts}`. | Whether row caps or truncation are reported (we don't depend on it: we re-execute the SQL ourselves); which source database the SQL targets (A) |
| AO Eval | WWI Postgres seeded by `scripts/seed/seed_wwi.py`. 41 questions, verified by execution. WWI data under MIT. | Date coverage, row counts, which gold queries fit our apps (A) |
| OpenUI | npm packages `@openuidev/lang-core` (parser, prompt generation, runtime) and `@openuidev/react-lang` (Renderer); MIT. `Query(tool, args, default, refreshSecs?)`; a `$var` in args triggers a refetch. `toolProvider` takes a function map or an MCP client and runs in the browser. `generateSystemPrompt({library, promptOptions:{tools, toolCalls, bindings}})` takes `ToolSpec{name, description, inputSchema, outputSchema}`. **The Gateway ignores `tools`.** | Versions, the parser/validation API, selection events, decimal handling, cancellation (B) |

### Decided (13 Dec)
- **Python 3.14 and uv.** The code must pass ruff and Pylance (pyright) cleanly.
- **Auto Ontology runs on its default NVIDIA hosted models**, using one `nvapi-` key for all four roles. This is upstream's tested path, unchanged (§4), so any semantic failures belong to AO and not to an adapter of ours.
- **Our own stages run on Claude**: planning, parameterisation and UI generation.
- **Auto Ontology is reached through REST with a fixed API token, not MCP.** MCP is OAuth-only by design. The REST API covers the same tools, so this is the spec's allowed fallback (§14). The token is minted once in AO's UI and kept in `.env`.
- **No Vessel for now.**

### Needed before starting
- An NVIDIA build.nvidia.com account and an `nvapi-` key. Check the current free-credit and rate-limit terms when signing up.
- An Anthropic API key, or an `ant auth login` profile.

Everything else in §14 is decided by the spike named below. That deferral is deliberate.

---

## 1. Architecture decisions fixed now

- **Repo layout** follows §11, rooted at `Forma/` with `infra/`, `backend/`, `frontend/`, `tests/`, `examples/` and `docs/`. The spec stays untracked.
- **Three logically separate databases with distinct roles:**
  - `ao-postgres`: AO's own catalog. AO's Compose owns it and we never touch it.
  - `wwi-db`: our own `pgvector/pgvector:pg17` container on **5433**. It holds the WWI business data. AO's `CONNECTION_STRINGS` points here using an `ao_reader` role.
  - App library: SQLite at `var/library.db`, owned by the API process only.
  - The runtime connects to `wwi-db` as `forma_runtime`. This is a non-owner login role. It has SELECT on approved schemas only, `default_transaction_read_only=on` and `statement_timeout` set, and has no access to `ao-postgres`. Spike C tests that it cannot reach the catalog.
- **Ports for our stack** (avoiding AO's): API on 8100, frontend (Vite) on 5173, `wwi-db` on 5433.
- **Auto Ontology models:** upstream defaults on hosted NIM. AO's `.env` carries only `DEFAULT_MODELS_API_KEY=nvapi-…`, with no per-role overrides. Count AO's model calls and cost from AO's SSE `step` events, its logs and NVIDIA's usage page. Add a pass-through proxy only if those turn out to be too coarse for §12.
- **Our model calls** (builder and UI generator) use the official `anthropic` Python SDK with `claude-opus-5-5` by default. They are two logically separate stages: discovery/parameterisation, and UI generation (§7.5). Whether to move either stage to Sonnet/Haiku for cost is your call, made once the cost has been measured. Every call is logged with tokens and latency (OTel span + build evidence).
- **Python tooling** (root `pyproject.toml`, uv workspace):
  - `requires-python = ">=3.14"` and a committed `uv.lock`.
  - Ruff: `target-version = "py314"`, rules `E,F,W,I,UP,B,SIM,RUF,ANN,PT`, and ruff-format.
  - basedpyright in `standard` mode or stricter, which matches what Pylance reports.
  - Full annotations, Pydantic models at every boundary, no untyped `dict` crossing a module seam.
  - Commands: `uv run ruff check`, `uv run ruff format --check`, `uv run basedpyright`, `uv run pytest`.
- **Backend:** Python with FastAPI, Pydantic, psycopg 3 and SQLGlot (pglast is the alternative, decided in C). One process with four separate modules: `builder/`, `queries/`, `applications/` and `api/`. Runtime routes and builder routes are mounted separately, so a `--runtime-only` mode can disable the builder completely.
- **The Python/JS seam** is a decision for Spike B. OpenUI's prompt generation and parser live in JS (`lang-core`).
  - Default plan: a small Node CLI, `frontend/tools/openui-cli.ts`, with `prompt` (library + ToolSpecs → system prompt) and `validate` (program + ToolSpecs → diagnostics) subcommands. The builder calls it as a subprocess.
  - Alternative: whatever `openui-server` on PyPI actually offers.
- **Frontend:** React + Vite + `@openuidev/react-lang` with the upstream component library, starting from their template (`npx @openuidev/cli create`), with no custom design system. Three generic screens: Library, Create and Run.
- **Execution:** one executor, `queries/executor.py`, serves validation, preview and run (§4). Browser tools are generated per app; they forward to `POST /api/apps/{app}/queries/{query}/run` (preview uses a draft ID).

### Invariants (enforced by tests from the spike where each first appears)
1. **No LLM text-to-SQL fallback.** If the ontology can't ground a metric, the build fails or asks one clarifying question.
2. The runtime API accepts only `{app_id, query_id, params}`. It never accepts SQL, connection targets or definitions.
3. **Zero inference at runtime**, proved by blocking access, not assumed from the code:
   - AO's Compose stack stopped (all NVIDIA model calls happen inside it);
   - `ANTHROPIC_API_KEY` unset, and the API started in `--runtime-only` mode, which never imports `builder/`. The Anthropic SDK can also pick up an `ant auth login` profile, so unsetting the keys alone isn't proof;
   - browser egress asserted to be local-only.
4. Publishing is atomic and happens only on Save. Bundles are immutable; there is no in-place edit or repair.
5. Business values in the UI are always bound to query results, never literals in the program.
6. Failed builds and failed checks are kept as evidence.

---

## 2. Spike A — Auto Ontology and WWI discovery

**Goal:** at least two meaningful questions return correct, independently executable SQL with enough provenance to route it to `wwi-db`.

1. Preflight: Docker daemon running, WSL2 memory (aim for at least 12 GB for the VM), ports 3000–3003, 5050 and 5432 free.
2. Clone `NVIDIA/auto-ontology` and `NVIDIA/auto-ontology-eval` into `vendor/` (gitignored) and pin their commit SHAs. Translate the bash quickstart for PowerShell, including generating `AUTH_SECRET` without `openssl`.
3. `infra/compose.yaml`: bring up `wwi-db`. Seed WWI with Eval's `seed_wwi.py` pointed at 5433. Add `infra/seed/roles.sql` for `ao_reader` and `forma_runtime`.
4. Profile the fixture: schemas, row counts, invoice/order date ranges, FK graph and money column types. Flag sensitive columns (e.g. `Application.People` logon/password fields) for exclusion from both roles.
5. Start AO with the `nvapi-` key, point it at `wwi-db`, then ingest and compile. Record the time, model calls and cost (from AO's logs and NVIDIA's usage page), any rate-limit hits, and which descriptions were generated and which needed manual edits.
6. Baseline in the native UI with three questions: a simple aggregate, a relational question and one with date+customer constraints. Take screenshots and save the SQL.
7. Client integration over **REST with a fixed API token**: mint the token once in the UI and store it in `.env` as `AO_API_TOKEN`. Write an `httpx` client for `/api/chat/completions` (SSE: `step`, `sql`, `result`, `error`, `[DONE]`) and for the terms, table and coverage endpoints. Use only public endpoints, never internal ports 3001/3002. MCP is not used: it is OAuth-only.
8. Capture raw `result` events, including failure cases: no SQL, multiple statements, large row sets, non-executable SQL. Find out how `target_db` selects `wwi`. Write `backend/builder/ontology_adapter.py` with Pydantic models matching the *observed* shape.
9. Re-execute two or three returned queries as `forma_runtime`. Compare against Eval gold SQL or hand-written reference SQL, and record latency.

**Evidence:** `docs/evidence/A-auto-ontology.md`.
**Gate:** the pass condition in §9A. If it fails → stop and document.

## 3. Spike B — OpenUI running without a model (in parallel with A)

**Goal:** a persisted program renders, calls a typed, dynamic, per-app tool and reacts to state changes with no inference.

1. Scaffold `frontend/` from the upstream template and pin the versions of `lang-core`, `react-lang` and the component library.
2. Stand up a stub `POST /api/apps/{app}/queries/{q}/run` (FastAPI) that returns canned JSON for two sample contracts. This step does not touch AO.
3. Write a program by hand: a date input driving `Query("sales_by_customer", {start_date: $start, end_date: $end}, {rows: [], truncated: false})`, bound to a table, a chart and a KPI.
4. `runtime/toolProvider.ts`: build the function map at runtime from the bundle's query contracts. Each entry forwards to the run endpoint.
5. Master-detail: a second query whose argument comes from a row selection. Test real table/chart selection events, and fall back to a Select if needed.
6. The Python/JS seam: test `generateSystemPrompt` with dynamic ToolSpecs. Find the parser API and determine what it can check statically: tool names, argument keys, field plucks. Write the `openui-cli` `prompt` and `validate` subcommands.
7. Probe these behaviours: decimals as strings vs numbers in charts, dates, empty `rows`, loading/error states, refresh, rapid input changes (debounce/cancel).
8. Persist `{ui_source, query contracts}` to disk, reload it in a fresh browser profile with no model keys set, and confirm it renders and reacts.

**Evidence:** `docs/evidence/B-openui.md`.
**Gate:** §9B. If dynamic tool names fail → investigate generic `execute_query` dispatch, not bespoke UI.

## 4. Spike C — parameterisation and guardrails (needs SQL from A)

1. Hand-write a reference parameterised version of each SQL query from A.
2. Choose the parser (SQLGlot vs pglast) by checking that it round-trips the observed dialect, casts and repeated placeholders. Bind with psycopg `%(name)s`.
3. `queries/definition.py`: Pydantic models for QueryDefinition, matching §6, plus a JSON-Schema → validator for inputs (types, ranges, required fields, no extras).
4. `queries/admission.py`, which does the following:
   - parses exactly one statement;
   - applies an AST allowlist that rejects DML, data-changing CTEs, `SELECT INTO`, locking clauses, unapproved functions and `pg_catalog`/`information_schema`/non-approved schemas;
   - checks that the candidate's AST equals the original's AST with literals replaced by placeholders;
   - checks that every placeholder is declared, and maps each placeholder back to its original literal.
5. `queries/compare.py`: runs the original and the candidate on the same snapshot and compares them as multisets. It preserves duplicates, nulls and `Decimal` values. Also an alternative-parameter check against independent reference SQL, plus empty and invalid inputs.
6. `queries/executor.py`: read-only transaction, statement timeout, a row/byte cap that fetches max+1 to set `truncated`, a concurrency semaphore, and structured errors.
7. Model step: prompt a model to turn the original SQL plus the desired controls into a structured QueryDefinition, then run it through admission. Record attempts and repairs (the repair budget is 2).
8. Defensive tests in `tests/integration/test_guardrails.py`:
   - multi-statement SQL, DML, a write CTE, `pg_sleep`, catalog access and other-schema access;
   - injection strings as values;
   - SQL or a connection string posted to the run endpoint;
   - another app's `query_id`;
   - the role-level checks: `forma_runtime` cannot write, run DDL or connect to the AO DB, independent of the app checks.

**Evidence:** `docs/evidence/C-queries.md`.
**Gate:** §9C.

## 5. Spike D — end-to-end vertical slice (Sales dashboard)

1. `builder/plan.py`: request → structured plan (purpose, components, at most five query questions, controls, ambiguities). Asks **one** clarifying question when a business definition is ambiguous.
2. `builder/discover.py`: AO questions → raw SQL and provenance (via the A adapter).
3. Parameterise and admit each query (C).
4. `builder/generate_ui.py`: approved contracts → ToolSpecs → `openui-cli prompt` → a separate UI-generation model call → `openui-cli validate` → a runtime smoke render. Repair budget is 2.
5. Preview using the real executor, then Save an atomic bundle to SQLite, then reopen it.
6. **Kill switch:** stop AO's Compose, unset the model keys, start the API with `--runtime-only`. Assert in the browser that all requests are to localhost and no model calls happened (OTel/Vessel). Interact with the app.
7. Change the fixture outside the app (insert invoices with `psql` in a script), refresh, and confirm the change shows.
8. Record every model call, SQL execution, timing and error, split into build vs runtime.

**Evidence:** `docs/evidence/D-vertical-slice.md`, plus the first bundle in `examples/`.
**Gate:** §9D. Report any manual correction as "assisted", not "automatic".

---

## 6. Phase E — product (only after D passes)

- **Library screen:** cards showing name, description, created date and dataset; Open; New.
- **Create screen:** prompt; progress stages (discovering data / preparing queries / building interface / validating); clarifying-question round-trip; failure explanation; preview; Save/Discard. Streams stage events over SSE.
- **Run screen:** generic renderer + per-app toolProvider + read-only inspection drawer (queries, assumptions, provenance).
- **Bundle format v1:** `applications/store.py`. Insert-only, one transaction per publish, build evidence stored in a separate table.
- **App 2 — Customer explorer:** master-detail with stable customer IDs. **App 3 — Product performance (stretch)** only after apps 1 and 2 are solid.
- Choose the exact prompts and metrics only from what step A4 of Spike A found in the fixture.

## 7. Phase F — measurement and evals (§12)

- **Unit tests:** definitions, input validation, comparison, admission, bundle persistence.
- **Integration tests:** approved queries against the fixture, timeouts, empty data.
- **Playwright:**
  - open a saved app, change filters, select a customer and refresh;
  - assert that visible cells, chart inputs and KPIs equal the reference SQL results (no LLM judge);
  - assert that no generation call happens.
- **Build trials:** 3 independent builds per core app. Report n/N separately for validity, correctness and usability, and keep the failures.
- **Runtime run:** a scripted 20-step interaction (extend to 100 only if useful) with AO and models blocked. Report SQL count and API/DB/browser latency. Model calls must be 0.
- **Optional:** the same questions through AO's native UI, for contrast.

## 8. Phase G — write-up

The pinned-versions and setup README, source licence/attribution (WWI under MIT; AO and Eval under Apache-2.0), screenshots or video, sanitised traces, example bundles, and the article (§15).

---

## 9. Risks to watch

| Risk | Early signal | Response |
|---|---|---|
| Free-tier rate limits or credits on NVIDIA's hosted models slow down compiling or build trials | A5 | Space out the trials; switch to paid NIM credits if needed |
| Setting up AO's stack eats the schedule | A1–A5 | Timebox it and record the blocker in the evidence note |
| AO SQL is semantically wrong or not reusable | Step A9 mismatches against gold | Stop at the A gate and document it (§14) |
| AST-equality is too strict for the model's output | C7 rejects most candidates | Loosen only through explicit, tested rewrites, never by falling back to string checks |
| OpenUI can't statically validate tool or field refs | B6 | Enforce at the runtime boundary and cover the rest with Playwright (§7.6) |
| Charts need JSON numbers | B7 | Keep `Decimal` strings on the server; document and test one display conversion |
| The WWI date range makes "recent" filters empty | A4 | Use explicit defaults inside the data range, never `now()`-relative |
| Hosted inference cost | Recorded in A5 / D8 | Choose models on cost, not a benchmark grid |
