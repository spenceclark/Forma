# Spike A — Auto Ontology and WWI discovery (evidence)

13 Dec 2026. **Gate §9A: PASS (narrowly), with a material semantic caveat.** See the verdict at the end.

## Pinned versions
| Component | Revision |
|---|---|
| NVIDIA/auto-ontology | `1ccef17a375d18c58a846badea900b92220e9ac6` (2026-12-13) |
| NVIDIA/auto-ontology-eval | `10bfb9acfd356bbcbd673d4545c388b6767fc169` (2026-12-11) |
| Business DB image | `pgvector/pgvector:pg17` |
| Forma Python | 3.14.7 (uv-managed) |

Both upstream repos are cloned into `vendor/` (gitignored) and are unmodified.

## A1 — Preflight
- Docker Desktop 29.8.2 on WSL2: 4 CPUs, **3 GB memory** (`%USERPROFILE%\.wslconfig`). The user chose to try with 3 GB before raising it.
- Ports 3000–3003, 5050, 5432, 5433, 5173 and 8100 were all free.
- AO's docs state no RAM or disk requirements. Its Compose file builds two images from source (Python backend, Next.js frontend) and runs them alongside Postgres + pgvector and pgAdmin.

## A3 — Business database
- `infra/compose.yaml` runs `wwi-db` on port 5433, separate from AO's catalog Postgres on 5432.
- Seeded with Eval's `scripts/seed/seed_wwi.py --database-name wideworldimporters --drop`, run from Forma's uv environment with `--with python-dotenv` (the Eval repo's full dependency set isn't needed). Admin DB is `POSTGRES_DATABASE=postgres`.
- **Windows issue:** the first run failed. The script opens CSVs with the locale codepage (cp1252), so `Application.People*.csv` failed to decode (byte 0x81), and the FK step then failed (`cities.lastEditedBy → people`). **Workaround:** `PYTHONUTF8=1`. The seed then succeeded in 20 s, with no upstream change.
- Roles are created by `infra/seed/roles.py` (idempotent; passwords come from `.env`):
  - `ao_reader`: statement timeout 60 s, 20 connections. `forma_runtime`: 5 s, 10 connections.
  - Both: LOGIN, NOSUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, NOINHERIT, `default_transaction_read_only=on`, `idle_in_transaction_session_timeout=30s`, `search_path=pg_catalog`.
  - SELECT on every table and view in `application, purchasing, sales, warehouse, website`. The exception is `application.people(_archive)`, which gets column-level SELECT **excluding** `hashedpassword, logonname, isexternallogonprovider, ispermittedtologon`.
  - PUBLIC loses TEMPORARY/CONNECT on the WWI database, CONNECT on `postgres`, and CREATE on `public`.
- Smoke check as `forma_runtime`:

  | Action | Result |
  |---|---|
  | `count(*)` on `sales.invoices` | allowed, 70,510 |
  | `people.fullname` | allowed |
  | `people.hashedpassword` | denied (insufficient privilege) |
  | INSERT | denied (read-only transaction) |
  | CREATE TEMP TABLE | denied |
  | connect to the `postgres` DB | denied |
  | `pg_sleep(10)` | cancelled by the 5 s timeout |

  Full guardrail tests are Spike C.
- **Open:** a column-level grant means `SELECT *` on `people` fails for both roles. Watch whether AO ingestion trips on it (A5).

## A4 — Fixture profile
| Table | Rows | Date range |
|---|---|---|
| sales.invoices | 70,510 | 2013-01-01 → 2016-05-31 |
| sales.invoicelines | 228,265 | — |
| sales.orders | 73,595 | 2013-01-01 → 2016-05-31 |
| sales.orderlines | 231,412 | — |
| sales.customertransactions | 97,147 | 2013-01-01 → 2016-05-31 |
| purchasing.purchaseorders | 2,074 | 2013-01-01 → 2016-05-31 |
| sales.customers | 663 | |
| warehouse.stockitems / stockgroups | 227 / 10 | |
| sales.customercategories / buyinggroups | 8 / 2 | |

