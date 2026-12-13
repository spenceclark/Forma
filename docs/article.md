# The Application Nobody Built

*Generate once, run without AI. An experiment with NVIDIA Auto Ontology, Claude and
OpenUI on the Wide World Importers database, December 2026.*

This was typed into a form:

> Build me a customer explorer for invoiced sales excluding tax. Let me pick a date
> range, starting with calendar year 2015. List the top 20 customers by sales in that
> range. When I pick a customer, show that customer's monthly sales and their invoices
> in the range, with each invoice's date and amount.

On the third attempt, after two failed builds had each forced a change to the builder
(more on both below), that build took about four and a half minutes and produced an
app. It has:

- a date range;
- a paged top-20 table with a View button on each row;
- a panel for the selected customer, with a total, an invoice count, a monthly bar chart
  and a paged invoice table.

Nobody wrote its SQL or its interface. It was saved to a library.

![The Create screen after build 3: five stages passed, and a live preview with Save enabled](evidence/raw/E/screens/3-create-build3-preview.jpg)

Then the ontology service was stopped. Model and ontology credentials were cleared from
the server's environment. An outbound-connection guard was installed and checked: six deliberate connection
attempts, to the model API and to a public IP, all had to be refused before the server
would start. The saved app was then driven through a scripted 20-step session together
with a second generated app, a sales dashboard. The session changed dates through the
calendar, paged, selected customers, refreshed and reloaded.

| Measure | Result |
|---|---|
| Browser checks | 145: 139 passed, 0 failed, and 6 known formatting limitations of the older app |
| Query responses equal to independent reference SQL | 42 of 42 |
| Model calls | 0 |
| Ontology calls | 0 |
| Outbound connection attempts seen by the in-process guard during the run | 0 |
| Server time per query (median, p95) | 70 ms, 135 ms |
| Click to last query response, in-page steps (median, max) | 132 ms, 251 ms |

![Step 11 of the kill-switch run: AO stopped, egress guarded, the second customer selected](evidence/raw/F/killswitch/screens/11.png)

That is the whole claim, and it is a narrow one. It is not that enterprise software can
be generated. It is this: a useful read-only app can be composed on demand from a
semantic data layer, validated query contracts and a fixed component library, and then
run like ordinary software. Most of what follows is about the conditions attached to
that claim, which matter as much as the claim.

## Three parts, and where the AI stops

**1. A data-discovery agent, at build time only.** NVIDIA Auto Ontology (AO) ingests a
database and compiles an ontology: terms, column descriptions written by a model, and
foreign-key edges. You ask it a question in English and it answers with prose, SQL and
sample rows. Here it ran on NVIDIA's hosted Nemotron models. Forma uses AO through its
REST API with a fixed token. Every question is asked statelessly, three times, with the
relevant certified metric definition attached as evidence.

**2. Query artefacts.** AO's SQL is a one-off answer to a one-off question. It has
literal dates and ids, no types, and floats for money. Forma turns each answer into a
*query definition*: SQL with `$n` placeholders, typed and bounded inputs, output
columns, and provenance.

- Claude proposes the parameterisation.
- Deterministic code decides whether to accept it:
  - the parse tree must be a single `SELECT` from an allowlist of node types;
  - it must equal AO's original once the literals are swapped for placeholders;
  - run with the original values, it must return exactly the rows AO's own SQL
    returns;
  - date bounds must follow a naming convention that the checker enforces on the tree.
- The SQL that was checked is, byte for byte, the SQL that runs.

**3. A UI runtime.** Claude writes an OpenUI Lang program against the query contracts,
which reach it as tool specs. A build-time checker validates the program statically,
because OpenUI's parser does not check tool names, arguments or field references. At
runtime the stock OpenUI renderer draws it, and every tool call becomes `POST
/api/apps/{app}/queries/{query}/run`. That endpoint:

- runs the query as a read-only database role, in a read-only transaction, with a
  timeout and a row cap;
- never accepts SQL from the browser;
- never sends SQL to it in runtime-only mode.

**The saved app** is a JSON bundle: about 30 lines of OpenUI program and three query
definitions. The two examples are in `examples/apps/`.

Build pipeline, as run in the trials:

