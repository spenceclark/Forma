# Spike B: OpenUI running with no model

Run on 13 Dec 2026 on Windows 11, Node 24.21.0 / npm 11.19.0, Python 3.14 via uv, Chrome 159.

## Verdict: PASS, with four upstream defects worked around

Pass condition (§9B): a program loaded from disk renders in a fresh browser session, calls a tool whose name and schema came from a query contract at runtime, and re-queries when a control changes. No model is involved.

All three parts were shown by running them:

- **Loaded from disk.** The bundle is read from `examples/spike-b/*.bundle.json` on every request by the stub API. The browser fetches it from `/api/apps/{app_id}/bundle`; it is not a Vite import.
- **Fresh session.** Playwright drives system Chrome with a new, empty profile for each context. 34 of 34 checks passed (`tests/browser/spike-b.e2e.mjs`). I also checked by hand in the desktop browser pane.
- **Tool name and schema from the contract.** The `toolProvider` map is built from `bundle.queries` at runtime. A second bundle renames both query ids (`q_rev_by_cust_v7`, `q_cust_inv_v3`) and works with no frontend change. A scan of `frontend/src` finds no query id anywhere.
- **Re-query on change.** Date pickers, a row button, a Select, a typed Input, the Refresh button (`@Run`) and the 4th-argument refresh timer each trigger a re-query. The checks confirm each one against the stub's request log.

I did not need the fallback (a single generic `execute_query(query_id, params)` dispatch). Per-app tool names work directly.

**Why the PASS is qualified.** The parts that make this production-shaped need Forma-side code on top of OpenUI:

- a static checker, because the parser does not check tools, arguments or plucks;
- a DatePicker override, because of a store bug;
- an error banner, because a failed query is otherwise invisible;
- a dev-mode guard against remote code.

Details for each are below. None of them is bespoke UI. They are a library override of one component, host chrome around the stock Renderer, and build-time tooling.

## Pinned versions

| Package | Version | Notes |
|---|---|---|
| `@openuidev/lang-core` | 1.3.0 | parser, prompt generation, query manager, store |
| `@openuidev/react-lang` | 1.3.0 | `Renderer` |
| `@openuidev/react-ui` | 0.20.3 | `openuiLibrary` (genui-lib) + CSS + `ThemeProvider` |
| `@openuidev/react-headless` | 0.20.3 | peer of react-ui |
| transitive: `@openuidev/react-components` 0.0.6, `@openuidev/devtools` 0.3.2, `@openuidev/observability` 0.0.4, `react-day-picker` 9.14.0 | | |
| react / react-dom | 19.3.1 | |
| zod | 4.6.7 | OpenUI needs Zod 4 (`zod/v4`) |
| zustand | 4.5.7 | peer of react-ui |
| vite / @vitejs/plugin-react | 8.4.2 / 6.3.1 | |
| typescript | 7.0.2 | `tsc --noEmit -p .` is clean |
| tsx | 4.23.16 | runs the CLI |
| playwright | 1.66.0 | in `tests/browser/`, uses system Chrome (`channel: "chrome"`), no browser download |
| Python side | fastapi 0.168.0, pydantic 2.14.4, uvicorn 0.56.0 | already in `uv.lock`, unchanged |

Every npm version is pinned exactly, and `frontend/package-lock.json` and `tests/browser/package-lock.json` exist. Upstream repo HEAD at the time of reading was `thesysdev/openui@d347e54`.

## Setup commands

```bash
# frontend (Vite on 5173; /api is proxied to 127.0.0.1:8100, so the browser only talks to its own origin)
cd frontend
OPENUI_TELEMETRY_DISABLED=1 npm ci   # lang-core's postinstall sends install telemetry otherwise (see below)
npm run dev

# stub runtime API (port 8100)
uv run uvicorn forma.api.stub_runtime:app --port 8100

# build-time CLI (pure functions, no network, no model)
cd frontend
npx tsx tools/openui-cli.ts prompt   --contracts ../examples/spike-b/contracts/*.json
npx tsx tools/openui-cli.ts validate --program ../examples/spike-b/sales.openui --contracts ../examples/spike-b/contracts/*.json
npx tsx tools/openui-cli.ts bundle   --program ../examples/spike-b/sales.openui --contracts ../examples/spike-b/contracts/*.json \
     --app-id spike-b-sales --title "Sales by customer (Spike B)" --out ../examples/spike-b/sales.bundle.json

# browser checks (needs both servers running)
cd tests/browser && npm ci && npm run spike-b      # writes artifacts/spike-b-report.json + screenshots
```

