# Spike D: end-to-end vertical slice

**Result: PASS, with assisted ontology.** One natural-language request became a saved,
working three-query dashboard. Nobody wrote its SQL or its UI. The saved app then ran
against live data, and showed a change made outside the app, while Auto Ontology was
stopped and the runtime had no model keys and no model SDK loaded.

"Assisted" here has the same meaning as in Spikes A and C. Two changes were made to
the AO ontology before this build, both by hand and both on the user's approval:

- the corrected Extended Price description (Spike A);
- the certified SqlAttribute "Amount Excluding Tax" on Invoice Line (Spike C, lever 3).

Neither was made for this request. The discovery, parameterisation and UI code names
no term, attribute or table. The planner's prompt did, though, as built: its
date-range template read "for invoices dated from …", and its example of a business
definition was "excluding tax". These are the exact words of this request, and the
planned questions reproduce the template. The request supplies both terms itself, so
the result probably does not depend on this. The template is now domain-neutral
("for <records> dated from …", in the user's words) for the next app. Nothing was corrected by hand during or after the build. This first build was
the only build, with no retries and no prompt changes.

Raw material is in `raw/D/`:

- `build-0faad8f73126.json`: the full build evidence (plan, every AO answer, every check,
  every Claude call, the UI program);
- `build_d_1.log`: the console output of the build;
- `runtime_log.jsonl`: every runtime query execution;
- `screens/`: three screenshots.

## The request

`examples/spike-d/request.json`, written before the first build and not changed:

> Build me a sales dashboard for invoiced sales excluding tax. Let me pick a date range,
> starting with calendar year 2015. Show the total for the range, a monthly trend, and a
> breakdown by stock group.

The spec's demo request also asks for top customers. That part was left out on
purpose: Spike C's Q3 showed AO resolves customers inconsistently (595 against 437
customers). The customer explorer is a later app.

## Pipeline as built

| Stage | Module | Model | Deterministic checks |
|---|---|---|---|
| Plan | `builder/plan.py` | Claude, structured output | 1 to 5 queries, unique snake_case ids; a clarifying question when a business definition is ambiguous |
| Discover | `builder/discover.py` | AO (NVIDIA models inside AO) | Coverage must be 1.0. The question's certified SqlAttributes are passed in AO's `evidence` field. 3 asks, 2 at a time. Each answer must pass the allowlist and execute. Majority by result values (`compare.majority`). |
| Parameterise | `builder/parameterise.py` (Spike C) | Claude | Admission from Spike C. New: result rows must convert to the declared output types (`queries/shape.py`). |
| UI | `builder/generate_ui.py` | Claude | `openui-cli validate`. New: every query used, every Query argument bound to a `$variable`, each variable starting at the admitted default. Up to 2 repairs. |
| Store | `applications/store.py` | none | SQLite. Drafts and apps are insert-only (UPDATE triggers abort). Publish is one transaction. Query ids are unique per app. |
| Runtime | `api/runtime.py`, `python -m forma.api --runtime-only` | none | Serves contracts and the UI program, never SQL. Body is `{params}` only. Concurrency limit, structured errors, run log, CSP. |

### Generic evidence lookup

Discovery does not know about "Amount Excluding Tax". For each planned question it
calls AO's coverage check, keeps the candidates labelled `SqlAttribute`, fetches each
one, and passes the certified ones' descriptions and expressions as evidence. All
three questions found `Invoice Line.Amount Excluding Tax` this way.

## Build record (build-0faad8f73126)

The build took 240 s wall clock and produced draft `draft-20301d11`. The planner raised
no clarifying question, so the clarification path was not exercised. It recorded two
assumptions: amounts are line amounts before tax by invoice date, and stock groups
overlap.

| Query | AO asks usable | Agreement (recomputed) | Discovery | Parameterise | Rows (2015) |
|---|---|---|---|---|---|
| `total_sales` | 3/3 | 3 of 3 | 36.2 s | admitted, 1 attempt | 1 |
| `monthly_sales_trend` | 3/3 | 3 of 3 | 37.1 s | admitted, 1 attempt | 12 |
| `sales_by_stock_group` | 3/3 | 3 of 3 | 117.2 s | admitted, 1 attempt | 9 |