- Money is `numeric(18,2)` (`unitprice, extendedprice, taxamount, lineprofit`). `taxrate` is `numeric(18,3)`. `invoicedate` is `date`.
- **2016 is a partial year (Jan–May).** App defaults must use explicit dates inside 2013-01-01 … 2016-05-31, never `now()`-relative ranges, which would return nothing.
- Reference totals from invoice lines, by invoice year:

  | Year | Invoices | Σ extendedprice | Σ (extendedprice − taxamount) | Σ lineprofit |
  |---|---|---|---|---|
  | 2013 | 18,767 | 52,563,272.64 | 45,707,188.00 | 22,768,352.25 |
  | 2014 | 20,303 | 57,418,916.89 | 49,929,487.20 | 24,828,462.45 |
  | 2015 | 22,250 | 62,090,220.81 | 53,991,490.45 | 26,957,600.65 |
  | 2016 | 9,190 | 25,971,029.11 | 22,633,175.55 | 11,174,765.55 |

- "Sales" is ambiguous (incl. vs excl. tax, invoiced vs ordered, profit). This is exactly the kind of definition the builder must ask about, or take from the ontology, and never choose silently (§5).
- Possibly sensitive (synthetic) columns: people email/phone/photo, supplier bank fields, addresses. Only the credential-shaped columns are excluded for now.

## Eval gold questions relevant to the demo apps
There are 41 WWI questions with gold SQL in `datasets/wideworldimporters/evaluation.json`. Useful ones:
- [27] month with the most invoices;
- [32] invoices in May 2014;
- [37] top 100 customers by cumulative transaction amount;
- [12] average order value by customer category.

**Caution:** the gold SQL is not uniformly trustworthy. [6] "total revenue Q1 2013" inner-joins `orderlines` to `specialdeals`, which drops every line without a deal. We write our own reference SQL for app metrics rather than treating gold SQL as truth.

## A5 — AO deployment (in progress)
- `scripts/ao_env.py` renders `vendor/auto-ontology/.env` from upstream's `.env.example` and overrides only 10 keys:
  - the passwords and `AUTH_SECRET`;
  - `CONNECTION_STRINGS=postgresql://ao_reader:…@host.docker.internal:5433/wideworldimporters`;
  - the NVIDIA key for all five model triplets.
- Models are the upstream defaults (hosted NIM).
- Build: `docker compose up -d --build` in `vendor/auto-ontology`. Log in `var/ao_build.log`.
- **First build:** images built in 275 s with no out-of-memory failure under 3 GB, but both migration containers failed:
  - `auto-ontology-migrate` exited 127: tini could not exec `/usr/local/bin/entrypoint.sh`.
  - `frontend-migrate` exited 2: `prisma/migrate.sh: set: Illegal option -`.
- **Cause (Windows):** the global `core.autocrlf=true` checked shell scripts out with CRLF line endings.
- **Fix:** `git config core.autocrlf false` *locally* in both vendor clones, then re-checkout (`git rm --cached -r . && git reset --hard`). The working tree now matches upstream byte for byte. Anyone reproducing this on Windows must clone with `-c core.autocrlf=false`.
- **Second build:** succeeded in 155 s (cached). Migrations completed, and the backend, ingestion service and frontend were all healthy.
  - Memory at idle: backend ~450 MB, ingestion ~420 MB, frontend ~170 MB, AO Postgres ~55 MB, wwi-db ~45 MB. The 3 GB VM has been enough so far.
  - pgAdmin (optional) crash-loops with `exec /entrypoint.sh: exec format error`, even though its image is `amd64 linux`. It isn't needed, so it was not investigated.
