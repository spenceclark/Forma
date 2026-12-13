# Phase E: product screens and the second app

**Result: done, with assisted generation.** The three generic screens work. Library,
Create and Run are built on the builder service, and the Run screen has a read-only
inspection drawer. App 2, the customer explorer (master-detail), was generated through
the Create screen from a frozen request. Its saved app matches independent reference SQL
on 15 of 15 result sets.

"Assisted" has the same meaning as in A, C and D: the ontology carries two hand-made
changes, the corrected Extended Price description and the certified "Amount Excluding
Tax". Nothing in app 2's queries or UI was written or corrected by hand.

The first build of app 2 succeeded on the third attempt with the request unchanged.
Builds 1 and 2 failed, and each failure led to a pipeline change: one to the coverage
preflight, one to how the selection reaches the parameteriser. These are changes to
the builder, not to the app, and both are below with their evidence. They still mean
app 2 needed two pipeline fixes before it could be generated, so this is 1 success in
3 attempts, not a measure of reliability. The build trials (3 per app) are Phase F.

Raw material is in `raw/E/`:

- three `build-*.json` files, one per attempt;
- `oracle_customer_explorer.txt`, the reference comparison;
- `screens/`, six screenshots.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Pipeline | `builder/pipeline.py` | The D script turned into a library. It emits stage events (planning, discovering, preparing, building, validating, done or failed) and records them in the build evidence. `scripts/build_app.py` now wraps it. |
| Master-detail | `pipeline.py`, `plan.py` | The planner marks a detail query `selected_from` a master query and writes `{selected}` where the id goes. After the master is admitted, the pipeline runs it at its defaults and takes the single integer `*id*` column from the first row. That concrete id goes into the detail question and is always passed as a control. The detail query's input that defaults to the id becomes the selection, and the UI must start its `$variable` there. |
| Builder service | `api/builder.py`, builder mode only | One build at a time, in a thread, with state readable by GET (a reload re-attaches). Events stream over SSE. One clarification round, recorded as `clarification_source: "user"`. Save publishes in one transaction; Discard inserts into a `discards` table, so the store stays insert-only. |
| Inspect | `GET /api/apps/{id}/inspect` | The request, assumptions, each query's ontology question, coverage, certified definitions and agreement. SQL is included only outside runtime-only mode. |
| Library | `screens/Library.tsx` | Published apps only, as cards with name, description, date and dataset. New appears only in builder mode. |
| Create | `screens/Create.tsx` | The request, five progress steps, the clarifying question, the failure reason, and a live preview against the real execution API. Save stays disabled until every query has returned with no query or OpenUI errors; Discard is always available. |
| Run | `App.tsx`, `screens/AppView.tsx` | The generic renderer, a drawer showing how the app was built, and diagnostics. |
| Formatting | `runtime/library.ts` | `@FormatMoney` and `@FormatNumber` are added as library functions: thousands separators, and "No data" for null or missing values, never 0. Display only; values stay exact decimal strings in results. |
| Bundle v1 | `applications/store.py` | Adds `original_request` and `assumptions` (spec §6). Both have defaults, so the D bundle still loads unchanged. |

All of these are generic. Nothing in them names a customer, metric or table.

## App 2: customer explorer

The request is in `examples/spike-e/customer-explorer.request.json`. It was committed
before the first build and typed into the Create screen verbatim (301 characters,
checked) for all three builds:

> Build me a customer explorer for invoiced sales excluding tax. Let me pick a date
> range, starting with calendar year 2015. List the top 20 customers by sales in that
> range. When I pick a customer, show that customer's monthly sales and their invoices
> in the range, with each invoice's date and amount.

Customer resolution was Spike C's unresolved failure: a name resolved to the wrong id.
This design never asks AO to resolve a name. The detail questions carry the customer id
taken from the master query's own result.

### Builds

