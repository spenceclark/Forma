# Spike C — Query parameterisation and guardrails

**Gate §9C: PASS for the query layer, with one material caveat carried into D.** The HTTP run route that uses this executor is built and re-tested in D.

A query produced by the model was admitted after deterministic checks, reused with other values and run through the restricted interface. Invalid or tampered candidates were rejected without running.

The caveat is semantic. Admission proves that a reusable query returns *the same rows as the Auto Ontology answer it came from*. It cannot prove that answer is right. 3 of 6 admitted definitions sum a tax-inclusive column under an "excluding tax" label. Only the evaluation oracle caught them (C6).

Two ontology levers cut that failure from 12/20 asks to 1/20: passing the metric definition as AO `evidence`, or certifying it as a SqlAttribute. With a lever in place, majority agreement across repeated asks picks the right answer or reports ambiguity (C7). Without a lever, agreement is confidently wrong.

Code: `backend/forma/queries/` (definition, admission, compare, executor) and `backend/forma/builder/parameterise.py`. Scripts: `scripts/spike_c_build.py` and `scripts/spike_c_levers.py`. Raw output: `docs/evidence/raw/C/`.

## C1 — Parser and binding decisions (deviations from plan §4)

**Parser: pglast 8.9 (libpg_query, PostgreSQL 18.6 grammar), not SQLGlot.**
- pglast is the server's own parser, so a query that parses here parses the same way in Postgres. The 18.6 grammar is a superset of the pg17 server's for SELECT.
- Both libraries split multi-statement input. SQLGlot also accepted `%(x)s` as valid SQL, but that is not Postgres syntax.
- Node `location` fields are stripped before comparison, so equal SQL compares equal however it is formatted.

**Binding: positional `$n` with an ordered `parameters` list, not psycopg `%(name)s`.** This changes plan §4.2.
- `%(name)s` is psycopg syntax, not Postgres. pglast rejects it, so the text that was validated would not be the text that runs.
- With `$n`, the stored SQL is parsed, checked and executed byte for byte. It runs through psycopg's `RawCursor` with `prepare=True`.
- This also removes a hazard: a literal `%` in Auto Ontology's SQL (`LIKE '%x%'`) breaks psycopg's client-side formatting, but it is harmless with `$n`.
- Checked live:
  - `$1` repeated in one statement binds once;
  - `LIKE '%Toys%'` runs;
  - an injection string bound as a value matches nothing.

**Date convention: half-open, as in the spec §6.** Names carry the semantics, and the checker enforces them on the parse tree:

| Prefix | Comparison | Meaning |
|---|---|---|
| `start_*`, `first_*` | `>=` | inclusive lower bound |
| `end_*` | `<` | exclusive upper bound |
| `last_*` | `<=`, or the upper bound of `BETWEEN` | inclusive upper bound |

*Inconsistency carried into D:* Spike B's stub contracts (`examples/spike-b/`) describe `end_date` as inclusive. Spike D replaces that stub with this executor, and those fixtures must be renamed to `last_date` or made half-open.

## C2 — Admission (`queries/admission.py`)

All checks run on the parse tree of the exact text that will execute.

1. **One SELECT.** Exactly one statement, and it must be a `SelectStmt`.
2. **Whole-tree allowlist.** Every node must be an approved construct; anything unknown is rejected.
   - **Rejected:**
     - write CTEs, `SELECT INTO`, locking clauses, recursive CTEs;
     - functions in `FROM`;
     - functions outside a 30-name list (aggregates, windows, rounding, conditionals, date/text basics);
     - schema-qualified functions other than `pg_catalog.`;
     - casts outside a type list (blocks `::regclass` and similar);
     - system columns;
     - database-qualified names;
     - relations outside `application, purchasing, sales, warehouse, website`;
     - unqualified relations that are not CTEs.
   - **Admitted:** all 15 Auto Ontology answers from Spike A.
3. **Literal → `$n` equivalence.** The candidate tree must equal the original's except where a literal became `$n` or `$n::type`.
   - It returns `$n` → literal, and rejects:
     - placeholders standing in for a column or expression;
     - one placeholder replacing two different values;
     - a cast that was added, dropped or changed (Postgres would type the value differently);
     - gaps in the numbering;
     - an original that already contains placeholders.
   - Joins, grain, measures, filters, aliases, `ORDER BY` and `LIMIT` cannot change through this path. The tests cover 15 tampered variants.
