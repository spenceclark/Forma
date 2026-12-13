# The Application Nobody Built

*Part 1 of 2. What happens when a business app is generated from a sentence, saved, and
then run with the AI switched off. December 2026.*

> I typed one sentence into a form and got back a working sales dashboard. Then I switched
> off every AI service it had been built with, and it kept working.

## What if we stopped building screens?

> **[AUTHOR: your opening, in your own words.** About 150–250 words drawn from your
> own experience: how much enterprise-software effort goes into customer-specific
> screens, dashboards, reports and workspaces. How long "just one more report" takes
> to build. Who asks for them, and how many sit unused. This draft doesn't invent
> any of it.**]**

So here's the question I wanted to answer. How much of a read-only business
application actually needs a developer? I don't mean the platform it runs on. I mean
the part that is different for every customer: the screen, the queries behind it, and
the wiring between them.

To find out, I typed this into a form:

> Build me a sales dashboard for invoiced sales excluding tax. Let me pick a date range,
> starting with calendar year 2015. Show the total for the range, a monthly trend, and a
> breakdown by stock group.

About four minutes later I had this:

![The generated sales dashboard: a date range, the 2015 total, a monthly trend line and sales by stock group](img/light-dashboard.png)

It has a working date range, a total, a monthly trend and a chart by stock group.
Nobody wrote its SQL. Nobody wrote its screen. I saved it to a library, reopened it, and
then switched off every AI service it had been built with. It kept working.

This article is about how that was possible, what it took, and where it falls short.
A companion piece, *The Trouble with Generated Applications*, covers the engineering in
depth.

## The idea in one picture

Two recent open-source projects each looked like half the answer.

**Understanding the data: NVIDIA Auto Ontology.** Point Auto Ontology (AO) at a
database and it builds an *ontology*: a map of the business concepts in it. It records
what each table and column means, in plain language written by a model, and how the
tables relate. You can then ask it a question in English. It answers with an
explanation, the SQL it ran, and sample rows. The hard part of reporting, knowing which
of this database's 49 tables and 547 columns mean "sales", is what it automates.

**Generating the interface: OpenUI.** OpenUI is a compact language for describing user
interfaces, with a standard library of components: tables, charts, date pickers,
buttons. A model writes a short program in it, and a standard renderer draws it. What
matters is that
OpenUI programs can *query data and react*: a date picker can feed a query, and the
query re-runs when the date changes. That makes them small applications, not pictures
of charts or decorated chatbot replies.

**Joining the two.** My hunch was that I could chain them, and use the AI only while
*building*:

```text
  "Build me a sales dashboard..."
                │
  BUILD TIME (AI) ──────────────────────────────────────────
     plan the questions ............................ Claude
     ask the ontology for SQL, three times each .... Auto Ontology
     turn the answers into checked, reusable queries  Claude + code
     write the interface in OpenUI ................. Claude
                │
                ▼
  SAVED APP: about 30 lines of interface + 3 query definitions
                │
  RUN TIME (no AI) ─────────────────────────────────────────
     a standard renderer and query service,
     against the live database
```

The saved app is a small file: about 30 lines of interface program plus three query
definitions. Running it needs a generic renderer and a query service. There is no
model in the loop.

## Meet Forma

Forma is the prototype I built to test this. It has three screens:

- a **Library** of saved apps;
- a **Create** screen, where you type a request and watch the build;
- a **Run** screen, which opens any saved app.

![The Forma library with the two generated apps](img/light-library.png)

The build has five visible stages: planning, discovering, preparing, building and
validating. You see a live preview against real data before deciding to save. Every
app also carries a read-only "How this app was built" drawer that lists its
assumptions, the questions put to the ontology and how strongly the answers agreed.

The data is Microsoft's Wide World Importers sample, a fictional wholesaler with a few
years of orders and invoices, loaded into PostgreSQL.

## Two apps

**The sales dashboard** (above) came first, and it built on the first attempt. One
detail stood out. A stock item can belong to several stock groups, so group totals add
up to more than total sales: 86.5M against 54.0M for 2015. The builder noticed this
while preparing the queries. The interface generator then put a note about it on the
screen, which nobody had asked for.

**The customer explorer** is more demanding. The request:

> Build me a customer explorer for invoiced sales excluding tax. Let me pick a date
> range, starting with calendar year 2015. List the top 20 customers by sales in that
> range. When I pick a customer, show that customer's monthly sales and their invoices
> in the range, with each invoice's date and amount.

The result is a master-detail app. It has a paged top-20 table with a View button on
each row. Choosing a customer fills a panel with their total, invoice count, monthly
chart and invoice list. All of them follow the date range.

![The generated customer explorer, with the second customer selected](img/light-explorer.png)

It didn't work first time. The first build failed a safety check that asks the
ontology whether it understands a question. That check turned out to be inconsistent,
so I changed it to read the answer up to three times. The second build produced queries
that would have shown the same customer forever. A later check caught that, and I fixed
how the builder handles a selection. The third build succeeded in about four and a half
minutes. Both fixes changed the builder, not the app: nothing in either app was edited
by hand.

Both apps run through the same generic screens, renderer and query service. Neither has
a screen or a query endpoint of its own.

## Switching off the AI

"No AI at runtime" is easy to claim from the design, so I set out to prove it.

