# The Application Nobody Built

*Part 1 of 2. What happens when a business app is generated from a request, saved, and
then run with the AI switched off. December 2026.*

> Here's the 70-second version of what I built, before getting into why I built it and
> what I found.

[![Forma: generate an application, then switch off the AI. Play the 70-second demo on YouTube.](img/video-poster.jpg)](https://www.youtube.com/watch?v=cxD_JVtsO1A)

*The 70-second demo, on YouTube.*

## What if we stopped building screens?

So much of life building enterprise applications is fielding requests for customer-specific
views, queries, dashboards and screens.
A lot of time gets spent designing and building those, or going the other direction and developing query builders,
dashboard builders, form builders etc. But there are always those extra requests that don't quite fit the
framework you built, and require developers to go back in and expand the framework.
You soon end up in config and version hell trying to manage JSON versions across customers,
with a codebase that keeps getting things tacked on to the sides.

And even then, how many of these views end up going unused because they weren't quite
what the customer wanted? Or requests come back in for changes that have to get prioritised over other work.

So here's the question I wanted to answer. How much of a read-only business
application actually needs a developer? I don't mean the platform it runs on. I mean
the part that is different for every customer: the screen, the queries behind it, and
the wiring between them. Could we use AI to help users build exactly what they want
with no technical skills needed?

To find out, I typed this into a form:

> Build me a sales dashboard for invoiced sales excluding tax. Let me pick a date range,
> starting with calendar year 2015. Show the total for the range, a monthly trend, and a
> breakdown by stock group.

About four minutes later I had this:

![The generated sales dashboard: a date range, the 2015 total, a monthly trend line and sales by stock group](img/light-dashboard.png)

It has a working date range, a total, a monthly trend and a chart by stock group.
Nobody wrote SQL for this app, nobody added API endpoints, and nobody wrote its screen.
I saved it to a library, reopened it, and then switched off every AI service it had been built with. It kept working.

This article is about how that was possible, what it took, and where it falls short.
Part 2, *The Trouble with Generated Applications*, will cover the engineering in
depth.

## Two halves of the answer

I'd recently read about two open-source projects. Each looked like half the answer.

**Understanding the data: [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology)** was the first half.
Point Auto Ontology (AO) at a database and it builds an *ontology*: a map of the business concepts in it.
It records what each table and column means, in plain language written by a model, and how the
tables relate. You can then ask it a question in English. It answers with an
explanation, the SQL it ran, and sample rows. The hard part of reporting, knowing which
of this database's 49 tables and 547 columns mean "sales", is what it automates.

**Generating the interface: [OpenUI](https://www.openui.com/)** was the second half.
OpenUI is a compact language for describing user interfaces, with a standard library of
components: tables, charts, date pickers, buttons. A model writes a short program in it,
and a standard renderer draws it.
OpenUI programs can also *query data and react*: a date picker can feed a query, and the
query re-runs when the date changes. That makes them small applications that hold state
and fetch live data.

**Joining the two** was the missing piece, and the part I built. Auto Ontology can work
out how to answer a business question, but I didn't want it doing that every time someone
changed a date filter. I needed to turn its SQL into reusable, parameterised queries, and
give OpenUI enough information to build an application around them.

Claude does that. It plans which questions to ask the ontology, turns the
answers into queries that take parameters, and writes the OpenUI program, with code
checking its work at each step. My hunch was that all of the AI could stay on the
*build* side:

![How Forma works. At build time, with models: a request such as "Build me a sales dashboard" goes through four steps. Claude plans the questions; Auto Ontology is asked for SQL three times each and the majority wins; Claude and code make the queries reusable and check them; Claude writes the interface in OpenUI. The result is a saved application of about 30 lines of interface and 3 query definitions. At run time, with no AI, a renderer and query service talk to the live database.](img/light-build-run.png)

The saved app is a small file: about 30 lines of interface program plus three query
definitions. Running it needs a generic renderer and a query service. There is no
model in the loop.

If you work with data, this probably sounds like Power BI Copilot, Looker or any
text-to-SQL tool over a semantic layer. Those are the closest neighbours, but their AI works one
question at a time: you ask, a model writes or picks a query, and you get an answer. Forma uses the models once, to produce a saved application with parameterised
queries and its own controls, and then runs it with no model at all. Auto Ontology plays
the part of the semantic layer, except that a model drafted it rather than a data team.

It's also different from AI app builders like Lovable or Replit, which generate a
separate codebase for each app. Forma generates a small application definition that runs
inside an existing platform, over an existing database, using an existing component
library.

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

The data is Microsoft's [Wide World Importers](https://learn.microsoft.com/en-us/sql/samples/wide-world-importers-what-is?view=sql-server-ver17) sample database, a fictional wholesaler with a few years of orders and invoices, loaded into PostgreSQL. *Microsoft
released it with SQL Server 2016, which is why the data in this article runs from 2013 to 2016.*

## Two apps

**The sales dashboard** (above) came first, and it built on the first attempt. A stock item can belong to several stock groups, so group totals add
up to more than total sales: 86.5M against 54.0M for 2015. The builder noticed this
while preparing the queries. The interface generator then put a note about it on the
screen, which nobody had asked for:

![The note the generator added above the stock group chart: a stock item can belong to several stock groups, so group totals can add up to more than total sales](img/light-stock-group-callout.png)

**The customer explorer** is more demanding. The request:

> Build me a customer explorer for invoiced sales excluding tax. Let me pick a date
> range, starting with calendar year 2015. List the top 20 customers by sales in that
> range. When I pick a customer, show that customer's monthly sales and their invoices
> in the range, with each invoice's date and amount.

The result is a master-detail app. It has a paged top-20 table with a View button on
each row. Choosing a customer fills a panel with their total, invoice count, monthly
chart and invoice list. All of them follow the date range.

![The generated customer explorer, with the second customer selected](img/light-explorer.png)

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

![During the runtime test, Auto Ontology was stopped, model API credentials were removed and outbound connections blocked, and the Forma builder was not loaded. Only the renderer and query service, and the live PostgreSQL database, were running.](img/light-runtime-status.png)

| During the runtime test | Result |
| --- | --- |
| Model calls | 0 |
| Ontology calls | 0 |
| Query results equal to independently written SQL | 42 of 42 |
| Browser checks | 139 passed, 0 failed (6 known display limitations of the older app) |
| Click to screen updated, within a page (median) | 169 ms |
| Full page loads | 345 to 533 ms |

## The numbers

Each request had been written down before its first build and never changed. After
the two apps were saved, I also fixed the success criteria, the reference SQL and the
evaluator in advance, then built each request three more times, back to back, without
changing anything.

![Headline numbers: 3 to 7 minutes per successful build, mostly waiting on the ontology; $0.23 to $0.25 Claude cost per successful build; 169 ms median from click to screen updated, within a page; 0 AI calls while using the saved apps in the tested sessions](img/light-headline-numbers.png)

| | Result |
| --- | --- |
| Builds that produced a correct, working app | 5 of 6 |
| Builds that produced a *wrong* app, as far as the correctness checks could tell | 0 |
| Time per successful build | about 3 to 7 minutes, mostly waiting on the ontology |
| Claude cost per successful build | $0.23 to $0.25 |
| AI calls while using the saved apps, in the tested sessions | 0 |
| Screens or queries written by hand, per app | 0 |

The sixth build was rejected rather than producing an app. An ontology check came back
"not understood" three times in a row, so the builder stopped. Part 2 explains why the
builder reads that check up to three times before giving up.

## What it took, honestly

This only worked with some tweaks along the way.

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
  outside the build, and a real user wouldn't have it. Without it I couldn't have told a right app from a confidently wrong one.
- **It is small.** One sample database, two apps, both about invoiced sales.
- **Some costs are uncounted.** Auto Ontology ran on NVIDIA's hosted models on its free tier. Larger projects could incur costs here. It can also use an OpenAI-compatible model API.
- **It isn't production software.** The apps are read-only and tightly bounded, but
  there are no user accounts, roles or tenants.
- **There is still code.** About 1,600 lines of generic browser code, 1,400 lines of
  generic runtime and 2,500 lines of builder. None of it is specific to an app.

## What does this mean for business software?

Conventional application development isn't obsolete. Nothing here touches workflows,
writes, permissions or the hundred decisions that go into a real product. What changes
is the cost of one particular kind of software: the read-only screen that answers "show
me X by Y for a period I choose".

That doesn't mean the development effort went away. Those 5,500 lines had to exist
before the first app could, and even the second app needed two fixes to the builder
before it would build. The effort went into a reusable platform instead of into each
application. Once the builder was settled, the next app was another request. I rebuilt
each one three more times without touching the code.

If another such screen costs minutes and cents instead of developer-days, a few questions follow.

- **What is the engineer's job?** In this experiment it moved. It stopped being screens
  and became the platform underneath them: the query service, the safety checks, the
  component library and, above all, the definitions of what the business's numbers
  mean. No app was fixed by hand. The fixes went into the ontology and the builder,
  which every app shares.
- **Who checks that a generated app is right?** The SQL guardrails passed every test I
  ran. The hardest failures were about *meaning*: tax in or out, which customer a sale
  belongs to. The other failures stopped the build loudly; a wrong meaning doesn't. A generated app can be consistently, permanently wrong while looking perfect.
  That's the subject of Part 2.
- **Could users build their own workspaces?** Over a well-described data layer with
  certified metrics, a request like the ones above is something a business user could
  type. The open question is how they would know when to trust the result.

Business users want to do their jobs, and sometimes the software they have doesn't quite let them. Today the answer is another
enhancement request, another spreadsheet export or another bespoke screen. This gives
them, and the people who build their software, another option.

Once produced, the app no longer needed the AI. It behaves like ordinary software:
predictable, fast, cheap to run, and as correct as the definitions it was built on.

**AI at build time. Conventional software at runtime.**

## Next: [the trouble with generated applications](2-the-trouble-with-generated-applications.md)

Part 2 is for anyone who finished this and thought "hang on, how did that actually
work?" It covers the builder, the checks on the generated SQL, where OpenUI fell short,
how I measured correctness, and why making the app deterministic turned out to be the
easy part.

The code, the evidence and the raw results behind every number here are in this
repository, under `docs/evidence/`.