4. **Placeholder usage.** For each `$n`, the operators it is compared with, which feed the boundary-name rule above.
5. **Postgres type inference.** `PREPARE` + `DESCRIBE` (nothing runs) returns the server's inferred type for each `$n`. It must fit the declared JSON type; for example, `$1` against `customerid` gives int4, and a date column gives `date`.

**Known gap:** replacing a literal the user did *not* ask to control (a fixed filter, `LIMIT 100`) is structurally legal. The mapping reports it, and the builder rejects placeholders it did not declare, but the model chooses what to declare. The row cap bounds the damage of a parameterised `LIMIT`.

## C3 — Definition and inputs (`queries/definition.py`)

- **`QueryDefinition`** (spec §6 shape) checks that `parameters` equals the input schema's properties. `contract()` exposes the id, title, description and schemas, never the SQL.
- **Inputs** go through a strict Pydantic model generated from a closed JSON Schema:
  - supported types: date, decimal string, integer and number (with min/max), string (with `maxLength`, default 200), string enum, boolean;
  - no extra fields and no type coercion.
- **Rejected inputs (tests):**
  - `"437"` for an integer, `437.5`, `0` below a minimum, `true`;
  - a missing required field, an extra `sql` field;
  - `"2015-05-01' OR 1=1 --"`, `"05/01/2015"`;
  - a JSON array, non-JSON.

## C4 — Executor (`queries/executor.py`)

Every run follows the same steps:
1. Re-runs the allowlist, as defence in depth for stored SQL.
2. Uses the extended protocol. The server itself refuses `SELECT 1; SELECT 2` ("cannot insert multiple commands into a prepared statement"), tested.
3. Runs in a `SET TRANSACTION READ ONLY` transaction.
4. Sets the per-query `statement_timeout` with `set_config(..., true)`.
5. Reads through a server-side cursor (`RawServerCursor`, `DECLARE … CURSOR`) and fetches only `max_rows + 1` rows to set `truncated`.
   - The first version used a client cursor. That honoured `truncated` but transferred the whole result: 228k rows to return 7, in 165 ms against 3 ms.
   - The test now runs a 52-billion-row cross join with `max_rows=7` and a 2 s timeout. It fails on the old executor and passes on the new one.
   - The server cursor is also sent on the extended protocol, so all three multi-statement forms are still refused by the server.

Results come back with decimals as strings and dates in ISO format. One executor serves validation (10,000 rows, 30 s), probes and the runtime.

**Not built yet (plan §4.6, moved to D):**
- the concurrency semaphore;
- a byte cap;
- mapping errors to the run endpoint's structured error body;
- the HTTP route itself. Spike B's stub still has a duplicate `input_model`; D replaces it with `queries.definition`.

## C5 — Guardrail tests (113 passing)

| File | Tests | What it covers |
|---|---|---|
| `tests/test_admission.py` | 77 | 30 hostile statements, all 15 Spike A answers admitted, a wrong-but-well-formed query admitted (by design), 15 tampered parameterisations, boundary names, definition and input validation |
| `tests/test_runtime_guardrails.py` | 23 | the checks below, run as `forma_runtime` against the live database |
| `tests/test_run_contract.py` | 13 | the run request contract and app scoping on the Spike B route; comparison semantics (duplicates kept, nulls ≠ 0, Decimal scale ignored, row order ignored, column order not) |

`test_runtime_guardrails.py` covers:
- **Writes blocked by privilege, not by session settings.** With `default_transaction_read_only = off` and `BEGIN READ WRITE`, INSERT, UPDATE, DELETE, TRUNCATE, `CREATE TEMP`, `CREATE TABLE` in public or sales, and `CREATE FUNCTION` all fail with `InsufficientPrivilege`. Spike A's smoke test only showed `ReadOnlySqlTransaction`, which a caller can switch off.
- **Excluded data:** `hashedpassword` can't be read, and `postgres` can't be reached.
- **Execution limits:**
  - the executor refuses `pg_sleep` before reaching the database;
  - the server refuses a second statement;
  - a 300 ms timeout cancels an admitted cross join;
  - the row cap truncates and says so, and stops reading instead of transferring everything.
