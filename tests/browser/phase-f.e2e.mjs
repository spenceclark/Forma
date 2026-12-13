// Phase F browser checks against a runtime-only server (no Vite, no stub).
//
//   run20      20 scripted steps across the two saved apps. For every step the visible
//              values are compared with the query responses the page received, and the
//              responses are written out for scripts/check_captured_runs.py, which
//              compares them with the reference SQL. Records per-step latency.
//   usability  every trial-app* in the server's library: loads clean, date controls
//              re-query, and (customer explorers) a row selection re-queries the detail.
//
//   FORMA_URL=http://127.0.0.1:8111 FORMA_TAG=dry node phase-f.e2e.mjs run20
//
// Every request to a host other than localhost/127.0.0.1 is refused by the browser
// context and counted. Uses the system Chrome, a fresh profile per context.
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const HERE = dirname(fileURLToPath(import.meta.url));
const MODE = process.argv[2] ?? "run20";
const BASE = process.env.FORMA_URL ?? "http://127.0.0.1:8101";
const TZ = process.env.FORMA_TZ ?? "Pacific/Kiritimati";
const TAG = process.env.FORMA_TAG ?? MODE;
const ART = join(HERE, "artifacts", "phase-f", TAG);
mkdirSync(ART, { recursive: true });

const APP1 = "sales-dashboard";
const APP2 = "customer-explorer-invoiced-sales-excluding-tax-a8ff";
const RUN_RE = /\/api\/apps\/([^/]+)\/queries\/([^/]+)\/run$/;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const checks = [];
let currentStep = null;
function check(name, ok, detail = {}, kind = "check") {
  checks.push({ step: currentStep, name, ok: Boolean(ok), kind, ...detail });
  const tag = ok ? "PASS" : kind === "known" ? "KNOWN" : "FAIL";
  console.log(`${tag} [${currentStep}] ${name}${ok ? "" : ` ${JSON.stringify(detail).slice(0, 400)}`}`);
}

// ------------------------------------------------------------------ formatting
const money = (v) =>
  v === null || v === undefined ? "No data" : Number(v).toLocaleString("en-US", { style: "currency", currency: "USD" });
const cents = (s) => {
  const [i, f = ""] = String(s).replace("-", "").split(".");
  if (f.length > 2 && /[1-9]/.test(f.slice(2))) throw new Error(`more than 2 decimals: ${s}`);
  const v = BigInt(i) * 100n + BigInt((f + "00").slice(0, 2));
  return String(s).startsWith("-") ? -v : v;
};
const exactMoney = (c) => {
  const neg = c < 0n;
  const a = neg ? -c : c;
  return `${neg ? "-" : ""}$${(a / 100n).toLocaleString("en-US")}.${String(a % 100n).padStart(2, "0")}`;
};
const exactDecimal = (c) => `${c < 0n ? "-" : ""}${(c < 0n ? -c : c) / 100n}.${String((c < 0n ? -c : c) % 100n).padStart(2, "0")}`;

// ------------------------------------------------------------------ session
async function openSession(browser, label) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 1100 }, timezoneId: TZ });
  const s = { label, context, runs: [], pending: [], requests: [], blocked: [], inflight: 0, lastResponseAt: 0, consoleErrors: [] };
  await context.route("**/*", (route) => {
    const u = new URL(route.request().url());
    if (u.hostname === "127.0.0.1" || u.hostname === "localhost") return route.continue();
    s.blocked.push(route.request().url());
    return route.abort("blockedbyclient");
  });
  await context.addInitScript(() => {
    window.__lastMut = 0;
    new MutationObserver(() => {
      window.__lastMut = performance.now();
    }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
  });
  const page = await context.newPage();
  s.page = page;
  page.on("request", (r) => {
    s.requests.push(r.url());
    if (RUN_RE.test(new URL(r.url()).pathname)) s.inflight++;
  });
  const done = (r) => {
    if (RUN_RE.test(new URL(r.url()).pathname)) {
      s.inflight--;
      s.lastResponseAt = performance.now();
    }
  };
  page.on("requestfinished", done);
  page.on("requestfailed", done);
  page.on("response", (res) => {
    const m = new URL(res.url()).pathname.match(RUN_RE);
    if (!m) return;
    s.pending.push(
      (async () => {
        let body = null;
        try {
          body = await res.json();
        } catch {}
        s.runs.push({
          step: currentStep,
          app: m[1],
          query: m[2],
          params: JSON.parse(res.request().postData() ?? "{}").params ?? {},
          status: res.status(),
          rows: body?.rows ?? null,
          truncated: body?.truncated ?? null,
          error: res.status() === 200 ? null : body,
        });
      })(),
    );
  });
  page.on("console", (m) => {
    if (m.type() === "error") s.consoleErrors.push(m.text());
  });
  return s;
}

