# Phase F: measurement and evaluations

**Results.**

- **Build trials:** 6 independent builds from the two frozen requests.

  | App | Valid | Correct | Usable |
  |---|---|---|---|
  | 1, sales dashboard | 3/3 | 3/3 | 3/3 |
  | 2, customer explorer | 2/3 | 2/3 | 2/3 |

  The one failure is a build-time failure: AO's coverage check read below 1.0 three
  times in a row. No build produced a wrong app.
- **Kill-switch run:** 20 steps across the two saved apps, with AO stopped and outbound
  connections refused inside the runtime process.
  - 145 of 145 browser checks passed. Six more record known limitations of the
    Spike D bundle.
  - All 42 query responses equal the reference SQL.
  - There were 0 model calls, 0 ontology calls and 0 refused connections.

Generation counts as assisted, as in D and E: the ontology carries the corrected Extended
Price description and the certified "Amount Excluding Tax".

The rules were committed before the first trial, in `F-criteria.md` (commit `bdd8444`).
The rules, references and matching code did not change during the series. Raw material
is in `raw/F/`.

## Build trials

The two frozen requests were run 3 times each, alternating between the apps, through
the same `Pipeline` that the builder service runs (`scripts/build_trials.py`). They went
into a separate library, so the product Library is unchanged. Nothing was rerun, and no
code changed during the series. None of the builds asked a clarifying question.

| Trial | Build | Valid | Correct | Usable | Time | Claude cost | AO asks (time) | Agreement per query | Coverage readings |
|---|---|---|---|---|---|---|---|---|---|
| app 1 #1 | `build-7a82df4dcadb` | yes | yes | yes | 174 s | $0.23 | 9 (192 s) | 3/3, 3/3, 3/3 | 1.0 each |
| app 2 #1 | `build-234f030e2366` | **no** | no | no | 154 s | $0.08 | 6 (210 s) | 2/3, 3/3, n/a | 1.0, 1.0, **0.8333 ×3** |
| app 1 #2 | `build-5ddbe2bde48f` | yes | yes | yes | 403 s | $0.23 | 9 (466 s) | 2/3, 2/3, 2/3 | 1.0 each |
| app 2 #2 | `build-6dbb10e855bd` | yes | yes | yes | 364 s | $0.25 | 9 (387 s) | 3/3, 2/3, 2/3 | 1.0; 0.8333 then 1.0; 0.8333, 0.8333, 1.0 |
| app 1 #3 | `build-57da34ebfb31` | yes | yes | yes | 206 s | $0.23 | 9 (234 s) | 3/3, 3/3, 3/3 | 1.0 each |
| app 2 #3 | `build-8ac9d5ac8c06` | yes | yes | yes | 273 s | $0.25 | 9 (309 s) | 3/3, 3/3, 3/3 | 1.0; 0.8333 then 1.0; 1.0 |

- **Claude cost** is at list price (Opus 5.5: $4 / $20 per MTok, $5 for cache writes):
  $1.28 for the six builds.
- **AO time** is summed across asks, two of which run at a time. AO runs on NVIDIA
  hosted models, which are not costed here.
- **Agreement:** "2/3" usually means one of the three asks returned an answer with no
  SQL, so it did not vote, and the other two agreed. This happened 5 times, all in the
  two slowest builds, where single asks took up to 122 s and 171 s. The exception is
  app 2 #1's top-customers query, where one answer returned different values and the
  other two outvoted it, as in E build 3. No dissenting SQL was admitted in any trial.

**Validity.** The failed trial stopped at the coverage gate. The invoices question for
customer 996 read 0.8333 on all three readings. Two other builds also read 0.8333 first
and 1.0 on a later reading. Without E's change to three readings, trials app 2 #2 and #3
would have failed too, and app 2 would have scored 0/3. With three readings it is 2/3.

E's negative control matters here. An out-of-scope question can read 1.0, so this gate
fails answerable questions without screening out unanswerable ones. That is the main
build-time weakness found.