- **The ontology service was stopped.**
- **Every model and ontology credential was removed** from the server's environment.
- **The runtime refused to start** if any builder or AI library code had been loaded.
- **Outbound connections were blocked from inside the server process.** Before it would
  start, six deliberate attempts to reach the model API and the public internet all had
  to be refused.
- **The browser counted every request to another host.** There were none.

A script then drove both saved apps through a 20-step session: changing dates through
the calendar, paging, picking customers, refreshing, reloading. Every query result was
compared with reference SQL written separately from the builder, for exactly this
check.

![Step 11 of the run: the ontology stopped, outbound connections blocked, the second customer selected](../evidence/raw/F/killswitch/screens/11.png)

*Screenshots from the run itself show the interface as it was then, before a later
visual refresh. The other images in this article show the current interface.*

The first run passed, and I threw it away. Afterwards I found one network path on
Windows that the in-process guard couldn't have caught. The server never used it,
but the guard couldn't have proved that, so I closed the gap and ran everything again.
The figures here are from the second run.

| During the runtime test | Result |
|---|---|
| Model calls | 0 |
| Ontology calls | 0 |
| Query results equal to independently written SQL | 42 of 42 |
| Browser checks | 139 passed, 0 failed (6 known cosmetic limits of the older app) |
| Click to screen updated, within a page (median) | 169 ms |
| Full page loads | 345 to 533 ms |

In an earlier run, also with the ontology stopped and no model keys, I changed the
underlying data from outside the app. The dashboard showed the new figures on Refresh. That is the point of saving *queries* rather than *answers*.

## The numbers

Each request had been written down before its first build and never changed. After
the two apps were saved, I also fixed the success criteria, the reference SQL and the
evaluator in advance, then built each request three more times, back to back, without
changing anything.

| | Result |
|---|---|
| Builds that produced a correct, working app | 5 of 6 |
| Builds that produced a *wrong* app | 0 |
| Time per successful build | about 3 to 7 minutes, mostly waiting on the ontology |
| Claude cost per successful build | $0.23 to $0.25 |
| AI calls while using the saved apps | 0 |
| Screens or queries written by hand, per app | 0 |

The failed build stopped safely at the same ontology check as before. It read "not
understood" three times in a row. If that check were still read only once, as I first
designed it, the customer explorer would have scored 0 of 3.

## What it took, honestly

This only worked with help, and the conditions matter as much as the result.

- **The ontology needed two corrections, made once by hand.** Auto Ontology's generated
  description of one column was wrong. It said "quantity times unit price" for a figure
  that includes tax. Asked for sales *excluding* tax, it then gave tax-*including*
  figures under a confident "excl. tax" label. I corrected the description and added
  one certified metric definition, "Amount Excluding Tax". Neither was made for a
  particular app, but both apps rely on them.
- **The fix had to state the metric outright.** Correcting the description alone
  barely helped: the right answer 4 times in 20. Certifying the metric as SQL took it
  to 17 in 20. Asking every question three times and taking the majority caught most
  of the rest.
- **The correctness checks relied on separately written reference SQL.** It sits
  outside the build, and a real user wouldn't have it. Without it I couldn't have told a right app from a
  confidently wrong one.
- **It is small.** One sample database, two apps, both about invoiced sales, and six
  trial builds on one day. That is an illustration, not a benchmark.
- **Some costs are uncounted.** Auto Ontology ran on NVIDIA's hosted models. Its usage
  isn't visible from outside, so it isn't in the cost figures.
- **The blocking was process-level.** The guard was inside the server, not a firewall.
- **It isn't production software.** The apps are read-only and tightly bounded, but
  there are no user accounts, roles or tenants.
- **There is still code.** About 1,600 lines of generic browser code, 1,400 lines of
  generic runtime and 2,500 lines of builder. None of it is specific to an app.

## What does this mean for business software?

> **[AUTHOR: this section is a draft for you to rewrite in your own voice.** It sticks
> to what the experiment supports.**]**

Conventional application development isn't obsolete. Nothing here touches workflows,
writes, permissions or the hundred decisions that go into a real product. What changes
is the cost of one particular kind of software: the read-only screen that answers "show
me X by Y for a period I choose".

If another such screen costs minutes and cents instead of developer-days, a few
questions follow.

- **What is the engineer's job?** In this experiment it moved. It stopped being screens
  and became the platform underneath them: the query service, the safety checks, the
  component library and, above all, the definitions of what the business's numbers
  mean. The only hand-made fixes that mattered were to the ontology.
- **Who checks that a generated app is right?** Every guardrail around the SQL worked.
  What went wrong was always *meaning*: tax in or out, which customer a sale belongs
  to. A generated app can be consistently, permanently wrong while looking perfect.
  That is the subject of Part 2.
- **Could users build their own workspaces?** Over a well-described data layer with
  certified metrics, a request like the ones above is something a business user could
  type. The open question is how they would know when to trust the result.

The most interesting result isn't that an AI produced an app. It is that, once
produced, the app no longer needed the AI. It behaves like ordinary software:
predictable, fast, cheap to run, and as correct as the definitions it was built on.

## Next: the trouble with generated applications

Part 2 is for anyone who finished this and thought "hang on, how did that actually
work?" It covers the builder, the checks on the generated SQL, where OpenUI fell short,
how I measured correctness, and why making the app deterministic turned out to be the
easy part.

The code, the evidence and the raw results behind every number here are in this
repository, under `docs/evidence/`.