Agreement was not recorded by the build: `majority` returns the same index for 2 of 3
as for 3 of 3. It was recomputed afterwards by re-running the 9 stored answers on the
reverted fixture and comparing `value_signature`s, and every question was 3 of 3.
`Discovery` now records each answer's agreement count. The answers differed in table
aliases, column aliases, join order and, in one case, `IN (subquery)` against a join,
but agreed on values. All admitted queries use `extendedprice - taxamount` on
invoice lines, with `>= $1 AND < $2` on the invoice date.

The UI program passed validation on the first attempt with 0 errors, 0 warnings and
0 unchecked expressions. Without being asked, the generator turned the
parameteriser's overlap note into an on-screen callout: stock group totals can add up
to more than total sales. They do: the 9 groups sum to 86.5M against a total of 54.0M.

### Build-time calls (recorded separately from runtime)

| Calls | Count | Input tokens | Cache write | Output tokens | Model time |
|---|---|---|---|---|---|
| Claude `claude-opus-5-5` (plan 1, parameterise 3, UI 1) | 5 | 10,503 | 19,429* | 4,391 | 39.3 s |
| AO `/api/ask` | 9 | n/a | n/a | n/a | 312.0 s summed, 88.7 s slowest |
| AO coverage check, SqlAttribute GET | 3 + 3 | n/a | n/a | n/a | not timed |
| `openui-cli` (prompt, validate) | 2 | n/a | n/a | n/a | 9.6 s |

\* The UI stage's system prompt (the OpenUI library prompt plus 3 tool specs, 49,214
characters) carries a `cache_control` breakpoint. The build's telemetry counted only
`input_tokens`, which leaves out cache writes. The 19,429 figure comes from a
`count_tokens` call on the same prompt, rebuilt afterwards. `telemetry.py` now records
cache writes and reads for future builds. With no repairs, the cache write cost 25%
extra and saved nothing. At list price the build cost about $0.23 of Claude.

AO's internal NVIDIA model calls are not visible from outside AO. The AO figures
above are wall-clock times of the REST calls, not model counts or tokens.

## Preview, save, reopen

1. **Preview.** The preview server (`python -m forma.api`, drafts visible) served the
   production build in `frontend/dist`. `/?app=draft-20301d11` rendered with 0 query
   errors and 0 OpenUI errors (`screens/1-preview-draft-2015.jpg`).
2. **Controls.** In the browser, the range was changed to 2016-01-01 to 2016-04-01.
   All three queries re-ran with the new parameters, and the total showed
   13,098,576.80 (`screens/2-preview-q1-2016.jpg`).
3. **Save.** `scripts/publish_app.py draft-20301d11 sales-dashboard` copied the draft
   to an immutable app row in one transaction.
4. **Reopen.** The runtime-only server listed only `sales-dashboard`; the draft was
   hidden, and its bundle returns 404 in this mode. The app opened and ran.

### Values against independent oracles (admin role, separate SQL)

| Check | App | Oracle |
|---|---|---|
| 2015 total | 53,991,490.45 | 53,991,490.45 (invoice lines and customer transactions) |
| Q1 2016 total | 13,098,576.80 | 13,098,576.80 |
| Sum of the 12 monthly rows | 53,991,490.45 | equals the total |
| 9 stock-group rows | match | per-item sums joined to groups, 9/9 equal |

## Kill switch

- **AO stopped.** `docker compose stop` stopped all of AO's services in
  `vendor/auto-ontology` (not `down`; no volumes touched), and
  `http://localhost:3000` refused connections.
- **Model access not used, rather than blocked.** The runtime was started with
  `ANTHROPIC_*`, `OPENAI_API_KEY`, `NVIDIA_API_KEY` and `AO_API_TOKEN` unset; of these,
  only `ANTHROPIC_BASE_URL` and `OPENAI_API_KEY` were set in the shell. The real keys
  are still in `.env` next to the process. `RuntimeSettings` reads only the WWI
  connection fields from it. Outbound traffic was not firewalled. The proof is the
  missing model code (next bullet) plus loopback-only traffic (below).
- **No build modules.** `--runtime-only` refuses to start if `forma.builder` or
  `anthropic` is in `sys.modules`. It started and printed the confirmation line. A test
  checks the same in a fresh interpreter (`test_runtime_api.py`).
