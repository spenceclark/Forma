# Forma

*The Application Nobody Built*: an experiment in generating read-only business
mini-apps from a natural-language request, then running them as ordinary software with
no model call at runtime.

[![Forma: generate an application, then switch off the AI. Play the 70-second demo on YouTube.](docs/series/img/video-poster.jpg)](https://www.youtube.com/watch?v=cxD_JVtsO1A)

**[Watch the 70-second demo on YouTube](https://www.youtube.com/watch?v=cxD_JVtsO1A)**

At build time:

- [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) (AO) discovers what
  the data means and answers questions with SQL.
- Claude turns those answers into typed, parameterised query definitions and writes an
  [OpenUI](https://www.npmjs.com/package/@openuidev/react-lang) program against them.

At runtime, a saved app is the OpenUI program plus its admitted queries. A small API
runs those queries read-only, and the stock OpenUI renderer draws them. Neither AO nor
any model is involved.

- **Write-up**, in two parts:
  - [Part 1: The Application Nobody Built](docs/series/1-the-application-nobody-built.md), what was built and what it suggests;
  - [Part 2: The Trouble with Generated Applications](docs/series/2-the-trouble-with-generated-applications.md), how it works, how it was tested, and the record.
- **Evidence:** one note per stage, in [docs/evidence/](docs/evidence/). The raw build
  traces, run logs and screenshots are in `docs/evidence/raw/`.
- **Plan:** [docs/plan.md](docs/plan.md).

This is a research prototype, not a product. There are no users or roles, it is not
multi-tenant, and nothing has been hardened for production. The read-only execution
boundary is described in [docs/evidence/C-queries.md](docs/evidence/C-queries.md).

## What is in the repository

| Path | What it is |
| --- | -- -|
| `backend/forma/queries/` | Query definitions, admission checks (pglast parse-tree allowlist), result comparison, and the read-only executor. |
| `backend/forma/applications/` | The insert-only SQLite library of drafts and published bundles. |
| `backend/forma/api/` | `runtime.py`: the runtime API (published apps, run a query, inspect). `builder.py`: the builder service, with SSE progress. `stub_runtime.py`: the Spike B stub. |
| `backend/forma/builder/` | The build pipeline: plan, discover (AO client), parameterise, generate UI, telemetry. |
| `frontend/src/` | Library, Create and Run screens and the shell around them (top bar, app switcher, light/dark), around the stock OpenUI `Renderer`, one DatePicker override, and two formatting functions. `theme.ts` holds the light and dark OpenUI themes. |
| `frontend/tools/openui-cli.ts` | Build-time OpenUI tooling: system prompt from query contracts, static validation, bundling. |
| `infra/` | Business database compose file and the read-only role seed. |
| `scripts/` | Spike, trial and evaluation scripts, the kill-switch launcher, and the reference SQL. |
| `tests/` | Python unit and integration tests, and Playwright browser suites (`tests/browser/`). |
| `examples/apps/` | The two published app bundles, as exported JSON. |
| `examples/spike-*/` | The frozen requests, questions and fixtures for each spike. |

## Pinned versions

| Component | Version |
| --- | --- |
| NVIDIA/auto-ontology | `1ccef17a375d18c58a846badea900b92220e9ac6` (2026-12-13), unmodified |
| NVIDIA/auto-ontology-eval | `10bfb9acfd356bbcbd673d4545c388b6767fc169` (2026-12-11), unmodified; used for the WWI seed only |
| AO models (NVIDIA hosted, `integrate.api.nvidia.com`) | default, reasoning and non-reasoning roles: `nvidia/nemotron-3.5-lightning-30b-a3b`; embeddings: `nvidia/nemotron-3.5-embed-1b`; rerank: `nvidia/nemotron-3.5-rerank-8b` (configured but never called) |
| Builder and UI model | Claude `claude-opus-5-5` (`FORMA_BUILDER_MODEL`, `FORMA_UI_MODEL`) |
| Python | 3.14.7, with uv 0.12 |
| Python packages | anthropic 2.20.0, fastapi 0.168.0, uvicorn 0.56.0, pglast 8.9 (PostgreSQL 18.6 grammar), psycopg 3.3.10, pydantic 2.14.4, pydantic-settings 2.16.4, httpx 0.29.0. `uv.lock` pins everything. |
| Node | 24.21.0 |
| OpenUI | `@openuidev/lang-core` 1.3.0, `@openuidev/react-lang` 1.3.0, `@openuidev/react-ui` 0.20.3, `@openuidev/react-headless` 0.20.3. `package-lock.json` pins everything. |
| Frontend | react 19.3.1, zod 4.6.7, vite 8.4.2, typescript 7.0.2; fonts `@fontsource-variable/inter` 5.3.2 and `@fontsource-variable/bricolage-grotesque` 5.3.2, bundled and served from the app's own origin |
| Business database | `pgvector/pgvector:pg17`, Wide World Importers |
| Platform as run | Windows 11, Docker Desktop 29.8 on WSL2 with 3 GB and 4 CPUs |

## Setup

These steps are written as run during the spikes. Windows-specific workarounds are
marked.

**1. Prerequisites.** Docker, uv, Node 24, and git. You also need an NVIDIA API key (for
AO) and an Anthropic API key (for the builder).

**2. Secrets.** Copy `.env.example` to `.env` and fill it in. `.env` is gitignored.
`AO_API_TOKEN` comes later, in step 5.

**3. Python and frontend.**

```sh
uv sync
cd frontend
OPENUI_TELEMETRY_DISABLED=1 npm ci   # lang-core's postinstall otherwise sends install telemetry
npm run build                        # frontend/dist, served by the API
```

**4. Business database (WWI).**

```sh
docker compose --env-file .env -f infra/compose.yaml up -d      # wwi-db on port 5433
git clone -c core.autocrlf=false https://github.com/NVIDIA/auto-ontology-eval vendor/auto-ontology-eval
git -C vendor/auto-ontology-eval checkout 10bfb9acfd356bbcbd673d4545c388b6767fc169
set -a && . ./.env && set +a                                    # bash: load .env into this shell
export PYTHONUTF8=1 POSTGRES_HOST=localhost POSTGRES_PORT=$WWI_DB_PORT POSTGRES_USER=postgres \
  POSTGRES_PASSWORD=$WWI_DB_ADMIN_PASSWORD POSTGRES_DATABASE=postgres   # PYTHONUTF8: Windows codepage issue
uv run --with python-dotenv python vendor/auto-ontology-eval/scripts/seed/seed_wwi.py \
  --database-name wideworldimporters --drop                     # about 20 s
uv run python infra/seed/roles.py                               # read-only roles ao_reader and forma_runtime
```

**5. Auto Ontology** (builder mode only; about 1.2 GB of memory at peak).

```sh
git clone -c core.autocrlf=false https://github.com/NVIDIA/auto-ontology vendor/auto-ontology
git -C vendor/auto-ontology checkout 1ccef17a375d18c58a846badea900b92220e9ac6
uv run python scripts/ao_env.py                                 # renders vendor/auto-ontology/.env from .env
(cd vendor/auto-ontology && docker compose up -d --build)       # UI and API on http://localhost:3000
```

Then:

- Sign in to the AO UI and mint an API token (user menu → API Tokens). Put it in `.env`
  as `AO_API_TOKEN`.
- Run `uv run python scripts/ao_compile.py`. It enables semantic compilation, which
  starts a run, and polls until the run finishes. This took 404 s here.

**6. The two ontology changes behind "assisted" generation.** Both were made by hand, on
approval, through AO's public API. Neither is scripted.

- The corrected **Extended Price** column description on Invoice Line. See
  [A-auto-ontology.md](docs/evidence/A-auto-ontology.md), section A10.
- A certified SqlAttribute **"Amount Excluding Tax"** = `extendedprice - taxamount` on
  Invoice Line. See [C-queries.md](docs/evidence/C-queries.md), section C7.

Without them, AO's answers sum a tax-inclusive column under an "excluding tax" label.

## Running

**Builder mode** (Library, Create and Run, with AO and Claude):

```sh
uv run python -m forma.api --static frontend/dist               # http://127.0.0.1:8100
```

**Runtime-only mode** (published apps only):

```sh
uv run python -m forma.api --runtime-only --static frontend/dist
```

- It refuses to start if the builder or a model SDK has been imported.
- It never sends SQL to the browser.
- It runs queries as `forma_runtime`, inside a read-only transaction, with a timeout and
  a row cap.
- Use `FORMA_RUNTIME_LOG` to log every query run.

**A build from the command line** (same pipeline as the Create screen):

```sh
uv run python scripts/build_app.py examples/spike-e/customer-explorer.request.json
```

## Checks

```sh
uv run pytest -q                       # 178 tests; no test calls Claude or AO
uv run ruff check && uv run basedpyright
```

- **Browser suites:** in `tests/browser/` (`npm ci` there first).
- **Phase F kill-switch run:** stop AO first, with `docker compose stop` in
  `vendor/auto-ontology`. Then:

  ```sh
  # Each command runs from the repo root.
  # Removes credentials from the environment, installs the outbound-connection guard,
  # checks that six outbound attempts are refused, then starts the runtime-only server.
  FORMA_RUNTIME_LOG=var/f_run/runtime_log.jsonl uv run python scripts/runtime_offline.py \
    --port 8111 --static frontend/dist --egress-log var/f_run/egress.jsonl
  # In a second shell: the 20 steps, comparing screen and responses.
  (cd tests/browser && FORMA_URL=http://127.0.0.1:8111 FORMA_TAG=killswitch node phase-f.e2e.mjs run20)
  # Every captured response against the reference SQL.
  (cd scripts && uv run python check_captured_runs.py ../tests/browser/artifacts/phase-f/killswitch/report.json)
  ```

  Results and method are in [F-evals.md](docs/evidence/F-evals.md).
- **Reference SQL:**
  - `scripts/f_reference.py` and `scripts/evaluate_trials.py` check apps against
    hand-written reference SQL.
  - `scripts/oracle_customer_explorer.py` does the same for the saved customer explorer.

## Example bundles and traces

- `examples/apps/*.bundle.json` hold the two saved apps: the sales dashboard (Spike D)
  and the customer explorer (Phase E). Each holds the OpenUI program (`ui_source`), the
  admitted query definitions with their provenance, and the validation record.
- `docs/evidence/raw/<stage>/build-*.json` hold the full build traces. Each has the plan,
  every AO answer and its SQL, every check, every Claude call with token counts, and the
  generated program.
- The traces were checked for secrets and local paths before commit:
  - a scan over the whole git history for every value of eight or more characters in
    the local `.env` (the two shorter values are port numbers);
  - a case-insensitive search for user paths and names.

## Licences and attribution

- **Wide World Importers** sample data: Microsoft Corporation, under the MIT License,
  from [microsoft/sql-server-samples](https://github.com/microsoft/sql-server-samples).
  It is used here through the Auto Ontology Eval repository's Postgres port and seed
  script.
- **NVIDIA Auto Ontology** and **Auto Ontology Eval**: NVIDIA Corporation & Affiliates,
  Apache License 2.0. Both are cloned into `vendor/` (gitignored) and used unmodified.
- **OpenUI** (`@openuidev/*`): MIT License.
- **Inter** (The Inter Project Authors) and **Bricolage Grotesque** (The Bricolage Grotesque
  Project Authors), bundled via Fontsource:
  SIL Open Font License 1.1.
- Other dependencies are under their own licences. See `uv.lock` and
  `frontend/package-lock.json`.

Forma's own code is licensed under the Apache License 2.0. See [LICENSE](LICENSE).