| Build | Outcome | Time | Claude calls | AO asks | What happened |
|---|---|---|---|---|---|
| 1 `build-7fd2a9f08680` | failed | 125 s | 3 | 6 | `customer_invoices` coverage read 0.8333, so the question was never asked. The Create screen showed the reason (`screens/2-…`). |
| 2 `build-2379f19ee4f9` | failed | 223 s | 4 | 9 | All 3 queries were admitted, 3 of 3 each. The planner listed only "date range" as the detail queries' control, so the parameteriser kept `customerid = 996` as a literal. The selection check refused the build: no input defaults to 996. |
| 3 `build-89635d1dc3ad` | draft, saved | 268 s | 5 | 9 | Agreement 2 of 3 for `top_customers`, 3 of 3 for the others. Coverage readings were [1.0], [1.0] and [0.8333, 1.0]. The UI passed validation on its first attempt. |

**Change after build 1: the coverage preflight.** The same questions were re-checked 5
times. The top-customers question read 1.0 every time. The two customer-specific
questions read 1.0 in 3 of 5 and 0.8333 in 2 of 5, and the low readings named no
uncovered entity. With one reading, each of those questions fails about 40% of the
time. Coverage is now read up to 3 times and passes on the first 1.0. Every reading is
recorded, and build 3 needed the second one once.

This loosens a gate, and it is a judgement call. A negative control after the change
shows the gate was weak to begin with:

| Out-of-scope question | 5 readings |
|---|---|
| Each employee's annual salary by department | 0.0 ×5 |
| Each customer's credit score and net promoter score | 0.6667 ×5 |
| Daily temperature in each delivery city during 2015 | 1.0, 1.0, 1.0, 0.6667, 1.0 |

WWI has no weather data, yet the temperature question passes coverage on most single
readings, and almost always with three. Coverage only screens out some questions.
Correctness rests on agreement, admission, the parameteriser's probe and the reference
checks below, not on coverage.

The inspection drawer shows only the final coverage reading, so `customer_invoices`
shows 1.0 there. The 0.8333 that came first is only in the build JSON.

**Change after build 2: the selection is always a control.** When a query has
`selected_from`, the pipeline adds the selected id to the parameteriser's controls,
whatever the planner listed (test: `test_the_selected_id_is_always_a_control`). The same
commit (e50c164) also changed the planner prompt: a master-detail query must now list
the selected item among its controls. So build 3 ran on a changed planner prompt as
well as a changed pipeline. The
gate that stopped build 2 is the selection check: the detail query must have an input
whose default is the selected id. It worked as intended. Without it, build 2 would have
shipped an app that always shows customer 996.

**The dissenting answer in build 3.** Ask 1 of `top_customers` took customer names
from `sales.customers_archive`, the customer history table. It used the latest version
of each customer and an inner join, and returned a different top 20: the first is 874
Daniel Martensson at 129,160.35, so the join drops customers that the current table
keeps. Asks 2 and 3 used `sales.customers` and agreed with each other, and that
majority was admitted. Majority voting caught a wrong answer here. The parameteriser's own assumptions record the business choice AO's answers
made: "Sales are attributed to the customer recorded on the invoice". That choice
matters. Grouped by bill-to customer, the top two would be ids 401 and 1, "Wingtip Toys (Head
Office)" and "Tailspin Toys (Head Office)" (names checked), at about 16.6M each, instead of 996 at 149,631.70. The planner did not
ask about it, and it is visible in the inspection drawer.

Cost of the three builds at list price: about $0.07, $0.11 and $0.25 of Claude. Build 3
includes a 19,844-token cache write for the UI prompt, now counted by the telemetry.

### The generated app

There are 3 queries. Each takes `start_date` and `end_date` (exclusive); the two detail
queries also take `customer_id`.

- **Top 20 table.** Has a View button per row that sets `$customerId`, which starts at
  996, the master's first row.
- **Selected customer.** The name, looked up with `@Filter` on the top rows (falling
  back to "Customer ID n" when the customer is not in the current top 20), a total and
  an invoice count.
