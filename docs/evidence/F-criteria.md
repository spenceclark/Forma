# Phase F: trial criteria (frozen before trial 1)

This file is committed before the first Phase F build trial and is not changed after it.
Any later change to these rules is reported as a change, with the reason.

## Trials

- **Requests:** the two frozen requests, `examples/spike-d/request.json` (app 1, sales
  dashboard) and `examples/spike-e/customer-explorer.request.json` (app 2, customer
  explorer), used verbatim.
- **N = 3 per app**, run sequentially by `scripts/build_trials.py`, with the same
  `Pipeline` that the builder service runs. No code change during the series. A failed
  build stays in every denominator. Nothing is rerun to replace a failure.
- **Clarification:** if the planner asks a question, the trial answers it once with
  the fixed text "Use your best judgement and state the assumption." The question is
  reported. A second question fails the build, as the pipeline already does.
- **Isolation:** trials write to a separate library (`var/trials/library.db`) and to
  `docs/evidence/raw/F/`. Each successful draft is published there as
  `trial-app<A>-<n>`, so that it can be opened in the browser. The product Library is
  not touched.
- **Ontology:** no ingest, compile or ontology edit during the series. AO asks are
  stateless requests (question, target DB, evidence; no session).
- If a pipeline bug stops the series, the series stops and is reported as it stands.

## Three separate outcomes per trial

**Validity.** The build ends as a draft: every query passed discovery, admission and the
parameteriser's probes, and the OpenUI program passed validation with 0 errors. Anything
else is invalid. An invalid build is also counted as incorrect and unusable.

**Correctness** (`scripts/evaluate_trials.py`, against `scripts/f_reference.py`). Every
reference result for the app must be matched by one of the draft's queries, the same
query at every parameter set:

| App | Reference | Columns compared | Order |
|---|---|---|---|
| 1 | total | amount | single row |
| 1 | monthly | month, amount | any |
| 1 | by stock group | stock group name, amount (an item in several groups counts fully in each) | any |
| 2 | top 20 customers | customer name, amount | in order |
| 2 | customer monthly | month, amount | any |
| 2 | customer invoices | invoice date, amount (invoice id not required) | any |

- **Amount** means invoice line `extendedprice - taxamount`, summed and compared at 2
  decimal places, exactly.
- **Month** accepts a first-of-month date or timestamp, `YYYY-MM` text, or a pair of
  integer year and month columns.
- A draft query matches if some choice of its columns, one per reference column, gives
  exactly the reference rows (as a multiset, or as a list where the order is required).
  Extra columns are allowed.
- **Parameter sets:** app 1 uses 2015 (the defaults), Q1 2016 and June 2013. App 2 uses
  the same three ranges, each with the first and the twentieth customer of the
  reference top 20.
- **Parameters are mapped by default value:**
  - a date parameter defaulting to 2015-01-01 is the start;
  - one defaulting to 2016-01-01 is the exclusive end;
  - one defaulting to 2015-12-31 is an inclusive end and gets the exclusive end minus
    one day;
  - an integer parameter is the selected customer.

  Any other parameter makes the trial unmappable, and incorrect.
- Draft queries that match no reference are listed as extras. Their values are not
  judged automatically, and the trial is reported as "correct, with unverified extras".
- Values the UI derives on screen (for example a KPI summed in the program) are not
  part of this check. They are checked in the browser for the two saved apps only.

**Usability** (`tests/browser/phase-f.e2e.mjs`, runtime-only server on the trial
library). The published trial app:

- loads with 0 query errors and 0 OpenUI errors;
- has two date controls, and picking a new start date through the calendar sends that
  date as an argument on the next query run;
- **app 2 only:** activating the second row of the first table sends a different
  customer id to the detail queries.

## Saved apps (not trials)

The two apps already in the product Library are checked in the browser against the same
references, plus the values derived on screen. The runtime run (20 steps, AO stopped,
outbound connections blocked) uses them too.