- **Bound strings:** five injection strings match nothing, the real name finds its row, and an oversized string is rejected.

`test_run_contract.py` checks these refusals:
- `sql`, `query`, `conninfo`, `definition` or `app_id` in the body → 422;
- `sql` inside `params` → 422;
- another app's `query_id` → 404 `unknown_query`;
- an unknown app → 404.

**Documented weakness:** `forma_runtime` can run `SET statement_timeout = 0` itself, so the role's 5 s default is not a hard limit (tested). What guards against it is that only admitted single SELECTs reach the database (no `SET`, no `set_config`) and that the executor sets the timeout in every transaction.

## C6 — Model step: Claude proposes, checks admit (`builder/parameterise.py`)

**Claude's part.** `claude-opus-5-5` via `client.beta.messages.parse` uses structured output (a Pydantic `Proposal`), effort `high`, and server-side refusal fallbacks (`fallbacks: "default"`). Claude sees:
- the question and the requested controls;
- Auto Ontology's SQL;
- the result columns and 5 sample rows.

It returns:
- the `$n` SQL;
- names, types and labels for the parameters;
- the output columns, a query id, a title and a description;
- assumptions;
- probe values.

If the controls cannot be made by replacing literals, it returns `needs_reask`; it is never allowed to write a predicate.

**Admission, in order.** Every check is deterministic:
1. allowlist;
2. literal equivalence;
3. declared count = placeholder count;
4. boundary names;
5. Postgres types;
6. defaults = the replaced literals;
7. **the original and the candidate-at-defaults return the same rows** (multiset, exact);
8. declared output columns = actual columns, with value types checked;
9. the probe values run.

A failed check goes back to Claude once (budget: 2 attempts).

**Cases** (`examples/spike-c/cases.json`): each starts from SQL Auto Ontology actually returned in Spike A. The oracle is hand-written, half-open reference SQL with named roles, used only for evaluation; the builder never sees it.

| Case | Auto Ontology SQL from | Controls | Attempts | Claude time | Params | Rows (default → probe) | Oracle at defaults / probe |
|---|---|---|---|---|---|---|---|
| c1 total | after-fix-1 Q1 (`customertransactions.amountexcludingtax`) | date range | 1 | 7.9 s | start_date, end_date | 1 → 1 | ex_tax / ex_tax |
| c2 by stock group | after-fix-1 Q2 (`quantity*unitprice`) | date range | 1 | 7.3 s | start_date, end_date | 9 → 9 | ex_tax / ex_tax |
| c3 customer invoices | after-fix-1 Q3 | customer, date range | 1 | 7.3 s | customer_id, start_date, end_date | 8 → 6 | ex_tax / ex_tax |
| c4 monthly, year shape | after-fix-1 Q4 (`EXTRACT(YEAR …) = 2015`) | date range | `needs_reask`, then 1 | 8.7 + 9.2 s | start_date, end_date | 12 → 6 | **incl_tax** / **incl_tax** |
| c5 monthly | after-fix-2 Q4 (`extendedprice`) | date range | 1 | 9.1 s | start_date, end_date | 12 → 12 | **incl_tax** / **incl_tax** |
| c6 customer invoices | after-fix-2 Q3 (`extendedprice`) | customer, date range | 1 | 10.1 s | customer_id, start_date, end_date | 8 → 3 | **incl_tax** / **incl_tax** |

Probe values covered other periods (2014, H1 2014, Aug–Oct 2015, Jan 2016) and other customers (438, 1). Every probe changed the result.