I did not use the upstream template. `npx @openuidev/cli create` offers only `openui-cloud` and `openui-self-hosted`. Both are Next.js chat apps wired to an agent (LangGraph, Vercel AI SDK or Eve), so neither fits a renderer-only app. `frontend/` is a minimal Vite + React app. It uses the stock `openuiLibrary` and the `@openuidev/react-ui` stylesheet, with no custom design system.

## What was built

- **Contracts.** `examples/spike-b/contracts/{sales_by_customer,customer_invoices}.json` hold `query_id`, `title`, `description`, `input_schema` and `output_schema`. Dates are `string`/`format: date`; money is `string`/`format: decimal`.
- **Program.** `examples/spike-b/sales.openui` is hand-written:
  - two DatePickers feed `$start`/`$end` into `sales_by_customer`;
  - a KPI row shows `@Round(@Sum(...),2)` and `@Count`;
  - a `HorizontalBarChart` and a `Table` show the rows;
  - a `truncated` Callout appears when the result was capped;
  - master-detail uses a row button (`@Set($customer, "" + r.customer_id)`) and a Select bound to the same `$customer`, which feed `customer_invoices`.
- **Bundles.** All are written by the CLI and validated before writing:
  - `examples/spike-b/sales.bundle.json`;
  - `sales-renamed.bundle.json`, with the same program and renamed query ids;
  - `probes.bundle.json`, a behaviour-probe program (`probes/probes.openui`).

  The format is `{format, app_id, title, created_at, ui_source, queries[], openui_versions, validation}`. `queries[].stub_fixture` is a spike-only field that stands in for the SQL definition.
- **Stub runtime.** `backend/forma/api/stub_runtime.py` (FastAPI):
  - `POST /api/apps/{app_id}/queries/{query_id}/run` takes `{params}` only, with extra keys rejected.
  - Inputs are validated by a strict Pydantic model built at runtime from the contract's `input_schema` (`create_model`, `extra="forbid"`, `strict=True`). The contract file is the single source of truth.
  - Unknown app or query returns 404. Schema errors return 422 `invalid_params`; business-rule errors return 422 (`invalid_range`).
  - Rows are canned but depend on the parameters, which makes these states reachable through params alone: empty rows for dates outside 2013–2016, `truncated` with more than 10 customers, and an error when end is before start.
  - Each request waits a param-dependent delay (150 ms + up to 600 ms jitter, set by `FORMA_STUB_LATENCY_MS`/`FORMA_STUB_JITTER_MS`), so rapid changes really do arrive out of order.
  - `GET/DELETE /api/_stub/calls` exposes a request log for the tests.
  - It passes `ruff check`, `ruff format --check` and `basedpyright` with 0 errors, as does the whole project; `uv.lock` and `pyproject.toml` are unchanged (checksums verified).
- **`frontend/src/runtime/toolProvider.ts`.** Builds one function per contract, keyed by `query_id`. Each function:
  - normalises the program's args to the input schema: undeclared keys are rejected; a `Date` becomes a local `YYYY-MM-DD`; integer-like strings become integers, since Select values are strings;
  - returns the contract's empty result without calling the server while a required input is `null`/`""` ("not ready");
  - POSTs `{params}`;
  - throws on non-2xx, so the Renderer records a query error instead of plucking fields out of an error body.

  The map is created with `Object.create(null)` and memoised per bundle.
- **`frontend/src/runtime/library.ts`.** `openuiLibrary.extend()` with one override, a DatePicker that stores `YYYY-MM-DD` strings (see defect 1). The app and the CLI use the same library.
- **`frontend/src/App.tsx`.** Lists apps, fetches a bundle and renders `Renderer.Root`. Around the stock content it adds an error banner and a stale marker (see defect 3), plus debug panels for OpenUI errors and tool calls.
- **`frontend/src/runtime/noRemoteDevtools.ts`.** The first import of the entry. It blocks the dev-mode devtools auto-mount (see defect 4).
- **`frontend/tools/openui-cli.ts` + `frontend/tools/check-program.ts`.** The `prompt`, `validate` and `bundle` subcommands. Input comes from file paths and output is one JSON document. Exit codes: 0 ok, 1 invalid program, 2 usage error. `validate` and `bundle` take `--allow <code>…` to downgrade named error codes to warnings, for deliberate probes only.

