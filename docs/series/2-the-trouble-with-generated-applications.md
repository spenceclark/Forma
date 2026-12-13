# The Trouble with Generated Applications

*Part 2 of 2. How Forma turns non-deterministic model output into software that runs
deterministically, and why that still doesn't make it correct. December 2026.*

> In one round of testing, every check on the generated SQL passed, and half the queries
> were still wrong. They added tax to a figure labelled "excluding tax".

Forma builds read-only business apps from a sentence. NVIDIA Auto Ontology (AO) finds
the data, Claude turns AO's answers into reusable queries and writes an OpenUI
interface over them, and the result is saved as a bundle that runs with no model at
all. Part 1, *The Application Nobody Built*, showed the outcome. Two apps were built
over the Wide World Importers (WWI) sample database and saved. They then ran a scripted
session with AO stopped, credentials removed and outbound connections blocked, and
returned 42 of 42 results equal to reference SQL.

This part is about the conditions attached to that result, and the short version is:

- **Making the runtime deterministic was the easy part.**
- **Every guardrail around the SQL worked.**
- **What went wrong was always meaning**, and a generated app that is wrong about
  meaning stays wrong, reliably, for as long as you run it.

## Contents

- [The architecture](#the-architecture)
- [When the ontology gets it wrong](#when-the-ontology-gets-it-wrong)
- [Agreement isn't correctness](#agreement-isnt-correctness)
- [Making SQL reusable](#making-sql-reusable)
- [Executing generated SQL safely](#executing-generated-sql-safely)
- [Generating the UI](#generating-the-ui)
- [Where OpenUI falls short](#where-openui-falls-short)
- [Building the builder](#building-the-builder)
- [Measuring correctness](#measuring-correctness)
- [The cost of building](#the-cost-of-building)
- [The cost of running](#the-cost-of-running)
- [How much code remained](#how-much-code-remained)
- [What I'd change](#what-id-change)
- [The trouble, in one sentence](#the-trouble-in-one-sentence)
- [Appendix: the record](#appendix-the-record)

## The architecture

Forma has two halves, and the line between them is the whole point of the design.

**The builder** runs only when you create an app:

```text
request ─► plan (Claude) ─► coverage check (AO, up to 3 readings)
        ─► 3 asks per question (AO) ─► majority by result values
        ─► admission (parse tree, equivalence, row equality) ─► parameterise (Claude, probed)
        ─► UI program (Claude) ─► static validation ─► draft ─► Save
```

**The runtime** serves saved apps. A saved app is a JSON bundle with two parts:

- an OpenUI program, 27 or 35 lines for the two apps here;
- the app's query definitions: SQL with `$n` placeholders, a closed input schema, output
  columns and provenance.

The browser gets the program and the query *contracts*, never the SQL. Every data
request is `POST /api/apps/{app}/queries/{query}/run` with `{params}` and nothing else.

Started with `--runtime-only`, the server refuses to boot if the builder package or the
Anthropic SDK has been imported. Its settings read only the database connection fields.

**Why REST rather than MCP for Auto Ontology.** AO ships an MCP server with read-only
tools (`ask_question`, `search_terms`, `describe_table`). Its documentation says MCP
access is OAuth-only, with no way to give the server itself a token. I wanted a build
service that runs unattended, and that needs a fixed credential. AO's REST API takes a token minted once in
its UI, and every MCP tool has a REST equivalent. So I used REST, and never tried the
MCP route.

Each ask goes to `/api/chat/completions` (server-sent events), and its `result` event
carries prose, SQL and rows. Forma keeps the SQL and ignores the rows. AO returns money
as JSON floats and dates as UTC timestamps, so Forma re-executes everything itself.

Asks are stateless: no `conversation_id`, which AO documents as "no history". That
matters for the voting described below. Repeated asks are only independent evidence if
nothing carries over between them.

## When the ontology gets it wrong

AO compiles an ontology from the database: business terms, column descriptions written
by a model, and foreign-key edges. Its compile described `invoicelines.extendedprice`
as "quantity multiplied by unit price". On all 228,265 invoice lines, it is quantity ×
unit price *plus tax*.

That one sentence decided most answers about the headline metric. Asked for "invoiced
sales excluding tax", AO summed `extendedprice` and labelled the result "excl. tax". It
did this in 3 of 5 answers in the first spike, and its own chat UI did the same a few
minutes after the REST API got it right.

![AO's native chat UI answering with SUM(extendedprice), described as "before tax"](../evidence/img/A-native-ui-monthly-2015.jpg)

I corrected the description and certified it. The tax-sensitive questions then came
back right 3 of 4 times in one run and 0 of 4 in the next. So I measured three ways of
telling AO what the metric means. Each condition was asked the same four
tax-sensitive questions five times, and each answer's SQL was re-executed and compared
with reference SQL:

| Condition | Exact match with reference | Used the tax-inclusive column |
|---|---|---|
| Corrected description only | 4 / 20 | 12 / 20 |
| + the certified definition passed in AO's `evidence` field on each ask | 15 / 20 | 1 / 20 |
| A certified SqlAttribute, "Amount Excluding Tax" = `extendedprice - taxamount` | 17 / 20 | 1 / 20 |

The lever has to *state* the metric. A better description of a column isn't enough.
AO's events never carry the descriptions it retrieved, so whether the baseline failures
came from retrieval or from the model ignoring the description can't be told.

The builder now does both, although the two levers were never measured together. For
each planned question it reads AO's coverage
candidates, keeps the certified SqlAttributes, and passes their definitions as
evidence. Discovery itself names no metric. In the first app's build it found "Amount
Excluding Tax" for all three questions on its own.

This is why every app in this project is built on an *assisted* ontology. It has two
hand-made changes, made once and made for no particular request. A request for a metric
nobody has certified starts from the 4-in-20 baseline.

## Agreement isn't correctness

The obvious defence against a non-deterministic answer is to ask several times and go
with the majority. Forma asks every question three times, two at a time. It groups the
answers by their *result values* after re-executing them, not by their SQL text,
because correct answers differ in aliases, join order and `IN` versus `JOIN`.

On the corrected description alone, that would have gone badly wrong. For sales by stock
group, four of five asks agreed on the tax-inclusive figure. A majority vote would have
admitted the wrong number with confidence.

| | Q1 total | Q2 by stock group | Q3 customer invoices | Q4 monthly |
|---|---|---|---|---|
| description only: majority / right? | 2 of 5 / ✗ | **4 of 5 / ✗** | 2 of 5 / ✗ | 3 of 5 / ✗ |
| evidence: majority / right? | 5 / ✓ | 5 / ✓ | 2 of 5 / no SQL | 3 of 5 / ✓ |
| SqlAttribute: majority / right? | 5 / ✓ | 5 / ✓ | 3 of 5 / ✓ | 4 of 5 / ✓ |

With a lever in place, the majority was right on 7 of 8 question–condition pairs. The
eighth had no SQL-backed majority, and the check reported it as ambiguous instead of
passing it.

Voting earned its place later, in two cases:

- **A history table.** In the customer explorer's successful build, one of three answers
  took customer names from `sales.customers_archive`. Its inner join dropped customers
  and produced a different top 20.
- **Bill-to grouping.** In a later trial, one answer grouped by bill-to customer, which
  makes two head offices the top customers at about 16.6M each.

Both were outvoted. But the second one shows the limit of voting. "Sales belong to the
customer on the invoice" is a business decision. The majority made it, and the user was
never asked. It shows up only in the app's read-only "How this app was built" drawer,
as an assumption Claude recorded.

## Making SQL reusable

AO's SQL answers one question once: literal dates, literal ids, no types. A saved app
needs the same query with different inputs. Claude proposes the parameterisation;
deterministic code decides whether to accept it.

**Claude's part.** Claude sees the question, the requested controls, AO's SQL, and the
result columns with five sample rows. It returns structured output:

- the SQL with `$n` placeholders;
- typed, labelled parameters;
- the output columns and a query id;
- assumptions;
- probe values.

If the controls can't be made by replacing literals, it must return `needs_reask`. It
may never write a predicate. When AO answered with `EXTRACT(YEAR FROM d) = 2015`, Claude
refused to turn that into a date range. It also pointed out that grouping by month
number alone would merge months across years. The re-asked question, with concrete
dates in business language, got range-shaped SQL back.

**Admission.** Every check runs on the parse tree of the exact text that will execute.
The parser is pglast (libpg_query), PostgreSQL's own grammar. It was chosen over
SQLGlot, which accepted psycopg's `%(x)s` as valid SQL. The checks:

1. **One statement**, a `SELECT`.
2. **A whole-tree allowlist.**
   - Rejected: write CTEs, `SELECT INTO`, locking clauses, functions in `FROM`.
   - Only about 30 functions are allowed, and only a short list of casts, which blocks
     `::regclass` and similar.
   - No system columns, and only five schemas.
3. **Literal-to-placeholder equivalence.** The candidate's tree must equal AO's original
   except where a literal became `$n` or `$n::type`. Placeholders standing in for a
   column, one placeholder replacing two different values, and changed casts are all
   rejected. Joins, grain, measures, filters, `ORDER BY` and `LIMIT` can't change
   through this path; 15 tampered variants are tested.
4. **Boundary names enforced on the tree.** `start_*` must be compared with `>=`,
   `end_*` with `<`, and `last_*` with `<=`. Dates are half-open by convention, and the
   names have to tell the truth.
5. **Postgres type inference.** `PREPARE` and `DESCRIBE` return the server's type for
   each `$n`, which must fit the declared type. Nothing is executed.
6. **Counts and defaults.** Declared parameters equal the placeholders, and their
   defaults equal the replaced literals.
7. **Row equality.** At its defaults, the candidate must return exactly the rows AO's
   original returns, compared as multisets.
8. **Output columns and value types match the declaration.**
9. **The probe values run.**

A failure goes back to Claude once. In practice, every parameterisation in every trial
was admitted on its first proposal.

Binding is positional (`$n`), not psycopg's `%(name)s`. That way the stored SQL is
parsed, checked and executed byte for byte. It also avoids a trap: a literal `%` in
`LIKE '%x%'` breaks psycopg's client-side formatting.

**What admission proves.** It shows that the reusable query means exactly what AO's
answer meant. It can't show that AO's answer was right. In the parameterisation spike,
3 of 6 admitted definitions summed the tax-inclusive column under an "excl. tax" alias.
They passed every check, as designed, and only the reference SQL caught them.

One soft signal is worth noting. Claude's recorded assumptions hedged on all three
wrong measures ("the query does not itself subtract any tax amount"), and stated
"amounts exclude tax" flatly on the right ones. That is worth showing a user at Save,
but it isn't a gate.

## Executing generated SQL safely

The runtime treats every stored query as untrusted, even though it was admitted:

- **Restricted role.** Queries run as `forma_runtime`. Writes are blocked by *privilege*
  rather than by session settings. With `BEGIN READ WRITE`, INSERT, UPDATE, DELETE,
  TRUNCATE and CREATE all fail with `InsufficientPrivilege`. The password-hash column
  and the `postgres` database are unreachable.
- **The allowlist runs again** on every execution.
- **Extended protocol.** The server itself refuses a second statement.
- **A read-only transaction**, with `statement_timeout` set per query.
- **A server-side cursor** that fetches `max_rows + 1` and reports truncation. The first
  version used a client cursor, which honoured the cap but transferred everything:
  228k rows to return 7. The test is now a 52-billion-row cross join with a cap of 7.
- **Closed, strict inputs.** No coercion: `"437"` isn't an integer. `"2015-05-01' OR
  1=1 --"` is not a date. A body carrying `sql`, `conninfo` or `definition`, or `sql`
  inside `params`, is a 422. Another app's query id is a 404.
- **A concurrency limit and a run log.**

**One documented weakness.** The role can itself run `SET statement_timeout = 0`, so its
5 s default isn't a hard limit. What actually guards against that is upstream: only
admitted single `SELECT`s reach the database, and the executor sets the timeout in every
transaction.

## Generating the UI

The interface is an OpenUI Lang program. OpenUI's `generateSystemPrompt` takes a
component library and tool specs, and Forma maps each query contract to a tool spec. So
the model sees `total_sales(start_date, end_date) → {rows: …, truncated}`, not a
fixed set of business tools.

At runtime each tool call goes to the run endpoint. In one spike, every query id was
renamed and the app still worked with no frontend change.

Reactivity is native. A `$variable` in a `Query(...)` argument triggers a refetch when
it changes. A selection is an action column: a `Button` per row that `@Set`s
`$customer`. That has a consequence. OpenUI's tables and charts have no selection
events, so master-detail has to be built from buttons.

**The prompt works against you.** The stock prompt is written for chat. It tells the model to
use realistic mock data when no tool matches, and to call a tool first to inspect the
data. It documents `Mutation` and `@ToAssistant`, and it says that buttons without an
action message the assistant. `promptOptions` can only append, so Forma appends rules
that override these. The static checker then enforces the hard ones.

## Where OpenUI falls short

OpenUI's parser checks component names, arity and literal prop types. **It doesn't
check tool names, query arguments or field references.** In a probe,
`Query("not_a_tool", …)`, `{end_dat: …}` and `sales.rows.customer_nam` all parsed with
zero errors, and an undeclared `$end` was silently created as null.

So Forma has a build-time checker, `tools/check-program.ts`, that walks the parser's
own syntax trees. It checks:

- tool names, argument keys and literal types against each contract;
- field references, traced through aliases, `@Sort`/`@Filter`, `@Each` and ternaries;
- that the program contains no `Mutation`, no `@ToAssistant` and no action-less button.

It also checks that every query is used and every argument is bound to a variable that
starts at the admitted default. Anything it can't trace is reported as *unchecked*,
never passed. Every generated program in the trials passed on its first attempt.

Four upstream defects turned up:

1. **The date picker breaks after the first pick.** lang-core's store treats two
   objects with the same own keys as equal. A `Date` has no own keys, so every
   later pick is discarded. Forma overrides `DatePicker` to store a `YYYY-MM-DD`
   string.
2. **A failed query is invisible by default.** The renderer keeps showing the previous
   values. Forma wraps it with an error banner and dims stale content.
3. **A stale error.** After an error, returning to cached arguments leaves the error
   showing. This was left alone, because Retry clears it.
4. **Dev mode loads the devtools from a CDN**, at a floating major version. Forma sets
   the flag that disables auto-mount.

There are smaller traps too. One-dimensional charts draw decimal strings as zero, and
the checker flags it. Number formatting was missing until Forma added `@FormatMoney` and
`@FormatNumber`. The package also has a postinstall telemetry script, which needs
`OPENUI_TELEMETRY_DISABLED=1`.

## Building the builder

The pipeline runs as a service with one build at a time. It streams stage events over
server-sent events to the Create screen, which shows a live preview against the real
execution API. Save stays disabled until every query has returned with no errors.
Drafts and apps are insert-only: SQLite triggers abort any UPDATE.

| Stage | Who | Deterministic checks |
|---|---|---|
| Plan | Claude, structured output | 1–5 queries with unique ids; a clarifying question if a business definition is ambiguous |
| Discover | AO | coverage of 1.0 (up to 3 readings), certified evidence attached, 3 asks, allowlist, majority by values |
| Parameterise | Claude | admission, as above |
| UI | Claude | static validation, every query used and bound; up to 2 repairs |
| Store | none | insert-only; publish in one transaction |

Master-detail needed one more idea. **Never let the ontology resolve a name.** Asked
about "Wingtip Toys (Cadogan, PA)", AO once resolved a different Wingtip Toys branch.
So the pipeline runs the master query at its defaults and takes the id column from the
first row. That concrete id goes into the detail questions and always becomes a
control.

The customer explorer's failed builds shaped all of this:

- **Build 1 stopped at the coverage gate.** AO's coverage score for the customer-specific
  questions read 0.8333 in 2 of 5 readings, naming nothing missing.
- **Build 2 kept `customerid = 996` as a literal.** The planner hadn't listed the
  selection as a control. A gate refused the build because no input defaulted to the
  selected id. Without that gate, the app would always have shown one customer. The
  pipeline now always adds the selection.

The coverage gate is weak in both directions. It fails answerable questions. It also
passes unanswerable ones: "daily temperature in each delivery city" reads 1.0 in most
readings, and WWI has no weather data. Reading it three times was a judgement call that
loosens a gate. Correctness rests on agreement, admission and the reference checks, not
on coverage.

One more disclosure. The planner's first prompt template happened to contain the dashboard
request's own phrases ("for invoices dated from", "excluding tax"). It was made
domain-neutral before the second app.

## Measuring correctness

I set the evaluation up so that it could fail:

- **Frozen inputs.** Both requests were committed before their first build. The trial
  criteria, the reference SQL, the evaluator and the trial runner were committed before
  the first trial, and `git diff` on them is empty since.
- **Independent references.** Reference SQL was written separately from the builder and
  never seen by it. It uses half-open ranges and named roles.
- **A tested evaluator.** Before the series it was checked on the two saved apps. Each
  came out correct as itself and incorrect when judged as the other, and a one-cent
  change failed the match.
- **Three separate outcomes per trial.** *Valid* means it built. *Correct* means every
  reference matched at three date ranges and two customers per range. *Usable* means it
  loaded with no errors, re-queried on a calendar pick and changed customer on
  selection.

| | Valid | Correct | Usable |
|---|---|---|---|
| Sales dashboard | 3 / 3 | 3 / 3 | 3 / 3 |
| Customer explorer | 2 / 3 | 2 / 3 | 2 / 3 |

No build produced a wrong app. The failure stopped at the coverage gate, reading 0.8333
three times. Two of the successful customer-explorer builds needed a second or third
reading. With a single reading, the customer explorer would have scored 0 of 3.

My browser tests had bugs of their own, too. The first usability script stopped
waiting before the page's first queries. It also chose a date range that emptied the
table it then needed. Its selection check was vacuous: it compared against an undefined
"old" customer. All three were fixed and re-run, and the criterion didn't change.

Three trials per app, on one day, against one ontology state, is illustrative, not a
benchmark.

## The cost of building

| Per build | |
|---|---|
| Wall clock | 174–403 s for successful builds (154 s for the failure) |
| Of which AO | most of it. Single asks took up to 171 s, two run at a time |
| Claude calls | about 5: plan 1, parameterise 3, UI 1 |
| Claude cost at list price | $0.23–$0.25 per successful build, $1.28 for all six trials |
| AO's NVIDIA model usage | not visible from outside AO, not costed |

Claude time was small: 39 s across the five calls in the first build. The UI stage's
system prompt is about 49k characters: the OpenUI library prompt plus the tool specs.
It carries a cache breakpoint, so every build writes roughly 19.8k tokens to the cache.

It never reads them back. The prompt embeds the build's own contracts, so it differs
between builds, and a read would only come from a UI repair, which no build needed. At
the current repair rate the cache write adds about $0.02 a build and buys nothing.

The certified SqlAttribute may also have a cost. Median AO latency per ask was 43 s
with it against 27 s without, at build time only, though at 20 asks per condition that
difference isn't significant.

For comparison, AO's own chat UI takes a new agent run for every new date range: 20 to
60 s in the UI, and 14 to 102 s per question over REST. Each run is a fresh chance of
the tax mistake. A generated app asks AO nine times, once, and then changes its date
range in about a tenth to a quarter of a second.

## The cost of running

The kill-switch run is the runtime measurement. I set it up like this:

- **AO** stopped with `docker compose stop`.
- **Credentials:** the launcher cleared model and AO credentials from the environment.
- **Runtime-only mode** refuses to start with the builder or Anthropic SDK imported.
- **An in-process guard** refuses outbound connections. A Python audit hook rejects
  DNS lookups of non-local names and connects to non-loopback addresses, and the
  asyncio connect path is wrapped too. The server wouldn't start until six positive
  controls had been refused.
- **The browser** counted any request to another host.
- **Timezone:** the run used `Pacific/Kiritimati` (UTC+14), so any date off-by-one
  would show up in the query arguments.

The first run passed, and I threw it away. On Windows' asyncio proactor loop, a connect to
a numeric IP raises no audit event: `asyncio.open_connection("1.1.1.1", 443)` got
through. The runtime never made such a call, but the guard couldn't have caught one.
I fixed the guard and repeated the whole run.

The run had 20 steps across both apps. Every step checked that the screen matched the
responses the page received:

- every table cell;
- KPI values, compared with exact decimal sums;
- chart tick labels, bar sizes and line points.

| Measure | Value |
|---|---|
| Browser checks | 145: 139 passed, 0 failed, 6 known formatting limits of the older bundle |
| Responses equal to reference SQL | 42 / 42 |
| Model calls, ontology calls, guarded outbound attempts | 0, 0, 0 |
| Browser requests off localhost | 0 of 87 |
| Server time per query (median / p95) | 70 / 135 ms, almost all of it database |
| Click to last query response, in-page (median / max) | 132 / 251 ms |
| Click to last screen change, in-page (median / max) | 169 / 278 ms |

The guard is process-level, not a firewall. The database driver opens its sockets in C,
outside the hook. A coarse connection sampler saw only loopback addresses, but it caught
just 2 of 42 short-lived connections, so it is a spot check, not proof.

## How much code remained

| Part | Lines |
|---|---|
| Runtime, Python | ~1,400 |
| Runtime, browser | ~1,640, of which about 680 are the shell's theme and navigation, added later |
| Builder | ~2,500 |
| Tests | ~2,200 (178 Python tests, none calling Claude or AO, plus Playwright suites) |
| **Per app** | **0**: each app is a generated bundle |

The integration layer isn't trivial. Much of it does work that neither upstream
project does for this use:

- static checking of OpenUI programs;
- parse-tree admission of SQL;
- typing parameters;
- re-executing SQL instead of trusting AO's rows.

None of it names a customer, a metric or a table.

## What I'd change

> **[AUTHOR: these follow from the recorded findings. Reorder or cut to taste.]**

- **Certify semantics before generating, and say so.** Every reliable result here sat on
  a certified metric. A product version would treat metric certification as the real
  authoring step. It would refuse, or loudly flag, any request for a metric nobody has
  certified, instead of quietly starting from 4-in-20.
- **Ask the business questions the majority answers silently.** Bill-to versus invoice
  customer was decided by vote and recorded as an assumption. Decisions like that
  should become clarifying questions at build time. The clarification path exists and
  has offline tests, but it has never run live.
- **Replace the coverage gate.** It fails answerable questions and passes unanswerable
  ones. A schema-grounded check would do better: does the planned question map onto
  certified terms and real relations?
- **Give users a correctness signal they can see.** The reference SQL that caught every
  semantic error was an evaluation tool, not a feature. A real user sees only the
  assumptions drawer. Claude's hedged assumptions on the wrong measures suggest a cheap
  first warning to show at Save.
- **Harden the runtime boundary.**
  - Make the timeout unchangeable by the role.
  - Enforce egress at the network, not in the process.
  - Add users, roles and row-level security.
- **Stop paying for a cache nobody reads**, or make the UI prompt stable across builds
  so that it can be read.
- **Test more widely.** One dataset, two apps and six trials on one day leave
  generality and reliability open. A third app, comparing products over two periods,
  was planned and not attempted.

## The trouble, in one sentence

Making a generated application deterministic is an engineering problem with known
answers: parse trees, allowlists, typed contracts, read-only roles and static checks.
Making it *correct* is a semantic problem. Here it was solved only by stating the
business's definitions explicitly, before any generation, and then checking the result
against references the builder never saw. A generated app inherits its meaning from
the data layer it was built on. If that meaning is wrong, the app is wrong
deterministically.

## Appendix: the record

For readers checking the work rather than reading the story: everything done by
hand, the experiment's five questions with short answers, and the deliverables.

### The manual work, all of it

- two ontology changes, the first taking about 10 minutes;
- two pipeline fixes found by failed builds (re-reading coverage, and always passing the
  selection);
- two planner-prompt changes:
  - the date template made domain-neutral after app 1;
  - master-detail queries told to list the selection among their controls, with the
    selection fix;
- the `@FormatMoney` and `@FormatNumber` functions, added after app 1 showed
  unformatted money;
- one sign-in to mint the AO token;
- Windows workarounds for the seed and the vendor clones.

Nothing in either app's queries or interface was edited by hand.

### The five questions the experiment set out to answer

**Can Auto Ontology discover the right semantics and produce SQL that can be reused
outside its UI?**

- **Reusable SQL: yes.** Every answer inspected was a single schema-qualified `SELECT`
  that ran unchanged under a restricted role. It always named its target database, and it
  parameterised cleanly.
- **The right semantics: only with help.** Out of the box, one wrong generated
  description made the headline metric wrong most of the time. A certified metric
  definition fixed it (17 of 20). Repeated asks with a majority vote then caught most of
  what was left.

**Can an agent turn one-off SQL into typed, parameterised definitions without changing
the meaning?**

- Yes, where "meaning" means AO's meaning. Every parameterisation in the trials was
  admitted on its first attempt. Each was checked by parse-tree equivalence and by row
  equality against AO's own result, then probed with other values.
- Checking whether AO's meaning was the *intended* one needed independent reference SQL.

**Can OpenUI generate a useful interface against query contracts discovered at runtime,
not a fixed set of business tools?**

- Yes. Tool names and schemas come from each app's own query definitions. A spike
  renamed every query id with no frontend change.
- Every generated program passed static validation on its first attempt.
- The gaps were in the stock components (date picker, money formatting, error
  visibility), not in the binding model.

**Can a saved app run independently of Auto Ontology and the model, including filtering,
refresh and navigation?**

- Yes, demonstrated with AO stopped, credentials removed and outbound connections
  blocked in the process.
- The run covered filtering, refresh, reload, paging, navigation and master-detail
  selection.
- 42 of 42 responses equalled the reference SQL.

**How much application-specific code, manual correction, generation time and inference
cost remain?**

- **Application-specific code:** none.
- **Manual correction:** two one-off ontology corrections, made before the apps and not
  for them.
- **Build time:** 2.5 to 7 minutes, mostly AO.
- **Cost:** about $0.25 of Claude per build, plus AO's uncounted NVIDIA usage.
- **At runtime:** zero model calls.

### Deliverables checklist

| Item | Status |
|---|---|
| Pinned versions, reproducible setup, data seed, model settings, licences | Done: `README.md` |
| Four investigation spikes, with capabilities, failures and workarounds | Done: `docs/evidence/A`–`D` |
| Two distinct read-only apps from natural language, same dataset, renderer and execution service | Done, with assisted ontology |
| Saved and reopened through the library with live data and reactive controls | Done |
| One multi-query app and one master-detail app, no bespoke screens or query endpoints | Done |
| Parameterisation and key results checked against independent references; failures published | Done: `docs/evidence/C`, `E`, `F` |
| Saved apps run with inference and AO disabled; runtime measured | Done, process-level guard (second run) |
| Read-only boundary documented; no production-security claim | Done |
| Screenshots, sanitised traces, example bundles, article | Screenshots and traces in `docs/evidence/raw/`, bundles in `examples/apps/`, this two-part series. No video. |
| Third app (stretch) | Not attempted |

The evidence for every number in both parts is in `docs/evidence/`. Each stage has a note, and
`raw/` holds the build traces, run logs and screenshots behind it.

---

*Every number here has a note and raw material in `docs/evidence/`: build traces, run
logs, screenshots and the two example bundles in `examples/apps/`.*