- **Startup ingest** (because `CONNECTION_STRINGS` is set) succeeded through `ao_reader`:
  - 49 tables, 547 columns and 596 embedding rows in 11.3 s, with about 20 calls to NVIDIA embeddings and no warnings or errors.
  - The column-level grants on `application.people` did not break ingestion.
  - 49 vs 51: our schemas hold 48 tables plus 3 `website` views. Which relations AO included is still to be checked.
- **Semantic compilation is disabled by default.** The log says "compilation disabled; scheduler idle (enable it in Settings → Management)". The admin-only API toggle is `PUT /api/configurations/semantic-compilation`; status is `GET /api/semantic-compilation/status`.

### Semantic compilation
- Enabled through the public API with the fixed token: `PUT /api/configurations/semantic-compilation {"enabled": true}`, which also triggers a run. Waited with `scripts/ao_compile.py`, which polls `GET /api/semantic-compilation/status`.
- **Result: success in 404 s** (status shows `last_success_at` set and no failure).
  - The log summary reads: "49 table(s), 0 term family(ies), 0 extension table(s), 82 semantic FK edge(s), 17 unmatched FK column(s) attached, 0 SqlAttribute(s), 0 bridge table(s), 465 ColumnAttribute(s) described".
  - Rerank was never called, because no bridge tables were found. So the NVIDIA rerank dependency didn't matter here.
  - "No terms with associated SQL queries — skipping SqlAttribute suggestion" means there are **no curated metric definitions** (e.g. "sales") in the ontology. Business semantics come only from column descriptions and FK edges.
  - One non-fatal FK probe failed: `customers.cityname -> cities_archive.cityid` (UndefinedFunction).
- **Observability gap:** the ingestion log shows 221 `POST …/v1/embeddings` lines and no chat-completion lines, although 465 column descriptions imply many LLM calls. AO's chat-model calls aren't visible in its logs at the default level. Call counts and cost for the chat roles must come from NVIDIA's usage page, or from a pass-through proxy if §12 needs them per stage.
- Memory stayed under ~1.2 GB for the whole AO stack throughout. No 429s or 5xx.

## A7 — REST client with a fixed token
- The user minted the token once in the UI (user menu → API Tokens) and stored it as `AO_API_TOKEN` in `.env`.
- All calls go to the public gateway on `:3000` with `x-api-key`. Internal ports 3001/3002 were never used.
- Client: `backend/forma/builder/ontology_adapter.py`. It uses httpx, parses SSE, keeps every raw event, and stores results as Pydantic models.
- The token works for admin actions (the compilation toggle), status, terms, column attributes and `/api/chat/completions`. MCP/OAuth was not used.

## A8 — Observed `result` event shape
- Event types seen: `step` ×4, `sql` ×1, `result` ×1, then `[DONE]`. No `charts` event, because no `conversation_id` was sent.
- `result` = `{type, target_db, answer}`. **`target_db` is present** (`"wideworldimporters"` on every answer), which is enough to route the SQL to the right source.
- `answer` = `{response, sql_code, sql_columns, custom_analyses_used, sql_response_from_db, sql_is_snapshot, thoughts}`.
  - `sql_columns` was `[]` and `custom_analyses_used` was `[]` throughout; `sql_is_snapshot` was `false`.
  - `sql_response_from_db` is a list holding **one JSON string** of rows. In it, **money is a JSON float** (e.g. `4401699.25`) and **dates are UTC timestamps** (`2015-01-01T00:00:00.000Z`).
- **So AO's rows are unusable as authoritative data:** they lose decimal precision and turn dates into timestamps. Forma must always re-execute the SQL itself (plan §7.4 already says so).
- All five SQL statements were a single schema-qualified `SELECT`, sometimes with a CTE. No multi-statement or non-executable SQL was seen in this small sample.

## A9 — Independent re-execution and correctness
Script: `scripts/spike_a_ask.py`, questions and reference SQL in `examples/spike-a/questions.json`, raw per-question output in `docs/evidence/raw/A/`.