## Answers to the open questions in §0's OpenUI row

### Versions
lang-core 1.3.0, react-lang 1.3.0, react-ui 0.20.3 (see the table above). react-ui declares `@openuidev/react-lang >=1.2.0 <2.0.0` as a peer.

### Parser / validation API: what can be checked statically

The public API in lang-core:

- `createParser(library.toJSONSchema()).parse(src)` returns a `ParseResult`:
  - `meta.errors` has codes `unknown-component`, `missing-required`, `null-required`, `type-mismatch`, `excess-args`, `unknown-function`, `query-cycle` and `no-root`;
  - `meta.unresolved`, `meta.orphaned` and `meta.incomplete`;
  - `stateDeclarations`;
  - `queryStatements[]` with `toolAST`/`argsAST`/`defaultsAST`/`refreshAST`/`deps`, and `mutationStatements[]`.
- The lower-level `tokenize`, `split`, `parseExpression`, `walkAST` and `dataSources(result)`. The last gives per-component sources (queries, `$vars`, formula text).

What the parser itself checks: component names, positional arity, literal prop types and enum values, undefined references, and unreachable statements. **It does not check tool names, Query argument keys or field plucks.** In a probe, `Query("not_a_tool", …)`, `{end_dat: …}` and `sales.rows.customer_nam` all parsed with zero errors. An undeclared `$end` is silently auto-created as `null`.

`tools/check-program.ts` adds these checks on the parser's own ASTs. Every row below is exercised by `examples/spike-b/probes/invalid.openui`, which gives 26 errors (5 from the parser, 21 from Forma's checks) and exit 1:

| Check | What it catches |
|---|---|
| unknown tool | a tool name not among the bundle's contracts |
| dynamic tool name | a tool name that is not a string literal |
| unknown or missing argument | argument keys checked against `input_schema` |
| literal and `$var`-initial types vs the schema | `"01/02/2016"` for a `format: date` input, `"abc"` for an integer |
| Query default shape | default keys checked against `output_schema` |
| refresh interval | must be a positive number |
| `Mutation()` forbidden | apps are read-only |
| `@ToAssistant` forbidden | no assistant at runtime |
| Button with no action | it would message an assistant |
| `@Run` target | must be a Query |
| Query arguments | must be an object literal |
| field plucks | resolved through query refs, alias statements, `@Sort`/`@Filter` (pass-through), `@First`/`@Last`, `@Each` loop variables and ternaries |
| string field names | the field arguments of `@Sort(rows, "field")` and `@Filter(rows, "field", …)` |
| `@Set` into a Query input | literal values an action writes into a `$var` that feeds a Query are checked against that input |
| decimal strings in 1-D charts | `PieChart`, `RadialChart` and `SingleStackedBarChart` draw strings as 0 (see Decimal handling) |
| parser output | `orphaned` and `unresolved` are treated as errors |

- **Reported as `unchecked`, not passed.** A member chain whose base is not traceable to a query, a non-literal `@Sort`/`@Filter` field, and a computed `@Set` value flowing into a Query input. The shipped program has one: `@Set($customer, "" + r.customer_id)`, which the tool provider and the server check at runtime.
- **What is not checked at all:**
  - the types of computed argument expressions;
  - whether values in display props are literals (invariant 5). That needs a policy on which literals are labels; `dataSources()` is the right hook.
- **Cost.** About 4.5 s per CLI call, nearly all of it importing react-ui (icons) in Node.

### Selection events
**None.** `Table` renders cells as plain text or nodes and has no row-click handler. The chart components (`BarChart`, `HorizontalBarChart` and so on) expose no click or selection callback.

The in-language substitute does work: an action column `Col("", @Each(rows, "r", Button("Invoices", @Set($customer, "" + r.customer_id), …)), "action")`. A Select bound to the same `$customer` also works, and the two stay in sync. Two rules follow:

- Store ids as strings (`"" + id`), because `SelectItem.value` is a string; the seam coerces them back to integers per the contract.
- Before anything is selected, the detail query's required input is `null`. The tool provider treats that as "not ready": it makes no request and returns the empty result. A fresh session makes exactly one request.