- **Result.** The saved app loaded and ran all three queries with 0 errors. With AO
  stopped, the interaction was Refresh in the browser plus API runs with other
  parameters (December 2015) through curl. The date pickers were exercised in preview
  with AO running, not under the kill switch
  (`screens/3-runtime-only-ao-stopped.jpg`).
  - Browser: every resource and API request went to `http://localhost:8101`. The
    production build does contain outside URL strings:
    - OpenUI react-ui's Google favicon fetcher (`www.google.com/s2/favicons`), used by
      components this app's library does not include;
    - a picsum.photos example in OpenUI's prompt text;
    - react.dev error links and XML namespaces.

    None was requested, and the CSP (`connect-src 'self'`, `img-src 'self' data:`)
    would block them.
  - Server: its TCP sockets were the loopback listener, the event-loop self-pipe and
    closing loopback client connections. Database connections are opened per run, so
    this snapshot proves no persistent outside connection, not the absence of every
    connection.

AO was restarted afterwards with `docker compose start`, and the coverage API answered
again. pgadmin was already crash-looping before the kill switch and was left as it was.

## Live data change

`scripts/fixture_change.py` runs as the database owner, outside the app. It cloned the
largest 2015 invoice (47985) to invoice 9000001, dated 2015-12-15, with its 4 lines and
its customer transaction. It writes to every table the admitted SQL reads.

| Step (AO still stopped) | Total 2015 | December 2015 |
|---|---|---|
| Before | 53,991,490.45 | 4,458,811.25 |
| After `apply`, Refresh in the browser | **54,020,179.05** | **4,487,499.85** |
| Difference | +28,688.60 | +28,688.60 |
| After `revert` | 53,991,490.45 | 4,458,811.25 |

The fixture's own status query matched the app at each step. The same runtime refused
a run request with an added `sql` field (422, `invalid_request`).

## Runtime record (separate from build)

There were 18 query executions in `raw/D/runtime_log.jsonl`, all HTTP 200: 9 against
the draft in preview and 9 against the saved app. Database time had a median of 58 ms
and a maximum of 113 ms. There were no model calls or AO calls at runtime.

The 422 above is not in the run log, because body validation rejects the request
before the route runs. Only the server's access log has it.

## Findings

1. **An empty range shows "$0".** With an empty range, SQL `SUM` returns one row
   containing NULL, and the program renders it as `"$" + @Round(null, 2)`, which shows
   "$0". It should say there is no data. The fix belongs in the UI rules or the output
   contract (nullable aggregates), not in this app.
2. **Numbers are unformatted.** The total shows as `$53991490.45`, with no thousands
   separators. The currency symbol is the generator's assumption; WWI amounts are USD.
3. **The calendar opens on today's month** (December 2026), not the selected date,
   which makes picking 2015 dates take several clicks. This is a DatePicker default.
4. **Discovery time is mostly AO.** 312 s of ask time came from 9 asks, and the slowest
   question took 117 s even with 2 asks running at once. Claude took 39 s in total.
5. **Save is a script, not a button.** The preview UI has no Save button, and a write
   endpoint in the runtime was avoided on purpose. Product work (E) should add Save to
   the builder service, not to the runtime.

## Not exercised by this build

The build passed every gate on the first attempt, so these paths have never run
against live AO or Claude:

- the planner's clarifying question;
- discovery failing (coverage below 1.0, or no majority);
- the parameteriser's re-ask loop inside `build_app.py` (it ran in Spike C as a
  separate step);
- UI repair after a validation error.

The UI binding gate's three failure cases (unused query, literal argument, wrong
initial value) now have offline tests (`tests/test_ui_bindings.py`).

Spike C left two endpoint rows partial. Both are now closed on the real route
(`test_runtime_api.py`): a 300 ms limit cancels a cross join and returns 504
`query_timeout`, and a 7-row cap returns 7 rows with `truncated: true`.

## Against the Spike D checklist (spec §9)

| Item | Status |
|---|---|
| One natural-language dashboard request | Done, frozen in `examples/spike-d/request.json` |
| Discover via AO, parameterise, validate, generate OpenUI from tool specs | Done, no manual step |
| Preview in the generic renderer, save the bundle and reopen it | Done (Save by script) |
| Disable AO and model access, then run and interact with the saved app | Done for AO (stopped). Model access shown unused, not blocked: env keys unset, no model code loaded, loopback-only traffic. Interaction under the kill switch was Refresh plus curl. |
| Live data changes reflected on refresh, through a change outside the app | Done, then reverted |
| Build and runtime calls, timing and errors recorded separately | Done, with the cache-token gap noted and fixed |

**Pass condition.** The app was generated without hand-written queries or
domain-specific UI, and it works with live data while AO is stopped and no model code
or key is in the runtime process. No manual correction was made during the build. Generation counts as
assisted because of the two earlier ontology changes, which this note names.