Each answer's SQL was re-executed as `forma_runtime` and compared as a full multiset (not AO's sample) against independent references, allowing column projection and permutation, exact or rounded to 2 dp.

| Q | Question (abridged) | AO latency | Re-exec | Outcome |
|---|---|---|---|---|
| 1 | Total invoiced sales **excl. tax**, 2015 | 21.6 s | 28 ms | **Wrong:** `SUM(extendedprice)` = incl. tax (62,090,220.81 vs 53,991,490.45). Column labelled `total_excl_tax`. |
| 2 | Sales excl. tax **by stock group**, 2015 | 20.3 s | 38 ms | **Wrong for the same reason** (equals the incl.-tax per-group sum). The many-to-many join was handled the same way as the reference (each item counted in each of its groups). |
| 3 | Invoices for Wingtip Toys (Cadogan, PA), May 2015, total excl. tax | 35.7 s | 3 ms | **Wrong for the same reason.** Customer resolved to a stable ID (`customerid = 437`), which is good. |
| 4 | Monthly invoiced sales excl. tax, 2015 | 62.2 s | 50 ms | **Correct.** Used `customertransactions.amountexcludingtax`, a different source, with identical monthly totals. |
| 5 | Eval gold Q37: top 100 customers by cumulative transaction amount | 21.4 s | 36 ms | **Correct up to ties.** It groups by name rather than ID (names are unique, so harmless). Only 39 customers are above 0.00; the other 61 "top" rows are arbitrary picks among 224 customers tied at 0.00. The gold question itself is ill-posed. |

**Root cause of Q1–Q3:** compilation generated the description "Extended Price: The total price of the line item calculated as quantity multiplied by unit price." The data contradicts it: `extendedprice = round(quantity*unitprice + taxamount, 2)` on **all 228,265** invoice lines, and on **0** rows does it equal `quantity*unitprice`. One wrong generated column description produced three confidently mislabelled answers. AO never asked a clarifying question, although "sales" is ambiguous.

## A6 — Native-UI baseline
- Asked Q4 ("Show monthly invoiced sales excluding tax for 2015.") in AO's chat UI. Screenshot: `img/A-native-ui-monthly-2015.jpg`.
- **The UI produced different SQL from the REST call minutes earlier:** `SUM(il.extendedprice) … WHERE EXTRACT(YEAR FROM i.invoicedate) = 2015`, explained as "extended price (invoiced amount before tax)". That is **wrong**, while the REST answer to the same question was right. **AO is not deterministic across runs**, and the bad description makes the outcome a coin flip.
- What the native UI offers: prose explanation, SQL, a static line chart, "Show Data" and CSV export. There are **no filters, parameters, date controls, refresh or drill-down**; a new question means a new 20–60 s agent run. This is the baseline Forma's generated apps should improve on.

## Verdict — gate §9A
**Pass condition:** "At least two meaningful queries have correct, independently executable SQL and enough provenance to route them to the intended source."

- **Met.**
  - Q4 and Q5 are correct.
  - All five statements executed independently under the restricted runtime role, in 3–50 ms.
  - Every answer carries `target_db`.
- **Caveat (material):** 3/5 answers in this run, plus the UI run of Q4, were wrong because of a single wrong auto-generated column description, mislabelled as the measure the user asked for. Consequences for the plan:
  1. **Spike C/D must not trust AO's semantics blindly.** Original-vs-parameterised equivalence (§7.4) would *pass* a wrong query. Only independent reference SQL caught this. For the demo apps, every metric gets hand-written reference SQL, and the builder records which metric definition it used as an assumption shown in the inspection panel.
  2. **Run-to-run nondeterminism:** the same question gave correct SQL once and wrong SQL once. The builder must treat AO output as a candidate to validate, never as ground truth. Build trials (§12) should expect variance.
  3. **One manual ontology correction is the obvious fix:** edit the Extended Price description, or certify a "Sales (excl. tax)" metric. That counts as "manual terminology correction" effort (§12) and turns generation into "assisted". It is not yet done, pending a decision.