```
request ─► plan (Claude) ─► coverage check (AO, up to 3 readings)
        ─► 3 asks per question (AO) ─► majority by result values
        ─► admission (parse tree, equivalence, row equality) ─► parameterise (Claude, probed)
        ─► UI program (Claude) ─► static validation ─► draft ─► Save
```

At runtime only the last box exists.

## Two apps

**App 1, the sales dashboard** (Spike D):

- **Request:** "a sales dashboard for invoiced sales excluding tax … a date range …
  the total for the range, a monthly trend, and a breakdown by stock group."
- **What it tests:** three queries share one date range.
- **What the generator did unasked:** it turned the parameteriser's note that stock
  groups overlap into an on-screen callout. They do overlap: the nine groups add up to
  86.5M against a 54.0M total.

**App 2, the customer explorer** (Phase E) above, is master-detail:

- The detail queries take the customer id that the master query returned.
- The ontology is never asked to resolve a customer name.

Both apps go through the same generic Library, Create and Run screens, the same
renderer and the same execution endpoint. Neither has a business-specific React screen
or query endpoint. A search of `frontend/src` finds no query id and no business term.
The only exception is the example sentence in the Create screen's placeholder.

![Kill-switch step 4: the sales dashboard on January to March 2016](evidence/raw/F/killswitch/screens/04.png)

*App 1 still shows `$13098576.8`: no thousands separators, and the trailing zero
dropped. It was generated before the formatting functions existed. Saved bundles are
immutable, so it keeps that. Apps built later use `@FormatMoney`.*

The spec's third, stretch app (product performance over two periods) was not
attempted.

## Turning it off

"Zero inference at runtime" is easy to assert from the code, so the experiment set out
to prove it instead.

- **AO** was stopped (`docker compose stop`). Its port refused connections.
- **Credentials:** the launcher cleared every model and ontology credential variable from
  the server's environment. Only two stray provider variables had been set, and both
  were removed. The real keys stay in `.env` next to the process. The runtime's
  settings read only the database connection fields from that file.
- **Imports:** `--runtime-only` refuses to start if the builder package or the Anthropic
  SDK has been imported.
- **Outbound connections** were blocked inside the process. A Python audit hook refuses
  DNS lookups of non-local names and connects to non-loopback addresses, and the asyncio
  connect path is wrapped too. The server would not start until six positive controls
  had been refused.
- **The browser** refused and counted any request to another host. There were none,
  out of 87.
- **Timezone:** the run used `Pacific/Kiritimati` (UTC+14), so that any date
  off-by-one would show up in the query arguments.

The first kill-switch run passed and was then discarded:

- A check afterwards found that on Windows' asyncio proactor loop, a connect to a
  numeric IP address raises no audit event. `asyncio.open_connection("1.1.1.1", 443)`
  got through.
- The runtime never made such a call. Even so, the guard could not have caught one.
- The wrapper was added, the controls were extended to cover it, and the whole run was
  repeated. The numbers above are from the second run.

The guard is still process-level, not a firewall. The database driver opens its sockets
in C, outside the hook. A coarse connection sampler saw only loopback addresses, but it
caught 2 of the 42 short-lived database connections, so it is a spot check, not proof.

Spike D also changed the data while AO was stopped, through a write outside the app.
The saved app showed the change on Refresh, which is the point of saving queries rather
than answers.

## What the model misunderstood

The interesting failures were all semantic. Every guardrail around the SQL worked. The
meaning is what went wrong.

**1. One wrong column description poisoned the metric.** AO's compile described
`invoicelines.extendedprice` as "quantity multiplied by unit price". The data says
otherwise: on all 228,265 invoice lines, it equals quantity × unit price *plus tax*.

- Asked for "invoiced sales excluding tax", AO summed that column and labelled the
  result "excl. tax". In Spike A, 3 of 5 answers were wrong this way, each with a
  confident label.
- AO's own chat UI got the monthly question wrong the same way, minutes after the REST
  API got it right.