**Correctness** (`scripts/evaluate_trials.py`, results in `raw/F/correctness.json`). In
all five valid trials, every reference was matched by one query at every parameter set
(three ranges, and for app 2 two customers per range), with no unmatched extra queries.

Before the series, the evaluator was checked on the two saved apps:

- each came out correct as itself;
- each came out incorrect when judged as the other app;
- a one-cent change failed the match.

**Usability** (`tests/browser/phase-f.e2e.mjs usability`, results in `raw/F/usability/`).
All five valid trial apps loaded with 0 query errors and 0 OpenUI errors. Picking a
start date through the calendar re-ran their queries with that date. In both customer
explorers, the View button on row 2 re-ran the detail queries for a different customer.

The usability script failed on its first attempt because of two bugs in the script, not
in the apps:

- it stopped waiting before the page's first queries;
- its start date (2016-01-01, with the end at 2016-01-01) emptied the table it then
  needed.

It was fixed (2015-07-01, and waiting for the expected queries) and re-run. The criterion
itself ("picking a new start date") did not change.

All 6 builds also generated their UI on the first validation attempt. No trial needed a
UI repair.

**Cost note.** Every build writes about 19.8k tokens of UI prompt to the cache and reads
none back. The next UI call comes more than 5 minutes later, after the cache has
expired. That adds about $0.02 per build. Either removing the cache breakpoint or using
the 1-hour TTL would fix it. It was left alone during the series.

## Kill-switch runtime run

**Set-up.**

- **AO stopped:** `docker compose stop` in `vendor/auto-ontology`, so `localhost:3000`
  refused connections. It was restarted with `docker compose start` afterwards. No
  volumes were touched.
- **Runtime:** `scripts/runtime_offline.py` starts the runtime-only server (port 8111,
  fresh run log). Before importing it:
  - It removes model and AO credentials from the environment. Only
    `ANTHROPIC_BASE_URL` and `OPENAI_API_KEY` were set in the shell; both were removed.
  - It installs an audit hook that refuses DNS lookups of non-local names and socket
    connects to non-loopback addresses.
  - **Positive control:** it refuses to start unless three outbound attempts are
    refused: HTTPS to `api.anthropic.com`, a resolved connect to `1.1.1.1:443`, and a
    raw connect to `1.1.1.1:443`. All three were refused (`raw/F/killswitch/server.log`,
    `egress.jsonl`).
  - The runtime-only check then confirmed that no builder or model SDK module was
    loaded.
- **Browser:** the browser context refused and counted every request to a host other
  than localhost. It ran in the `Pacific/Kiritimati` timezone (UTC+14), so a date
  off-by-one would show in the query arguments.
- **What the guard does not cover:** it is process-level, not a firewall, and an OS
  firewall rule would need your approval. libpq opens its sockets in C, outside Python's
  audit hook. `scripts/f_sample_connections.ps1` sampled the process's TCP connections
  instead: 62 samples during the run. Every remote address was loopback: browser clients
  on `127.0.0.1`, and the database on `::1:5433`.

**The 20 steps.**

1. Library
2. Open the sales dashboard
3. End date to 2016-04-01
4. Start date to 2016-01-01
5. Refresh
6. End date to 2016-07-01
7. Start date to 2016-06-01 (after the data ends)
8. Reload
9. Back to the Library
10. Open the customer explorer
11. View on row 2
12. Next page of the top table
13. View on row 11
14. End date to 2016-04-01
15. Start date to 2016-01-01
16. View on row 1
17. Next page of the invoice table
18. Reload
19. Back to the Library
20. Reopen the sales dashboard

All date changes went through the real calendar: the year and month dropdowns, then the
day.

**What each step checks.**

- The step sent exactly the expected queries with the expected arguments. Paging sent
  none, and changing a date re-ran only the queries that depend on it.