- **Monthly bar chart and invoice table.**

Amounts use `@FormatMoney` (`$149,631.70`).

- **Preview** (Create, builder mode): every query loaded with 0 errors, so Save was
  enabled (`screens/3-…`). Clicking View on Knut Svensson re-ran both detail queries,
  and the total showed 143,589.50 (`screens/4-…`).
- **Save** published it as `customer-explorer-invoiced-sales-excluding-tax-a8ff`, and
  the browser moved to its Run screen.
- **Runtime-only** (`--runtime-only`, port 8102): the Library lists both apps and has no
  New button (`screens/1-…`). The app runs with 0 errors (`screens/5-…`). The drawer
  shows the request and assumptions. The whole `/inspect` response in runtime-only mode
(9,298 bytes) has no `sql` field and no SQL text.

### Against independent reference SQL

`scripts/oracle_customer_explorer.py` sends each query through the runtime API and
compares every row with SQL written by hand, run as the admin role. It covers three
date ranges (2015, Q1 2016, June 2013). For each range it compares the top 20 in order,
then the monthly and invoice queries for the first and twentieth customer.

**Result: 15 of 15 result sets equal** (`raw/E/oracle_customer_explorer.txt`).

The selected-customer total and invoice count are not separate queries. The program
computes them from `customer_invoices` rows (`@Sum`, `@Count`), so the oracle covers
them only indirectly, through equal rows. On screen they were checked by eye for two
customers: 996 (149,631.70 and 37 invoices) and 820 (143,589.50). They cannot be cut
short by the row limit. `customer_invoices` allows 500 rows, and no customer has more
than 144 invoices across the whole dataset.

The admitted top-20 query orders by amount only, with no tie-break, so a tie at rank 20
could make it differ from the reference's ordering. There was no tie in these ranges.

## Tests

164 tests pass: Python, ruff and basedpyright are clean, and the frontend typechecks.
None of the new tests call Claude or AO.

- `test_builder_api.py` uses a fake pipeline. It covers:
  - build, then Save, then the library;
  - SSE ending with the result;
  - one build at a time (409);
  - the clarification round trip;
  - failure reporting;
  - Discard, which hides the draft and blocks Save;
  - no builder routes in runtime-only mode;
  - inspect showing SQL only in builder mode;
  - bad requests (422).
- `test_pipeline_selection.py` covers id-column selection (ambiguous or missing ids are
  refused), `selected_from` ordering and the placeholder, finding the detail input by
  its default, and the selected id always being a control.
- `test_discover_coverage.py` covers the coverage readings.

## Not done or not shown

- **"No data" was not exercised in a live app.** `@FormatMoney` returns it for
  null, but app 2's KPI sums rows client-side (`@Sum` of no rows is 0), so it was never
  displayed. The saved sales dashboard keeps its D program and still shows `$0` for an
  empty range: saved bundles are immutable, and only new apps use the formatters.
- **The calendar still opens on today's month.** The upstream DatePicker has no prop
  for the starting month.
- **The clarification path** is tested only with the fake pipeline. No live build has
  asked a question yet.
- **Kill switch for app 2:** not repeated here. The Phase F runtime run (AO and models
  blocked, a scripted interaction) covers both apps.
- **Process cleanup.** The Spike D kill-switch server outlived its stopped task: the
  shell wrapper stopped, but the Python child kept port 8101. It was found and stopped
  during E.
- **App 1 was not rebuilt through the Create screen.** The sales dashboard was
  generated in D by the build script, which used the same pipeline steps before they
  became a library. Only app 2 went through the Create screen.
- **Not driven in the UI:**
  - changing the date range in app 2;
  - View clicks in the saved app in runtime-only mode.

  Runtime-only checks of app 2 went through the API (the oracle script) and one page
  load. The preview in builder mode exercised the View click.
- **App 3 (product performance, stretch)** was not started.