**Findings**
1. **Every case was admitted on its first proposal.** The repair path was exercised only by the unit tests. Each call used about 2.3–2.7k input and 0.7–1.1k output tokens, roughly $0.03 at $4/$20 per MTok. Claude Spike C total: 7 recorded calls plus 2 unrecorded (a smoke test, and c4's first run, below); under $0.30.
2. **`needs_reask` works as intended (c4).** Claude refused to turn `EXTRACT(YEAR FROM d) = 2015` into a date range. It also noted that grouping by month number alone would merge months across years.
   - *Disclosed failure:* the first version of rule 4 produced a re-ask question with SQL fragments (`i.invoicedate >= start date`, `date_trunc`) and **no concrete dates**. That run crashed before writing its report: the oracle's connection was killed by `forma_runtime`'s 30 s idle-in-transaction timeout during the long re-ask.
   - The rule now requires business language with the original's concrete values. c1–c3 were built before this change, and c4–c6 after it. The rule applies only to `needs_reask`, which c1–c3 never reached. The re-ask became "…for invoices dated from 2015-01-01 up to but not including 2016-01-01", and Auto Ontology returned range-shaped SQL grouped by year and month, which was admitted. Auto Ontology again chose `extendedprice`.
3. **Admission is structural and passed three wrong measures (c4–c6), as designed.** Each sums `extendedprice` (which includes tax) under an "excl. tax" alias. The original and candidate agree row for row, so check 7 passes; only the oracle catches them.
4. **Soft signal.** Claude's `assumptions` hedged on all three wrong measures ("the label says it excludes tax, but the query does not itself subtract any tax amount") and stated "amounts exclude tax" flatly on the correct ones.
   - It also flagged real modelling questions: c1 sums `customertransactions` without filtering transaction type; c2 counts an item in every stock group it belongs to.
   - These are worth showing to the user at Save, but they are not a gate.
5. **Model-chosen query ids collide.** c3 and c6 both chose `customer_invoices_by_date_range`, and c4 and c5 both chose `monthly_invoiced_sales`. Definitions are now stored by case id. **D:** the bundle must enforce unique query ids per app.

## C7 — Ontology levers for the tax semantics

`scripts/spike_c_levers.py` asked the four tax-sensitive Spike A questions 5 times under each condition, 60 asks in total, all over REST. Each answer's SQL was re-executed as `forma_runtime` and scored against the Spike A references. Raw output: `raw/C/levers/<condition>/`.

The conditions ran in this order because the last one changes the ontology permanently:

| Condition | What changes |
|---|---|
| **baseline** | The ontology after Spike A's A10 fix (Extended Price description corrected and certified). |
| **evidence** | The same ontology, plus AO's `evidence` request field carrying that certified description, **fetched live from AO** (ontology content, not text Claude wrote). |
| **attribute** | No evidence. A certified **SqlAttribute** on the Invoice Line term: "Amount Excluding Tax" = `SELECT il.extendedprice - il.taxamount FROM sales.invoicelines il` (id `d8bad3dc-…`). It was validated first through `/api/sql-attributes/validate`, then created and certified through the public API. **It remains in AO.** |

| Condition | Exact oracle match | Ex-tax measure used¹ | Incl-tax measure | No SQL returned | Median / p90 latency |
|---|---|---|---|---|---|
| baseline | **4/20** | 6 | 12 | 2 | 27 s / 63 s |
| evidence | **15/20** | 17 | 1 | 2 | 29 s / 79 s |
| attribute | **17/20** | 18 | 1 | 1 | 43 s / 101 s |

¹ Classified from the SQL: `extendedprice - taxamount`, `quantity*unitprice` or `amountexcludingtax`. This differs from the exact match in two ways:
- Two Q4 answers used the right measure but returned the month as `'YYYY-MM'` text, which the matcher can't equate with a date.
- One evidence-condition Q3 answer used the right measure for the **wrong customer**. "Wingtip Toys (Cadogan, PA)" resolved to 595, "Wingtip Toys (Accomac, VA)", instead of 437.

Per question (exact match, out of 5):

| Question | baseline | evidence | attribute |
|---|---|---|---|
| Q1 total | 2 | 5 | 5 |
| Q2 by stock group | 1 | 5 | 5 |
| Q3 customer invoices | 1 | 1 | 3 |
| Q4 monthly | 0 | 4 | 4 |

**Does agreement across repeated asks identify the right answer?** I re-executed every run and grouped the runs by their numeric result values:

| | Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|
| baseline: majority / right? | 2 of 5 / ✗ | **4 of 5 / ✗** | 2 of 5 / ✗ | 3 of 5 / ✗ |
| evidence: majority / right? | 5 / ✓ | 5 / ✓ | 2 of 5 / no SQL | 3 of 5 / ✓ |
| attribute: majority / right? | 5 / ✓ | 5 / ✓ | 3 of 5 / ✓ | 4 of 5 / ✓ |

**Findings**
1. **Both levers work, and their effects are large.** Exact matches went from 4/20 to 15/20 with evidence and 17/20 with the attribute. Use of the tax-inclusive measure fell from 12/20 to 1/20 in both. With 20 asks per condition, evidence and attribute can't be told apart. They were not tested together.
2. **The lever has to state the metric.** A corrected column description changed nothing at baseline (12/20 tax-inclusive, consistent with Spike A's 0–3 of 4).
   - Passing the definition with the question fixed it, and so did certifying it as SQL on the term.
   - Whether the failures came from a retrieval miss or from the model ignoring the description can't be told: AO's events never carry retrieved descriptions, including on correct runs.
3. **Agreement is not correctness without the levers.** At baseline four of five Q2 runs agreed on the tax-inclusive figure, so self-agreement alone would have admitted a wrong answer with confidence. With a lever applied, the majority result was right on 7 of 8 question-condition pairs. In the eighth (evidence Q3) there was no SQL-backed majority, so the check reported it as ambiguous instead of passing a wrong figure.
4. **Customer-specific questions fail differently.** Q3 failed under both levers through no SQL (3 runs), the wrong customer (1) and the inclusive measure (2). Name→id resolution belongs to Forma, not Auto Ontology: `customer_id` becomes a parameter anyway. The builder should ask for the shape ("invoices for a customer in May 2015") and pick the customer through a lookup query.
5. **Cost of the attribute:** median latency went from 27 to 43 s per ask, at build time only. This is not significant at 20 asks.
6. **Are the asks independent, and is the attribute actually used?**
   - **Carry-over is ruled out on the code.** Our asks omit `conversation_id`, which AO documents as "statelessly, with no history". The prompt's question/SQL "pairs" come only from the request payload and are labelled as being from other databases; the chat router never sets them. There is no answer cache in the retrieval or chat code, and `custom_analyses_used` was empty in all 60 runs.
   - **The attribute is retrieved without a recompile.** Three more asks with the raw events kept (`raw/C/levers/attribute-trace/`) all used `extendedprice - taxamount`. In one, AO's answer text says the figures "use the certified definition of 'Amount Excluding Tax (of Invoice Line)'".
   - **Caveat:** the attribute condition still ran after the evidence condition, on a shared AO instance whose model providers may cache.

**Builder design this supports, for D:**
- Certify the metrics an app uses as SqlAttributes. This is a one-time ontology step, recorded as "assisted".
- Pass their definitions as `evidence` on every ask.
- Ask N times (3–5) and admit only a majority result.
- Show Claude's assumptions at Save.
- Never treat a single answer, or agreement without a lever, as validation.

The hand-written oracle stays an evaluation tool, outside the build path.

## Gate §9C assessment

| §9C requirement | Result |
|---|---|
| A model-produced query is admitted after deterministic checks | ✓ 6/6 cases, first attempt |
| Reused with alternative values | ✓ every probe ran and changed the result; oracle-checked at the probe values |
| Executed through the restricted interface | ✓ for the executor: `forma_runtime`, read-only transaction, timeout, streaming row cap; privileges tested with read-only switched off. **Partial** for the endpoint: no HTTP route calls `Executor.run` yet (D). |
| Invalid or unsupported candidates rejected, not executed | ✓ 30 hostile statements, 15 tamperings, `needs_reask` for an unsupported shape, 10 invalid inputs |
| Parser verified on the observed dialect, repeated placeholders and casts | ✓ pglast on all 15 Auto Ontology answers; `$1` repeated; `DATE '…'` → `$n::date` |
| SQL and credentials can't be supplied to the runtime; app scoping enforced | **Partial:** tested on the Spike B stub route, which uses its own copy of the input validator. Must be re-tested on the real route in D. |

## Carried into Spike D

- **Semantic validation before Save:** certified SqlAttributes, `evidence` on every ask, and an N-ask majority (C7). Customer and entity resolution happens in Forma through a lookup query.
- **Ontology state is now assisted:** one corrected column description (Spike A, A10) and one certified SqlAttribute, "Amount Excluding Tax".
- **Spike B fixtures** describe `end_date` as inclusive.
- **Executor:** concurrency semaphore, byte cap, structured errors on the real run route.
- **Unique query ids per app.**