async function settle(s, t0, { quiet = 500, timeout = 20000, expect = 0, from = 0 } = {}) {
  const end = Date.now() + timeout;
  for (;;) {
    await sleep(25);
    const enough = s.runs.length + s.pending.length - from >= expect || expect === 0;
    if (enough && s.inflight === 0 && performance.now() - Math.max(s.lastResponseAt, t0) > quiet) break;
    if (Date.now() > end) throw new Error(`settle timeout (inflight ${s.inflight})`);
  }
  await Promise.all(s.pending);
  await s.page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

const steps = [];
async function step(s, name, action, verify, { expect = 0 } = {}) {
  currentStep = `${steps.length + 1}. ${name}`;
  const pick = typeof action === "function" ? null : action;
  if (pick) {
    await pick.prepare();
    await settle(s, performance.now(), { quiet: 200 });
    action = pick.act;
  }
  const before = s.runs.length;
  const pendingBefore = s.pending.length;
  await s.page.evaluate(() => {
    window.__t0 = performance.now();
  }).catch(() => {});
  const t0 = performance.now();
  await action();
  await settle(s, t0, { expect, from: before + pendingBefore });
  const runs = s.runs.slice(before);
  // After a page load the new document has no __t0: its clock starts at navigation, so the
  // last mutation time is already the time from navigation start.
  const timing = await s.page
    .evaluate(() => ({ dom_ms: window.__t0 === undefined ? window.__lastMut : window.__lastMut - window.__t0, load: window.__t0 === undefined }))
    .catch(() => ({}));
  const record = {
    step: currentStep,
    runs: runs.map((r) => ({ app: r.app, query: r.query, params: r.params, status: r.status, rows: r.rows?.length ?? null })),
    query_ms: runs.length ? Math.round(s.lastResponseAt - t0) : null,
    dom_ms: timing.dom_ms !== null && timing.dom_ms !== undefined && timing.dom_ms >= 0 ? Math.round(timing.dom_ms) : null,
    page_load: Boolean(timing.load),
  };
  steps.push(record);
  console.log(`-- ${currentStep}: ${runs.length} queries, query ${record.query_ms} ms, dom ${record.dom_ms} ms`);
  if (pick) await pick.after();
  if (verify) await verify(runs);
  await s.page.screenshot({ path: join(ART, `${String(steps.length).padStart(2, "0")}.png`), fullPage: true });
}

// ------------------------------------------------------------------ page readers
const root = (p) => p.locator("[data-testid=openui-root]");

// Click only once the target has stopped moving. With the themed shell, clicking the calendar's
// year dropdown as fast as Playwright can (no settle) failed to open its list in 4-6 of 6 runs,
// against 0 of 6 with the old stylesheet; clicked on a settled calendar it opened every time with
// both, at every scroll position tried. The cause inside OpenUI/Radix was not pinned down. This
// waits like a person would; it is set-up only (phase-f's timed action is the day click).
async function steadyClick(locator) {
  await locator.scrollIntoViewIfNeeded();
  let last = null;
  for (let i = 0; i < 40; i++) {
    const box = await locator.boundingBox();
    if (box && last && Math.abs(box.x - last.x) < 0.5 && Math.abs(box.y - last.y) < 0.5) break;
    last = box;
    await locator.page().waitForTimeout(50);
  }
  await locator.click();
}

// The calendar opens on today's month, so the year and month dropdowns are set first. That
// navigation is set-up; the timed action is the click on the day.
function datePick(page, which, { year, month, day }) {
  const opener = page.locator(".openui-date-picker-renderer-floating-input-container").nth(which);
  const isOpen = async () => ((await opener.getAttribute("class")) ?? "").includes("container-open");
  return {
    prepare: async () => {
      if (!(await isOpen())) await steadyClick(opener);
      for (const [trigger, option] of [[".openui-calendar-years-dropdown", String(year)], [".openui-calendar-months-dropdown", month]]) {
        await steadyClick(page.locator(trigger));
        await page.getByRole("listbox").waitFor();
        await steadyClick(page.getByRole("option", { name: option, exact: true }));
        await page.getByRole("listbox").waitFor({ state: "detached" });
      }
    },
    act: async () => {
      await page.locator(".openui-calendar-month-grid button").filter({ hasText: new RegExp(`^${day}$`) }).first().click();
    },
    after: async () => {
      if (await isOpen()) await opener.click();
    },
  };
}

function tableContainer(page, nth) {
  return page
    .locator("[data-testid=openui-root] table")
    .nth(nth)
    .locator("xpath=ancestor::*[.//button[@aria-label='Next page'] and count(.//table)=1][1]");
}

async function visibleRows(page, nth) {
  return page
    .locator("[data-testid=openui-root] table")
    .nth(nth)
    .locator("tbody tr")
    .evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll("td")].map((td) => td.innerText.trim())));
}