### Decimal handling
Keep `Decimal` as strings on the server. Strings work in tables, 2-D charts and builtins, **but not in 1-D charts**:

- **1-D charts.** `PieChart`, `RadialChart` and `SingleStackedBarChart` map any non-number value to 0 (`typeof v === "number" ? v : 0` in react-ui 0.20.3). A pie of decimal strings rendered every slice at 0.0%; the same pie over `@Round(…, 2)` rendered correctly. The validator flags this as `string-values-in-1d-chart`. The probe bundle was built with `--allow string-values-in-1d-chart` to keep that broken pie as evidence.
- **2-D charts.** `Series(values: number[])` accepts plucked decimal strings at runtime. The parser only type-checks literals, and react-ui's charts run values through `toChartNumber` (`Number(str)`, non-numeric → `null`). The probe drew identical SVG paths for strings and for `@Round(…, 2)` numbers in `HorizontalBarChart`, `BarChart` and `LineChart`. `AreaChart` uses the same `toChartNumber` path but was not run.
- **Builtins.** `@Sum`/`@Avg`/`@Min`/`@Max` and arithmetic use lang-core's `toNumber`: float `Number(str)`, with **non-numeric strings silently treated as 0**. So KPIs are float aggregates. Wrap them in `@Round(…, 2)` for display, the one documented display conversion. No drift appeared on the sample data (65873.98 both ways), but the rounding is still required.
- **Tables.** They print the string verbatim (`37842.75`). There is no number formatting: no thousands separators and no currency.