- **Model-call accounting:** AO's chat-model calls aren't visible in its logs (only the 221 compile-time embedding calls are). Per-stage counts need NVIDIA's usage page or a proxy.

## A10 — After one manual ontology correction (user-approved)
**Correction.** The Invoice Line → Extended Price column attribute was patched through the public API (`PATCH /api/terms/{term_id}/column-attributes/{attr_id}`, fixed token) and certified.
- New description: "Line total INCLUDING tax: quantity x unit price + tax amount (tax amount = quantity x unit price x tax rate / 100). For amounts excluding tax use extendedprice - taxamount, which equals quantity x unit price."
- All three identities were verified on 228,265/228,265 invoice lines before writing.
- The PATCH response body was empty-shaped, but reading it back showed the new description, `certified: true` and `review_status: current`.
- **From here on, generation is "assisted" (§9D):** one manual terminology correction, about 10 minutes of effort.

**Re-asked twice** (`--label after-fix-1`, `after-fix-2`; raw output in `raw/A/after-fix-*/`). Q5 is judged tie-aware: its non-zero rows must equal gold's 39 non-zero rows.

| Run | Q1 total | Q2 by group | Q3 customer | Q4 monthly | Q5 gold 37 | Correct |
|---|---|---|---|---|---|---|
| Before fix | ✗ incl. tax | ✗ incl. tax | ✗ incl. tax | ✓ | ✓ | 2/5 |
| After fix, run 1 | ✓ (`customertransactions.amountexcludingtax`) | ✓ (`quantity*unitprice`) | ✓ (`amountexcludingtax`) | ✗ `extendedprice` | ✓ | 4/5 |
| After fix, run 2 | ✗ `extendedprice` | ✗ `extendedprice` | ✗ `extendedprice` | ✗ `extendedprice` | ✓ | 1/5 |
| UI, before fix | — | — | — | ✗ `extendedprice` | — | — |

Across all runs, the tax-sensitive questions (Q1–Q4) were right 1/4 before the fix, then 3/4 and 0/4 after it. Latency varied too: 14–102 s per question.

**Findings**
1. **A certified correction to a column description is necessary but not sufficient.** AO used the corrected semantics in one run and ignored them in the next. Every wrong answer still labelled its column "excl. tax".
2. **AO's output is a candidate, not an answer.** Forma's builder must (a) validate each candidate against an independent check and (b) re-ask within a bounded budget when the check fails. Spike C's admission checks must include semantic reference checks, not only original-vs-parameterised equivalence, which would pass every wrong query here.
3. **Unused levers to test next (Spike C/D)**, in increasing ontology effort:
   - The chat API's `evidence` request field lets the builder pass the metric definition with the question (Eval's gold questions use it).
   - A certified **SqlAttribute** (a metric defined as SQL on the term), rather than only a column description. Compile found none, so none exist yet.
   - The Eval dataset's `custom_analyses.json`, which AO reports in `custom_analyses_used`.
4. Q5 was right in all three runs, and the tie at the cutoff makes it ill-posed as a gold check.

## Totals (Spike A)
| Item | Value |
|---|---|
| Image build (first / cached) | 275 s / 155 s |
| WWI seed | 20 s |
| Startup ingest | 11.3 s (49 tables, 547 columns, 596 embeddings) |
| Semantic compile | 404 s, 0 failures, 0 rate limits |
| Question latency (REST) | 20–62 s per question |
| Re-execution latency (`forma_runtime`) | 3–50 ms |
| Peak AO stack memory | ~1.2 GB (3 GB VM was enough) |
| Manual interventions | Windows: `PYTHONUTF8=1` for the seed, `core.autocrlf=false` for the vendor clones. One UI sign-in to mint the token. No ontology edits. |