// All rows across pages; returns to page 1 afterwards. Tables of 10 rows or fewer have no pager.
async function allRows(page, nth) {
  const pager = tableContainer(page, nth);
  const paged = (await pager.count()) > 0;
  let rows = await visibleRows(page, nth);
  if (!paged) return rows;
  const next = pager.getByRole("button", { name: "Next page" });
  const prev = pager.getByRole("button", { name: "Previous page" });
  let turns = 0;
  while (await next.isEnabled()) {
    await next.click();
    await sleep(80);
    rows = rows.concat(await visibleRows(page, nth));
    turns++;
  }
  for (let i = 0; i < turns; i++) {
    await prev.click();
    await sleep(40);
  }
  return rows;
}

async function svgShapes(page, container, shape) {
  if ((await page.locator(container).count()) === 0) return { bars: [], ticks: [], labels: [], line: null, missing: true };
  return page.locator(container).first().evaluate((c, shape) => {
    const box = (e) => e.getBBox();
    return {
      bars: [...c.querySelectorAll(`path.${shape}`)].map((e) => {
        const b = box(e);
        return { x: b.x, y: b.y, w: b.width, h: b.height };
      }),
      ticks: [...c.querySelectorAll("text[class*=x-tick]")].map((t) => t.textContent),
      labels: [...c.querySelectorAll("[class*=category-label]")].map((t) => t.textContent.trim()),
      line: c.querySelector("path[class*=line-chart-line]")?.getAttribute("d") ?? null,
    };
  }, shape);
}

// Values drawn proportionally: size_i / size_max == value_i / value_max (within 0.5 px).
function proportional(sizes, values) {
  if (sizes.length !== values.length || !sizes.length) return false;
  const vmax = Math.max(...values.map(Number));
  const smax = Math.max(...sizes);
  return sizes.every((sz, i) => Math.abs(sz - (Number(values[i]) / vmax) * smax) <= 0.5);
}