### Cancellation, debounce, races
- **No cancellation.** The query manager calls `toolProvider.callTool(name, args)` with no `AbortSignal`, and no debounce exists anywhere.
- **Per keystroke.** Typing `1001` into an Input bound to a query argument sent 4 requests (`1`, `10`, `100`, `1001`).
- **Out of order.** Responses arrived in the order `1001, 1, 10, 100`, and the final render still showed `1001`'s rows. The query manager drops results whose cache key is no longer current.
- **Keep it that way.** Do not abort in the tool provider. If a user goes A → B → A while A is in flight, the manager reuses A's in-flight entry, so aborting A would surface as a false error. Two statements can also share one tool.
- **Where to limit load.** DatePicker and Select produce one change per pick, so this matters only for free-text inputs. The protection belongs server-side (the executor's semaphore and statement timeout, Spike C). If needed, add a host-side debounce on Input components through a library override.

### Dates
- **Timezones.** With the Forma DatePicker the picked day is sent unchanged in both `Pacific/Kiritimati` (UTC+14) and `America/Los_Angeles` (both checked). The program can start `$start = "2016-01-01"` as a string, and the picker displays it.
- **UX quirks** (cosmetic, unfixed):
  - the calendar opens on the current month, not the selected one;
  - the popover does not close on selection or Escape; its trigger toggles it;
  - the trigger is a `div`, not a button.

### Loading, error, empty, refresh
- **Loading.** The default content dims and shows a spinner while any query loads.
- **Empty rows.** These render cleanly; `@Count(rows) > 0 ? … : TextContent(...)` works, and an empty chart or table shows nothing with no error.
- **Refresh.** `@Run(query)` refetches the same args. A 4th argument of `2` refetched 3 times in 5.2 s.
- **Errors.** Error state is renderer-global: a program cannot read a per-query error or status. See defect 3.

## Upstream defects found, and the workarounds

1. **lang-core store drops a second `Date`, which breaks the stock DatePicker after the first pick.**
   - **Cause.** `createStore().set()` treats two non-array objects with identical own keys as equal. A `Date` has no own keys, so after the first pick (string → Date) every later pick (Date → Date) is discarded. The picker reverts, and the query does not re-run.
   - **Reproduction.** Run with `?library=upstream` (check 22).
   - **Workaround.** `src/runtime/library.ts` overrides `DatePicker`, keeping the upstream calendar component and props schema, so `$var` holds a `YYYY-MM-DD` string. Worth reporting upstream.
2. **Stale error after returning to cached arguments.**
   - **Sequence.** Valid range A is fetched; invalid range B fails; the user switches back to A.
   - **Cause.** A's result is still cached, so nothing is fetched, and the error recorded for B is never cleared.
   - **Effect.** The banner stays even though the data shown is A's correct result. `Retry` clears it (checks 16–17).
   - **Possible host fix (not built).** Call `retry()` on a state change while errors exist.
3. **A failed query is invisible by default.**
   - **Default.** `<Renderer>` keeps rendering the previous values (or the defaults) with no indication. It surfaces errors only via `onError`.
   - **The alternative slot.** `Renderer.Content` instead hides the whole program on any error, including the inputs needed to fix it.
   - **What App.tsx does.** It composes `Renderer.Root` with an error banner (`Renderer.QueryError` + `Renderer.Retry`) and dims the content with a `data-stale` marker.
4. **Dev mode loads remote code.**
   - **Mechanism.** When `NODE_ENV === "development"`, react-lang auto-mounts the devtools widget. `@openuidev/devtools` loads it by dynamic `import()` from `https://cdn.jsdelivr.net/npm/@openuidev/devtools@0/dist/devtools.browser.js`, a floating major version. The egress check caught it.
   - **Production.** Builds fold the block away; `vite build` output contains no `jsdelivr`, `posthog` or `cloudfront` strings.
   - **Workaround.** `noRemoteDevtools.ts` sets react-lang's `Symbol.for("openui.devtools.autoMount")` flag before react-lang loads. Afterwards, every browser request in all test sessions went to `http://localhost:5173` (check 33).

Other things to know:

- **Install telemetry ran.** lang-core has a **postinstall telemetry script**. It posts an install id plus a salted hash of the project identity (git origin or path), the Node/OS versions and the package manager to PostHog via CloudFront.
  - **npm did not block it.** npm 11.19 printed an `allowScripts` warning but still ran the script: the script's state file `~/.config/openui/telemetry.json` (`distinctId` + `langCorePostinstallNoticeShown: true`) was created at 12:34:53, inside the first `npm install`.
  - **Unknown whether it was sent.** I did not capture network traffic, so I cannot confirm the POST went out. The script writes the state file right before sending.
  - **Fix.** Install with `OPENUI_TELEMETRY_DISABLED=1` (or `DO_NOT_TRACK=1`), here and in CI. I did not add repo config for this; `ignore-scripts` would also skip esbuild's script, which I did not test. Runtime telemetry in `generateSystemPrompt` is opt-in (`OPENUI_RUNTIME_TELEMETRY_ENABLED`) and Node-only; the CLI forces it off anyway.
- **External URLs still possible.** The production bundle still has components that can fetch external URLs if a program uses them: `Image(src)`, and Google favicons for citation and tool-call components. The library programs here use none. Add a CSP (`default-src 'self'`, `img-src 'self' data:`) when Python serves the built app, and/or have `validate` reject URL literals.
- **`npm audit`.** It reports 9 advisories in transitive dependencies (katex via react-ui's markdown/math; an old zod inside `@ag-ui/core`). The only fix it proposes is downgrading react-ui to 0.18.10. I left this unaddressed; it should be revisited in Phase E.
- **Body-shape errors.** FastAPI's own 422 for these (for example a posted `sql` key) uses FastAPI's `{"detail": …}` envelope, not ours. Harmless, but Phase E should unify it.

## `generateSystemPrompt` with dynamic ToolSpecs

`openui-cli prompt` maps each contract to `ToolSpec{name: query_id, description, inputSchema, outputSchema, annotations: {readOnlyHint: true}}`. It then calls `generateSystemPrompt({library: formaLibrary.toSpec(), promptOptions: {...openuiPromptOptions, tools, toolCalls: true, bindings: true, additionalRules: [...defaults, ...FORMA_RULES]}})`. This is a pure function, with no network and no model, and the result is about 48 k characters.

Tools render as `sales_by_customer(start_date: string, end_date: string) → {rows: {customer_id: number, …}[], truncated: boolean}`. The Query defaults are derived from `outputSchema` (`{"rows":[],"truncated":false}`).

Limitations to plan around in Spike D:

- **Lost schema detail.** `format` (date, decimal) and per-property descriptions are dropped, and `integer` prints as `number`.
- **Conflicting chat-oriented text.** The stock prompt keeps lines that contradict Forma's invariants, and `promptOptions` can only append:
  - "use realistic mock data" when no tool matches;
  - "call the tool first to inspect data";
  - examples with literal data arrays;
  - "Buttons without an action send their label to the assistant";
  - `Mutation` and `@ToAssistant` docs.

  `FORMA_RULES` appends rules that override these. `validate` enforces the hard ones (no Mutation, no `@ToAssistant`, no action-less Button, only known tools, args and plucks). If that is not enough, the alternative is to build the prompt from `generatePrompt` with a trimmed spec, or to post-filter it.

## Python/JS seam recommendation

**Use a Node CLI subprocess**, `frontend/tools/openui-cli.ts`, as planned.

- **No Python alternative.** `openui-server` on PyPI (0.9.0) is a client for OpenUI Cloud. It needs `THESYS_API_KEY`, and its README says Python has no OpenUI Lang parser (Autofix validation goes to their API). So there is no local Python option.
- **Contract.** The builder writes the program and contracts to temp files and runs `node … openui-cli.mjs validate|prompt|bundle`. It reads the single JSON document from stdout and treats exit 1 as "invalid program, repair" and exit 2 as an infrastructure error.
- **Model before crossing the seam.** Model `CheckReport` (`ok`, `errors[]`, `warnings[]`, `unchecked[]`, `queries[]`, `plucks[]`) as a Pydantic model on the Python side.
- **Production packaging.** Pre-bundle the CLI into one `.mjs` (vite/rolldown in library mode) and run it with plain `node` instead of `npx tsx`. Pin the Node version. Cold start is about 4.5 s, dominated by importing react-ui; use a long-lived worker only if build latency matters.
- **The library lives in JS.** The CLI and the browser must use the same library object (`src/runtime/library.ts`), so prompt, validation and rendering agree.

## What was and was not verified by actually running it

**Verified by running it:**

- the stub API by curl: 200, schema 422s, business 422, 404 for an unknown query, extra-key rejection;
- the CLI (`prompt`, `validate` on the valid and invalid programs, `bundle` × 3, usage errors);
- the store defect directly in Node: two `createStore().set("$d", new Date(…))` calls leave the first date; strings and `{from, to}` objects update;
- `tsc` and the Python linters and type checker;
- `vite build` plus the bundle URL scan;
- the 34 Playwright checks in fresh Chrome profiles, listed in `tests/browser/artifacts/spike-b-report.json`, with screenshots in the same folder (git-ignored);
- a manual look in the desktop browser pane at render, row-button master-detail, date pick and error state.

**Not verified:**

- **Real data.** It ran against the stub, not real SQL or the WWI fixture (Spike C/D).
- **Production build in a browser.** `vite build` was scanned but not loaded in a browser, so the production CSP and egress are not proven.
- **Keyboard and accessibility.** The DatePicker trigger is a `div`; I did not test keyboard operation.
- **Rejecting a dynamic tool name at runtime.** The validator flags it; the runtime would just call `ToolNotFoundError`.
- **Large row counts and pagination.** Table pages at 10 rows client-side and was not exercised beyond 10.
- **Kill switch.** No model keys were set or needed anywhere, and nothing called a model, but the Spike D kill switch (blocking egress at the OS or network level) was not exercised.
- **Range-mode DatePicker.** It is still upstream's. Its `{from, to}` object updates correctly in the store, but it was not tested in the browser.

## Files

- `backend/forma/api/stub_runtime.py`
- `examples/spike-b/contracts/sales_by_customer.json`, `examples/spike-b/contracts/customer_invoices.json`
- `examples/spike-b/sales.openui`, `examples/spike-b/sales.bundle.json`
- `examples/spike-b/renamed/{q_rev_by_cust_v7,q_cust_inv_v3}.json`, `examples/spike-b/renamed/sales-renamed.openui`, `examples/spike-b/sales-renamed.bundle.json`
- `examples/spike-b/probes/probes.openui`, `examples/spike-b/probes.bundle.json`, `examples/spike-b/probes/invalid.openui`
- `frontend/` (`package.json`, `package-lock.json`, `.gitignore`, `index.html`, `vite.config.ts`, `tsconfig.json`, `src/main.tsx`, `src/App.tsx`, `src/runtime/{bundle,toolProvider,library,noRemoteDevtools}.ts`, `tools/openui-cli.ts`, `tools/check-program.ts`)
- `tests/browser/` (`package.json`, `package-lock.json`, `.gitignore`, `spike-b.e2e.mjs`)