- 0 OpenUI errors and 0 query errors were on screen.
- The screen matches the responses the page received:
  - every table cell on every page;
  - KPI values, including totals the program computes from invoice rows (compared
    with exact decimal sums);
  - chart tick labels, in order;
  - bar heights and widths in proportion to the values;
  - line-chart points on a straight-line fit of the values.
- `scripts/check_captured_runs.py` then compared every captured response with the
  reference SQL: **42/42 equal**.

**Results** (`raw/F/killswitch/`):

| Measure | Value |
|---|---|
| Browser checks | 145/145 passed, plus 6 known limitations (below) |
| Responses equal to the reference SQL | 42/42 |
| SQL queries (runtime log) | 42, all status 200 |
| Model calls / tokens | 0 / 0. No model SDK in the process, no credentials, no call to a build endpoint. |
| Ontology calls | 0 (AO stopped; no AO client in the process) |
| Outbound attempts refused by the guard during the run | 0 (3 controls before start) |
| Browser requests off localhost | 0 of 87 |
| Server time per query (median / p95 / max) | 59 / 131 / 136 ms, of which the database was 55 / 126 / 132 ms |
| Action to last query response, in-page steps (median / max) | 117 / 215 ms |
| Action to last DOM change, in-page steps (median / max) | 146 / 238 ms |
| Page loads (navigation to last DOM change) | 293 to 515 ms, and 1,299 ms for the cold first Library load |

Median database time per query:

| Query | Median |
|---|---|
| top customers | 99 ms |
| sales by stock group | 94 ms |
| monthly trend | 78 ms |
| total | 63 ms |
| customer invoices | 20 ms |
| customer monthly | 19 ms |

Selecting a customer took 59 to 72 ms from click to response. Changing a date took 112
to 215 ms.

**Known limitations** (the six non-passing checks). They are in the Spike D bundle, which
is immutable:

- **No money formatting (5 checks).** The KPI shows `$53991490.45` and `$13098576.8`,
  because the program builds the text as `"$" + @Round(...)`. The values are exact; the
  formatting drops the trailing zero and the thousands separators.
- **`$0` for an empty range (1 check).** For June 2016, after the data ends, the KPI
  shows `$0` instead of "No data" (`screens/07.png`). The query correctly returns NULL.

Apps built since E use `@FormatMoney`, which shows "No data" for null. All app 2 money
checks matched to the cent.

**Not repeated.** The live data change on refresh was shown in D. The run includes
Refresh and reloads, but the data did not change during it.

## Integration and unit tests

Gap check against the plan's list. Most rows were already covered:

| Area | Tests |
|---|---|
| Definitions | `test_admission.py` |
| Input validation | `test_admission.py` |
| Comparison | `test_shape_majority.py`, `test_run_contract.py` |
| Admission | `test_admission.py`, `test_runtime_guardrails.py` |
| Bundle persistence | `test_runtime_api.py`, `test_builder_api.py` |
| Timeouts and row caps | `test_runtime_guardrails.py`, `test_runtime_api.py` |

The new `test_saved_apps_fixture.py` runs the two saved bundles, exported to
`examples/apps/`, against the fixture:

- every query matches the frozen reference;
- an empty range gives NULLs or no rows, never 0;
- malformed, mistyped, missing and extra inputs are refused before the database.

178 tests pass, and ruff and basedpyright are clean.

## What this does not show

- **Small samples.** Three trials per app is illustrative. App 2's 2/3 rests on a
  coverage check whose full readings for the same question ranged from 0 of 3 (trial
  app 2 #1) to 3 of 5 (E's re-check) within one day.
- **Same-day trials.** All six trials ran within one hour against one ontology state.
  Results may differ with another AO model load, or after the hosted models change.
- **On-screen values in trial apps** (KPIs summed in the program) were checked only for
  the two saved apps. Trial correctness covers query results.
- **Process-level blocking.** The guard runs inside the process, and the DB driver's
  sockets were observed, not blocked.
- **AO's native UI** comparison (optional in the plan) was not done.