// A linear line chart: y_i = a + b * v_i for every point (within 0.5 px).
function linearLine(d, values) {
  if (!d) return values.length === 0;
  const pts = [...d.matchAll(/(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/g)].map((m) => Number(m[2]));
  if (pts.length !== values.length) return false;
  if (pts.length < 2) return true;
  const v = values.map(Number);
  const [i, j] = [v.indexOf(Math.min(...v)), v.indexOf(Math.max(...v))];
  const b = (pts[j] - pts[i]) / (v[j] - v[i]);
  const a = pts[i] - b * v[i];
  return pts.every((y, k) => Math.abs(y - (a + b * v[k])) <= 0.5);
}

function responseFor(s, app, query, params) {
  const key = JSON.stringify(params);
  const hits = s.runs.filter((r) => r.app === app && r.query === query && r.status === 200 && JSON.stringify(r.params) === key);
  return hits.at(-1) ?? null;
}

async function diagnostics(page) {
  const label = await page.getByText(/^Diagnostics: \d+ OpenUI errors/).first().innerText();
  return {
    openuiErrors: Number(label.match(/(\d+) OpenUI errors/)[1]),
    queryErrors: await page.locator("[data-testid=query-error]").count(),
  };
}

async function verifyClean(s) {
  const d = await diagnostics(s.page);
  check("0 OpenUI errors and 0 query errors on screen", d.openuiErrors === 0 && d.queryErrors === 0, d);
}

// ------------------------------------------------------------------ app 1: sales dashboard
async function verifyApp1(s, range) {
  const p = s.page;
  await verifyClean(s);
  const total = responseFor(s, APP1, "total_sales", range);
  const trend = responseFor(s, APP1, "monthly_sales_trend", range);
  const groups = responseFor(s, APP1, "sales_by_stock_group", range);
  check("app 1: each query has a response for the expected range", total && trend && groups, { range });
  if (!(total && trend && groups)) return;
  const shown = (await root(p).innerText()).match(/Total Sales \(excl\. tax\)\n[^\n]*\n+(\S+)/)?.[1];
  const raw = total.rows[0]?.total_excluding_tax ?? null;
  const program = `$${raw === null ? 0 : Math.round(Number(raw) * 100) / 100}`;
  check("KPI shows what the program computes from the response", shown === program, { shown, program });
  if (raw === null) {
    check("KPI for an empty range says there is no data", shown !== "$0", { shown }, "known");
  } else {
    check("KPI value equals the exact decimal total", shown !== undefined && cents(shown.slice(1)) === cents(raw), { shown, raw });
    check("KPI is formatted as money (2 decimals, separators)", shown === exactMoney(cents(raw)), { shown, want: exactMoney(cents(raw)) }, "known");
  }
  const line = await svgShapes(p, ".openui-line-chart-container", "x");
  const months = trend.rows.map((r) => r.month_start);
  if (line.missing) {
    check("trend chart: no chart drawn for an empty range", trend.rows.length === 0, { rows: trend.rows.length });
  } else check("trend chart: x ticks are the response months, in order", JSON.stringify(line.ticks) === JSON.stringify(months), { ticks: line.ticks, months });
  if (!line.missing) check("trend chart: points lie on a line through the response values", linearLine(line.line, trend.rows.map((r) => r.sales_excl_tax)), { d: line.line?.slice(0, 120) });
  if (groups.rows.length) {
    const bars = await svgShapes(p, ".openui-horizontal-bar-chart-container", "openui-horizontal-bar-chart-bar");
    check("group chart: labels are the response groups, in order", JSON.stringify(bars.labels) === JSON.stringify(groups.rows.map((r) => r.stockgroupname)), { labels: bars.labels });
    check("group chart: bar widths are proportional to the response values", proportional(bars.bars.map((b) => b.w), groups.rows.map((r) => r.sales_excl_tax)), { widths: bars.bars.map((b) => b.w) });
    await p.getByRole("tab", { name: "Table" }).click();
    const rows = await allRows(p, 0);
    await p.getByRole("tab", { name: "Chart" }).click();
    const want = groups.rows.map((r) => [r.stockgroupname, r.sales_excl_tax]);
    check("group table equals the response (raw decimal strings)", JSON.stringify(rows) === JSON.stringify(want), { rows: rows.slice(0, 3), want: want.slice(0, 3) });
  } else {
    check("group chart: no bars for an empty range", (await p.locator("path.openui-horizontal-bar-chart-bar").count()) === 0, {});
  }
}

// ------------------------------------------------------------------ app 2: customer explorer
async function verifyApp2(s, range, customer) {
  const p = s.page;
  await verifyClean(s);
  const top = responseFor(s, APP2, "top_customers", range);
  const detail = { customer_id: customer, ...range };
  const monthly = responseFor(s, APP2, "customer_monthly_sales", detail);
  const invoices = responseFor(s, APP2, "customer_invoices", detail);
  check("app 2: each query has a response for the expected arguments", top && monthly && invoices, { range, customer });
  if (!(top && monthly && invoices)) return;
  const topRows = (await allRows(p, 0)).map((r) => r.slice(0, 2));
  const wantTop = top.rows.map((r) => [r.customername, money(r.total_excl_tax)]);
  check("top table equals the response (all pages)", JSON.stringify(topRows) === JSON.stringify(wantTop), { got: topRows.slice(0, 2), want: wantTop.slice(0, 2), n: [topRows.length, wantTop.length] });
  check("top table money equals the exact decimals", top.rows.every((r) => money(r.total_excl_tax) === exactMoney(cents(r.total_excl_tax))), {});
  const text = await root(p).innerText();
  const name = top.rows.find((r) => r.customerid === customer)?.customername ?? `Customer ID ${customer}`;
  check("selected customer header names the selection", text.includes(`Selected customer: ${name}`), { name });
  const amounts = invoices.rows.map((r) => r.amount_excluding_tax);
  const floatSum = Math.round(amounts.reduce((a, v) => a + Number(v), 0) * 100) / 100;
  const exact = amounts.reduce((a, v) => a + cents(v), 0n);
  const kpi = text.match(/Total sales \(excl\. tax\)\n+(\S+)/)?.[1];
  check("KPI total shows what the program computes (float sum, rounded)", kpi === money(floatSum), { kpi, program: money(floatSum) });
  check("KPI total equals the exact decimal sum", kpi === exactMoney(exact), { kpi, exact: exactMoney(exact) });
  const count = text.match(/\nInvoices\n+(\S+)/)?.[1];
  check("KPI invoice count equals the response rows", count === invoices.rows.length.toLocaleString("en-US"), { count, rows: invoices.rows.length });
  const bars = await svgShapes(p, ".openui-bar-chart-container", "openui-bar-chart-bar");
  check("monthly chart: one bar per response month, ticks in order", JSON.stringify(bars.ticks) === JSON.stringify(monthly.rows.map((r) => r.month)) && bars.bars.length === monthly.rows.length, { ticks: bars.ticks, bars: bars.bars.length });
  check("monthly chart: bar heights proportional to the response values", proportional(bars.bars.map((b) => b.h), monthly.rows.map((r) => r.sales_excluding_tax)), { heights: bars.bars.map((b) => Math.round(b.h)) });
  const invRows = await allRows(p, 1);
  const wantInv = invoices.rows.map((r) => [String(r.invoiceid), r.invoicedate, money(r.amount_excluding_tax)]);
  check("invoice table equals the response (all pages)", JSON.stringify(invRows) === JSON.stringify(wantInv), { got: invRows.slice(0, 2), want: wantInv.slice(0, 2), n: [invRows.length, wantInv.length] });
}

function checkRuns(runs, expected) {
  const got = runs.map((r) => `${r.query} ${JSON.stringify(r.params)} ${r.status}`).sort();
  const want = expected.map(([q, params]) => `${q} ${JSON.stringify(params)} 200`).sort();
  check("the step sent exactly the expected queries and arguments", JSON.stringify(got) === JSON.stringify(want), { got, want });
}

// ------------------------------------------------------------------ run20
async function run20(browser) {
  const s = await openSession(browser, "run20");
  const p = s.page;
  const Y15 = { start_date: "2015-01-01", end_date: "2016-01-01" };
  const Q1 = { start_date: "2016-01-01", end_date: "2016-04-01" };
  const EMPTY = { start_date: "2016-06-01", end_date: "2016-07-01" };
  const app1Runs = (r) => ["total_sales", "monthly_sales_trend", "sales_by_stock_group"].map((q) => [q, r]);
  const app2Runs = (r, c, withTop = true) => [
    ...(withTop ? [["top_customers", r]] : []),
    ["customer_monthly_sales", { customer_id: c, ...r }],
    ["customer_invoices", { customer_id: c, ...r }],
  ];

  await step(s, "Library", () => p.goto(`${BASE}/`), async () => {
    const cards = await p.getByRole("button", { name: "Open" }).count();
    check("library lists the two saved apps and offers no New app", cards === 2 && (await p.getByText("New app").count()) === 0, { cards });
  });
  await step(s, "open sales dashboard", () => p.getByRole("button", { name: "Open" }).nth(1).click(), async (runs) => {
    checkRuns(runs, app1Runs(Y15));
    await verifyApp1(s, Y15);
  });
  await step(s, "end date 2016-04-01", datePick(p, 1, { year: 2016, month: "April", day: 1 }), async (runs) => {
    checkRuns(runs, app1Runs({ start_date: "2015-01-01", end_date: "2016-04-01" }));
  });
  await step(s, "start date 2016-01-01", datePick(p, 0, { year: 2016, month: "January", day: 1 }), async (runs) => {
    checkRuns(runs, app1Runs(Q1));
    await verifyApp1(s, Q1);
  });
  await step(s, "Refresh", () => p.getByRole("button", { name: "Refresh", exact: true }).click(), async (runs) => {
    checkRuns(runs, app1Runs(Q1));
    await verifyApp1(s, Q1);
  });
  await step(s, "end date 2016-07-01", datePick(p, 1, { year: 2016, month: "July", day: 1 }), async (runs) => {
    checkRuns(runs, app1Runs({ start_date: "2016-01-01", end_date: "2016-07-01" }));
  });
  await step(s, "start date 2016-06-01 (after the data ends)", datePick(p, 0, { year: 2016, month: "June", day: 1 }), async (runs) => {
    checkRuns(runs, app1Runs(EMPTY));
    await verifyApp1(s, EMPTY);
  });
  await step(s, "reload", () => p.reload(), async (runs) => {
    checkRuns(runs, app1Runs(Y15));
    await verifyApp1(s, Y15);
  }, { expect: 3 });
  await step(s, "back to the library", () => p.getByRole("link", { name: "← Apps" }).click(), async (runs) => {
    check("no queries on the library", runs.length === 0, { runs: runs.length });
  });
  await step(s, "open customer explorer", () => p.getByRole("button", { name: "Open" }).nth(0).click(), async (runs) => {
    checkRuns(runs, app2Runs(Y15, 996));
    await verifyApp2(s, Y15, 996);
  });
  await step(s, "View row 2", () => p.getByRole("button", { name: "View" }).nth(1).click(), async (runs) => {
    checkRuns(runs, app2Runs(Y15, 820, false));
    await verifyApp2(s, Y15, 820);
  });
  await step(s, "top table: next page", () => tableContainer(p, 0).getByRole("button", { name: "Next page" }).click(), async (runs) => {
    check("paging sends no query", runs.length === 0, { runs: runs.length });
  });
  let row11 = null;
  await step(
    s,
    "View row 11",
    async () => {
      row11 = responseFor(s, APP2, "top_customers", Y15).rows[10];
      await p.getByRole("button", { name: "View" }).nth(0).click();
    },
    async (runs) => {
      checkRuns(runs, app2Runs(Y15, row11.customerid, false));
      await tableContainer(p, 0).getByRole("button", { name: "Previous page" }).click();
      await verifyApp2(s, Y15, row11.customerid);
    },
  );
  await step(s, "end date 2016-04-01", datePick(p, 1, { year: 2016, month: "April", day: 1 }), async (runs) => {
    checkRuns(runs, app2Runs({ start_date: "2015-01-01", end_date: "2016-04-01" }, row11.customerid));
  });
  await step(s, "start date 2016-01-01", datePick(p, 0, { year: 2016, month: "January", day: 1 }), async (runs) => {
    checkRuns(runs, app2Runs(Q1, row11.customerid));
    await verifyApp2(s, Q1, row11.customerid);
  });
  let first = null;
  await step(
    s,
    "View row 1",
    async () => {
      first = responseFor(s, APP2, "top_customers", Q1).rows[0];
      await p.getByRole("button", { name: "View" }).nth(0).click();
    },
    async (runs) => {
      checkRuns(runs, app2Runs(Q1, first.customerid, false));
      await verifyApp2(s, Q1, first.customerid);
    },
  );
  await step(s, "invoice table: next page", () => tableContainer(p, 1).getByRole("button", { name: "Next page" }).click(), async (runs) => {
    check("paging sends no query", runs.length === 0, { runs: runs.length });
    await tableContainer(p, 1).getByRole("button", { name: "Previous page" }).click();
  });
  await step(s, "reload", () => p.reload(), async (runs) => {
    checkRuns(runs, app2Runs(Y15, 996));
    await verifyApp2(s, Y15, 996);
  }, { expect: 3 });
  await step(s, "back to the library", () => p.getByRole("link", { name: "← Apps" }).click(), async (runs) => {
    check("no queries on the library", runs.length === 0, { runs: runs.length });
  });
  await step(s, "reopen sales dashboard", () => p.getByRole("button", { name: "Open" }).nth(1).click(), async (runs) => {
    checkRuns(runs, app1Runs(Y15));
    await verifyApp1(s, Y15);
  });
  return s;
}

// ------------------------------------------------------------------ usability (trials)
async function usability(browser) {
  const apps = (await (await fetch(`${BASE}/api/apps`)).json()).filter((a) => a.app_id.startsWith("trial-app"));
  const sessions = [];
  const results = [];
  for (const a of apps) {
    const s = await openSession(browser, a.app_id);
    sessions.push(s);
    const p = s.page;
    const bundle = await (await fetch(`${BASE}/api/apps/${a.app_id}/bundle`)).json();
    const queries = bundle.queries.map((q) => q.query_id);
    const result = { app_id: a.app_id, loads_clean: false, date_controls: false, selection: null };
    await step(s, `${a.app_id}: open`, () => p.goto(`${BASE}/?app=${a.app_id}`), async (runs) => {
      const ok = queries.every((q) => runs.some((r) => r.query === q && r.status === 200)) && runs.every((r) => r.status === 200);
      const d = await diagnostics(p);
      result.loads_clean = ok && d.openuiErrors === 0 && d.queryErrors === 0;
      check(`${a.app_id}: every query loads, 0 OpenUI and 0 query errors`, result.loads_clean, { ...d, statuses: runs.map((r) => [r.query, r.status]) });
    }, { expect: queries.length });
    const pickers = await p.locator(".openui-date-picker-renderer-floating-input-container").count();
    if (pickers >= 2) {
      await step(s, `${a.app_id}: start date 2015-07-01`, datePick(p, 0, { year: 2015, month: "July", day: 1 }), async (runs) => {
        result.date_controls = runs.length > 0 && runs.every((r) => r.status === 200) && runs.every((r) => Object.values(r.params).includes("2015-07-01"));
        check(`${a.app_id}: picking a start date re-queries with that date`, result.date_controls, { runs: runs.map((r) => [r.query, r.params]) });
      });
    } else {
      check(`${a.app_id}: two date controls`, false, { pickers });
    }
    if (a.app_id.startsWith("trial-app2")) {
      const intParams = (r) => Object.values(r?.params ?? {}).filter((v) => Number.isInteger(v));
      const before = [...s.runs].reverse().find((r) => intParams(r).length > 0);
      const row = p.locator("[data-testid=openui-root] table").first().locator("tbody tr").nth(1);
      const target = row.locator("button, [role=button], a").first();
      await step(s, `${a.app_id}: select row 2`, () => target.click(), async (runs) => {
        const ids = runs.flatMap(intParams);
        const old = intParams(before)[0];
        result.selection = Number.isInteger(old) && runs.length > 0 && runs.every((r) => r.status === 200) && ids.length > 0 && ids.every((v) => v !== old);
        check(`${a.app_id}: selecting row 2 re-queries the detail with another customer id`, result.selection, { old, ids, runs: runs.map((r) => r.query) });
      });
    }
    results.push(result);
    await s.context.close();
  }
  writeFileSync(join(ART, "usability.json"), JSON.stringify(results, null, 2));
  return sessions;
}

// ------------------------------------------------------------------ main
const browser = await chromium.launch({ channel: "chrome", headless: true });
let sessions = [];
try {
  if (MODE === "run20") sessions = [await run20(browser)];
  else if (MODE === "usability") sessions = await usability(browser);
  else throw new Error(`unknown mode ${MODE}`);
} catch (e) {
  check("script completed", false, { error: String(e?.stack ?? e) });
} finally {
  const requests = sessions.flatMap((s) => s.requests);
  const blocked = sessions.flatMap((s) => s.blocked);
  const hosts = [...new Set(requests.map((u) => new URL(u).host))];
  currentStep = "whole run";
  check("no request left localhost", blocked.length === 0 && hosts.every((h) => /^(127\.0\.0\.1|localhost)(:\d+)?$/.test(h)), { hosts, blocked });
  check("no build or generation endpoint was called", !requests.some((u) => /\/api\/builds|\/api\/drafts/.test(u)), {});
  const consoleErrors = sessions.flatMap((s) => s.consoleErrors);
  check("no console errors", consoleErrors.length === 0, { consoleErrors: consoleErrors.slice(0, 5) });
  writeFileSync(
    join(ART, "report.json"),
    JSON.stringify({ mode: MODE, base: BASE, timezone: TZ, steps, checks, runs: sessions.flatMap((s) => s.runs), hosts, blocked, requests: requests.length }, null, 2),
  );
  await browser.close();
  const failed = checks.filter((c) => !c.ok && c.kind !== "known");
  const passed = checks.filter((c) => c.ok).length;
  const known = checks.filter((c) => c.kind === "known" && !c.ok).length;
  console.log(`${passed}/${checks.length} checks passed, ${known} known limitations, ${failed.length} failed`);
  process.exit(failed.length ? 1 : 0);
}