![AO's native chat UI: the monthly question answered with SUM(extendedprice), described as "before tax"](evidence/img/A-native-ui-monthly-2015.jpg)

Correcting the description was not enough. After a certified fix, the tax-sensitive
questions came back right 3 of 4 times in one run and 0 of 4 in the next. Spike C then
measured three conditions, each with 20 asks:

| Condition | Exact match with reference SQL | Used the tax-inclusive column |
|---|---|---|
| Corrected description only | 4 / 20 | 12 / 20 |
| + the metric definition passed as AO `evidence` on each ask | 15 / 20 | 1 / 20 |
| Metric certified in the ontology as SQL ("Amount Excluding Tax") | 17 / 20 | 1 / 20 |

The lever has to *state* the metric. So every app here is built on an **assisted**
ontology:

- the corrected Extended Price description;
- the certified "Amount Excluding Tax" SqlAttribute.

Both were made by hand, once, and neither was made for a particular request. Both apps
then asked for exactly the metric that had been certified. A request for a metric
nobody had certified would start from the 4-in-20 baseline.

**2. Agreement is not correctness without a lever.** On the corrected description alone,
four of five asks for sales by stock group agreed on the wrong, tax-inclusive figure. A
"majority of N" check would have admitted it with confidence. With a lever in place,
the majority was right on 7 of 8 question–condition pairs. The eighth had no majority,
and the check reported it as ambiguous.

**3. Admission proves the wrong thing, on purpose.** Admission shows that the reusable
query returns exactly what AO's answer returned. It cannot show that AO's answer was
right. In Spike C, 3 of 6 admitted definitions were tax-inclusive, and only the
hand-written reference SQL caught them. That reference SQL is an *evaluation* tool. It
sits outside the build path, and a real user would not have it. Without it, none of the
correctness numbers in this article would exist.

**4. The same words, different businesses.** In the build trials, one of three answers
for "top customers" grouped invoices by bill-to customer. That makes two head offices
the top customers at about 16.6M each. The other two answers grouped by the invoice's
own customer, where the top customer has 149,631.70.

Earlier, another dissenting answer took customer names from a history table and lost
customers in the join. Majority voting caught both. But the business choice ("sales
belong to the customer on the invoice") was never asked of the user. It appears only
as an assumption in the app's read-only "How this app was built" drawer.

**5. Names are not ids.** Asked about "Wingtip Toys (Cadogan, PA)", AO once resolved a
different Wingtip Toys branch. The customer explorer avoids the problem by design: it
never asks AO to resolve a name, and the detail queries take the id the master query
returned.

**6. The coverage gate is weak in both directions.** Before asking, Forma reads AO's
"coverage" score for each question and requires 1.0.

- **It fails answerable questions.** The two customer-specific questions read 0.8333 in
  2 of 5 readings, naming no missing entity. That stopped the first build of app 2,
  shown below. Forma now reads coverage up to three times.
- **It passes an unanswerable one.** A question about the daily temperature in each
  delivery city reads 1.0 in most readings, and WWI has no weather data.

So coverage only screens out some questions. Correctness rests on agreement, admission
and the reference checks.

![Build 1 of app 2 failing at the coverage gate (0.8333)](evidence/raw/E/screens/2-create-build1-failed-coverage.jpg)

**7. The builder's own mistakes.**

- **Selection kept as a literal.** In build 2 of app 2, the planner did not list the
  selected customer as a control, so the parameteriser kept `customerid = 996` as a
  literal. A gate refused the build, because no input defaulted to the selected id.
  Without that gate, the app would always have shown one customer. The pipeline now
  always adds the selection as a control.
- **Prompt wording.** In Spike D, the planner's prompt template happened to contain the
  request's own phrases ("for invoices dated from", "excluding tax"). It was made
  domain-neutral before the next app.

## How reliable is it?

Three independent builds per app were run from the frozen requests, back to back. The
rules were committed before the first trial, and nothing was rerun.

| | Valid | Correct | Usable |
|---|---|---|---|
| App 1, sales dashboard | 3 / 3 | 3 / 3 | 3 / 3 |
| App 2, customer explorer | 2 / 3 | 2 / 3 | 2 / 3 |

- **The failed trial** stopped at the coverage gate: the invoices question read 0.8333
  on all three readings. Two of the successful app 2 builds needed a second or third
  reading. With a single reading, as originally designed, app 2 would have scored 0 of
  3.
- **No build produced a wrong app.** Every valid build matched the reference SQL for
  every query, over three date ranges and two customers per range.
- **Usability:** every valid app loaded with no errors and re-queried when a date was
  picked in the calendar. Both valid customer explorers changed customer on selection.
- **Build time** was 154 to 403 s, mostly spent waiting on AO. Single asks took up to
  171 s.
- **Cost:** about $0.23 to $0.25 of Claude per successful build at list price ($0.08
  for the failed one), and $1.28 for all six. AO's NVIDIA model usage is not visible from outside AO and is not costed here.
- **Repairs:** no build needed a UI repair, and none asked the user a clarifying
  question. Both paths exist and have offline tests, but neither has run live.

Three trials on one day, against one ontology state, is illustrative, not a benchmark.

## Against the native experience

AO's own chat UI is the natural comparison, and it is not like for like.

- **AO's chat UI:**
  - gives prose, SQL, a static chart, and a CSV export;
  - has no date control, parameter, refresh or drill-down;
  - takes a new agent run for every new date range: 20 to 60 s in the UI, and 14 to
    102 s per question over REST. Each run is a new chance of the extended-price
    mistake.
- **The generated app:**
  - asks AO nine times at build time;
  - after that, changes its date range in about 0.1 to 0.25 s, against current data;
  - gives the same answer every time.

The comparison here is the one UI question from Spike A plus those latencies. No larger
side-by-side was run.

## How much code remained

Counted from the tracked source in the repository:

| Part | Lines | What it is |
|---|---|---|
| Runtime, Python | ~1,400 | runtime API, query definitions and admission, executor, library store, settings |
| Runtime, browser | ~1,640 | Library, Create and Run screens; a `DatePicker` override (OpenUI's store drops a second `Date`); two formatting functions; an error banner; the shell's theme, top bar and stylesheet (about 680 of the lines, added after the investigation and none of them per app) |
| Builder | ~2,500 | plan, discover (AO client), parameterise, UI generation, the builder service with SSE, and the OpenUI build-time CLI (prompt, static validation, bundling) |
| Tests | ~2,200 | 178 Python tests, none calling Claude or AO, plus Playwright suites |
| Scripts | ~1,600 | spikes, trials, reference SQL, the kill-switch launcher |
| **Per app** | **0** | Each app is a bundle: 27 or 35 lines of OpenUI program plus three query definitions, all generated |

There is also a 370-line stub API left over from the OpenUI spike.

The integration layer is not trivial. Much of it does work that neither upstream
project does for this use:

- static checking of OpenUI programs;
- parse-tree admission of SQL;
- typing parameters;
- re-executing SQL instead of trusting AO's rows, which carry money as floats and dates
  as UTC timestamps.

Four OpenUI defects turned up. Three needed workarounds:

- a store bug that breaks the date picker after the first pick;
- failed queries that are invisible by default;
- dev mode loading the devtools from a CDN.

The fourth, an error banner that can go stale, was left alone: Retry clears it.

None of it is specific to sales or customers.

**The manual work, all of it:**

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

## The five questions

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

## What this does not show

- **Generality.** One dataset and two apps, both about invoiced sales. The stretch app
  was not attempted.
- **Reliability.** Three trials per app, on one day, against one ontology state. The
  second app's success depended on reading the coverage score up to three times.
- **Correctness without a reference.** The reference SQL that caught AO's mistakes was
  written by hand for evaluation. A user would see only the assumptions drawer.
- **Security.** The runtime is read-only and bounded, but there are no users, roles or
  multi-tenancy, and none of it has been hardened for production.
  - Afterwards, the runtime-only build was put on a small VM behind an access-controlled
    tunnel, as a separate exercise outside this experiment.
- **Clarifying questions and UI repair** exist in the pipeline but have never run against
  the live services.
- **Cost of the ontology itself.** AO's model calls are not visible from outside it, so
  this article does not cost them.

## Checklist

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
| Screenshots, sanitised traces, example bundles, article | Screenshots and traces in `docs/evidence/raw/`, bundles in `examples/apps/`, this article. No video. |
| Third app (stretch) | Not attempted |

The evidence for every number here is in `docs/evidence/`. Each stage has a note, and
`raw/` holds the build traces, run logs and screenshots behind it.
