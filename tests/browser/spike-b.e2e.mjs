// Spike B end-to-end check: persisted OpenUI bundles rendered in a fresh browser, no model.
//
// Needs the stub API (port 8100) and Vite (port 5173) running:
//   uv run uvicorn forma.api.stub_runtime:app --port 8100
//   (cd frontend && npm run dev)
// Then: (cd tests/browser && npm run spike-b)
//
// Uses the system Chrome (channel "chrome") with a fresh temporary profile per context; no
// Playwright browser download. Writes artifacts/spike-b-report.json and screenshots.
import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, "..", "..");
const ART = join(HERE, "artifacts");
const API = "http://127.0.0.1:8100";
const APP = "http://localhost:5173";
mkdirSync(ART, { recursive: true });

const results = [];
function check(name, ok, detail = {}) {
  results.push({ name, ok: Boolean(ok), ...detail });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${ok ? "" : ` ${JSON.stringify(detail)}`}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, init) {
  const res = await fetch(`${API}${path}`, init);
  return { status: res.status, body: await res.json() };
}
const resetCalls = () => api("/api/_stub/calls", { method: "DELETE" });
let currentApp = "spike-b-sales";
const getCalls = async (app = currentApp) => (await api("/api/_stub/calls")).body.filter((c) => c.app_id === app);
async function runDirect(appId, queryId, params) {
  const r = await api(`/api/apps/${appId}/queries/${queryId}/run`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ params }),
  });
  return r.body;
}
async function waitFor(pred, ms = 8000, step = 100) {
  const end = Date.now() + ms;
  for (;;) {
    const v = await pred();
    if (Array.isArray(v) ? v.length > 0 : v) return v;
    if (Date.now() > end) return v;
    await sleep(step);
  }
}
const roundedSum = (rows, key) => {
  // Same arithmetic as lang-core: float sum of Number(string), then round to 2 places.
  const s = rows.reduce((a, r) => a + Number(r[key]), 0);
  return String(Math.round(s * 100) / 100);
};

async function newPage(browser, opts = {}) {
  const context = await browser.newContext({ viewport: { width: 1200, height: 1000 }, ...opts });
  const page = await context.newPage();
  const requests = [];
  const consoleErrors = [];
  page.on("request", (r) => requests.push(r.url()));
  page.on("response", (r) => {
    if (r.status() === 404) consoleErrors.push(`404 url: ${r.url()}`);
  });
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });
  return { context, page, requests, consoleErrors };
}

async function tableRows(page, nth) {
  return page.locator("[data-testid=openui-root] table").nth(nth).locator("tbody tr").evaluateAll((trs) =>
    trs.map((tr) => [...tr.querySelectorAll("td")].map((td) => td.innerText.trim())),
  );
}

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

// The DatePicker popover stays open after a day is picked and ignores Escape; its trigger toggles it.
async function pickDate(page, which, { year, month, day }) {
  const opener = page.locator(".openui-date-picker-renderer-floating-input-container").nth(which);
  const isOpen = async () => ((await opener.getAttribute("class")) ?? "").includes("container-open");
  if (!(await isOpen())) await steadyClick(opener);
  for (const [trigger, option] of [[".openui-calendar-years-dropdown", String(year)], [".openui-calendar-months-dropdown", month]]) {
    await steadyClick(page.locator(trigger));
    await page.getByRole("listbox").waitFor();
    await steadyClick(page.getByRole("option", { name: option, exact: true }));
    await page.getByRole("listbox").waitFor({ state: "detached" });
  }
  await steadyClick(page.locator(".openui-calendar-month-grid button").filter({ hasText: new RegExp(`^${day}$`) }).first());
  if (await isOpen()) await opener.click();
}

async function diagnostics(page, testId) {
  // The logs sit in the collapsed Diagnostics panel (since Spike E); open it first.
  const log = page.locator(`[data-testid=${testId}]`);
  if ((await log.count()) === 0) await page.getByText(/^Diagnostics: \d+ OpenUI errors/).click();
  return (await log.textContent()) ?? "";
}
const toolLog = (page) => diagnostics(page, "tool-calls");

const browser = await chromium.launch({ channel: "chrome", headless: true });
const allRequests = [];
try {
  // ---------------------------------------------------------------- 1. fresh load renders
  const apps = (await api("/api/apps")).body;
  check("API lists the persisted bundles", apps.some((a) => a.app_id === "spike-b-sales"), { apps });
  const expected = await runDirect("spike-b-sales", "sales_by_customer", { start_date: "2016-01-01", end_date: "2016-03-31" });
  await resetCalls();

  const { context, page, requests, consoleErrors } = await newPage(browser);
  await page.goto(`${APP}/?app=spike-b-sales`);
  await page.getByText(expected.rows[0].customer_name, { exact: true }).first().waitFor({ timeout: 10000 });
  await page.waitForFunction(() => !document.querySelector("[aria-busy=true]"));
  let rows = await tableRows(page, 0);
  check("fresh session: table equals the query result", JSON.stringify(rows.map((r) => r.slice(0, 2))) === JSON.stringify(expected.rows.map((r) => [r.customer_name, r.sales_amount])), { rows, expected: expected.rows });
  const text = await page.locator("[data-testid=openui-root]").innerText();
  check("KPI total equals rounded sum of decimal strings", text.includes(roundedSum(expected.rows, "sales_amount")), { want: roundedSum(expected.rows, "sales_amount") });
  check("KPI count equals row count", text.includes(`Customers\n\n${expected.rows.length}`) || text.includes(`Customers\n${expected.rows.length}`), {});
  check("truncated flag drives the Callout", text.includes("Truncated") === expected.truncated, { truncated: expected.truncated });
  const chartBars = await page.locator(".openui-horizontal-bar-chart-main-container svg").first().locator("path").count();
  check("chart renders one bar per row from decimal strings", chartBars >= expected.rows.length, { chartBars });
  let calls = await getCalls();
  check("first load: one sales query, no invoices query (not ready)", calls.filter((c) => c.query_id === "sales_by_customer").length === 1 && calls.filter((c) => c.query_id === "customer_invoices").length === 0, { calls });
  check("tool log shows not-ready for customer_invoices", (await toolLog(page)).includes("not-ready customer_invoices"), {});
  await page.screenshot({ path: join(ART, "1-fresh-load.png"), fullPage: true });

  // ---------------------------------------------------------------- 2. master-detail: row button
  await resetCalls();
  const second = expected.rows[1];
  await page.getByRole("button", { name: "Invoices", exact: true }).nth(1).click();
  calls = await waitFor(async () => (await getCalls()).filter((c) => c.query_id === "customer_invoices" && c.status === 200));
  const inv = await runDirect("spike-b-sales", "customer_invoices", { customer_id: second.customer_id });
  await page.getByText(String(inv.rows[0].invoice_id), { exact: true }).waitFor();
  check("row button drives customer_invoices with an integer id", calls.length === 1 && calls[0].params.customer_id === second.customer_id, { calls });
  rows = await tableRows(page, 1);
  check("detail table equals the invoices result", JSON.stringify(rows) === JSON.stringify(inv.rows.map((r) => [String(r.invoice_id), r.invoice_date, r.amount])), { rows });
  await page.screenshot({ path: join(ART, "2-master-detail-row-button.png"), fullPage: true });

  // ---------------------------------------------------------------- 3. master-detail: Select
  await resetCalls();
  const pick = expected.rows.find((r) => r.customer_name === "Eric Torres") ?? expected.rows[4];
  await page.getByRole("combobox").last().click();
  await page.getByRole("option", { name: pick.customer_name, exact: true }).click();
  calls = await waitFor(async () => (await getCalls()).filter((c) => c.query_id === "customer_invoices" && c.status === 200));
  check("Select drives customer_invoices (string value coerced to int)", calls.length === 1 && calls[0].params.customer_id === pick.customer_id, { calls });

  // ---------------------------------------------------------------- 4. date change re-queries
  await resetCalls();
  await pickDate(page, 0, { year: 2016, month: "February", day: 15 });
  calls = await waitFor(async () => (await getCalls()).filter((c) => c.query_id === "sales_by_customer" && c.status === 200));
  check("DatePicker change re-queries with a local YYYY-MM-DD", calls.length === 1 && calls[0].params.start_date === "2016-02-15" && calls[0].params.end_date === "2016-03-31", { calls });
  const exp2 = await runDirect("spike-b-sales", "sales_by_customer", { start_date: "2016-02-15", end_date: "2016-03-31" });
  await page.waitForFunction(() => !document.querySelector("[aria-busy=true]"));
  await sleep(200);
  check("UI reflects the new range", (await page.locator("[data-testid=openui-root]").innerText()).includes(roundedSum(exp2.rows, "sales_amount")), { want: roundedSum(exp2.rows, "sales_amount") });
  const invCallsAfterDate = (await getCalls()).filter((c) => c.query_id === "customer_invoices").length;
  check("detail query not re-run by an unrelated date change", invCallsAfterDate === 0, { invCallsAfterDate });

  // ---------------------------------------------------------------- 5. error state, then recovery
  await resetCalls();
  await pickDate(page, 1, { year: 2016, month: "January", day: 10 });
  const banner = page.locator("[data-testid=query-error]");
  await banner.waitFor({ timeout: 8000 });
  check("invalid range shows the error banner and marks content stale", (await banner.innerText()).includes("end_date is before start_date") && (await page.locator("[data-stale=true]").count()) === 1, {});
  await page.screenshot({ path: join(ART, "5-error-state.png"), fullPage: true });
  await pickDate(page, 1, { year: 2016, month: "March", day: 31 });
  await sleep(1500);
  // Upstream: going back to arguments whose result is still cached does not refetch, and the
  // earlier failure is not cleared, so the banner stays although the shown data is current.
  const fixCalls = await getCalls();
  const fixText = await page.locator("[data-testid=openui-root]").innerText();
  check("upstream quirk: returning to cached args leaves the stale error (no refetch)", (await banner.count()) === 1 && fixCalls.length === 1 && fixText.includes(roundedSum(exp2.rows, "sales_amount")), { fixCalls: fixCalls.map((c) => [c.params, c.status]) });
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await banner.waitFor({ state: "detached", timeout: 8000 }).catch(() => {});
  check("Retry refetches and clears the error", (await banner.count()) === 0 && (await page.locator("[data-stale=false]").count()) === 1 && (await getCalls()).some((c) => c.status === 200), {});

  // ---------------------------------------------------------------- 6. Refresh button
  await resetCalls();
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  calls = await waitFor(async () => (await getCalls()).filter((c) => c.status === 200));
  check("@Run(sales) refetches the same parameters", calls.length === 1 && calls[0].query_id === "sales_by_customer" && calls[0].params.start_date === "2016-02-15", { calls });
  const unexpected = consoleErrors.filter((e) => !e.includes("422") && !e.includes("invalid_range") && !/404 \(Not Found\)/.test(e));
  check("no console errors besides the deliberate 422 (and the favicon 404)", unexpected.length === 0, { consoleErrors });
  allRequests.push(...requests);
  await context.close();

  // ---------------------------------------------------------------- 7. timezones: the picked day is sent
  for (const timezoneId of ["Pacific/Kiritimati", "America/Los_Angeles"]) {
    await resetCalls();
    const t = await newPage(browser, { timezoneId });
    await t.page.goto(`${APP}/?app=spike-b-sales`);
    await t.page.getByRole("button", { name: "Refresh", exact: true }).waitFor();
    await pickDate(t.page, 0, { year: 2016, month: "February", day: 1 });
    const c = await waitFor(async () => (await getCalls()).find((x) => x.params.start_date && x.params.start_date !== "2016-01-01"));
    check(`timezone ${timezoneId}: picked 2016-02-01 is sent as 2016-02-01`, c && c.params.start_date === "2016-02-01", { call: c });
    allRequests.push(...t.requests);
    await t.context.close();
  }

  // ---------------------------------------------------------------- 7b. upstream DatePicker: second pick dropped
  {
    await resetCalls();
    const u = await newPage(browser);
    await u.page.goto(`${APP}/?app=spike-b-sales&library=upstream`);
    await u.page.getByRole("button", { name: "Refresh", exact: true }).waitFor();
    await pickDate(u.page, 1, { year: 2016, month: "February", day: 10 });
    await waitFor(async () => (await getCalls()).find((x) => x.params.end_date === "2016-02-10"));
    await pickDate(u.page, 1, { year: 2016, month: "February", day: 20 });
    await sleep(2000);
    const shown = (await u.page.locator(".openui-date-picker-renderer-floating-input-container").nth(1).innerText()).trim();
    const ends = (await getCalls()).map((x) => x.params.end_date);
    check("upstream DatePicker (reproduces lang-core store bug): second pick is dropped, no re-query", shown === "Feb 10, 2016" && !ends.includes("2016-02-20"), { shown, ends });
    allRequests.push(...u.requests);
    await u.context.close();
  }

  // ---------------------------------------------------------------- 8. renamed query ids, same frontend
  await resetCalls();
  currentApp = "spike-b-sales-renamed";
  const r = await newPage(browser);
  await r.page.goto(`${APP}/?app=spike-b-sales-renamed`);
  await r.page.getByText(expected.rows[0].customer_name, { exact: true }).first().waitFor({ timeout: 10000 });
  const renamedRows = await tableRows(r.page, 0);
  calls = await getCalls();
  check("renamed bundle renders the same data through renamed tools", JSON.stringify(renamedRows.map((x) => x.slice(0, 2))) === JSON.stringify(expected.rows.map((x) => [x.customer_name, x.sales_amount])) && calls.some((c) => c.query_id === "q_rev_by_cust_v7"), { tools: [...new Set(calls.map((c) => c.query_id))] });
  await r.page.screenshot({ path: join(ART, "8-renamed-bundle.png"), fullPage: true });
  allRequests.push(...r.requests);
  await r.context.close();

  // ---------------------------------------------------------------- 9. probes: keystrokes, refresh, decimals, empty
  await resetCalls();
  currentApp = "spike-b-probes";
  const p = await newPage(browser);
  await p.page.goto(`${APP}/?app=spike-b-probes`);
  await p.page.getByText("raw sum:", { exact: false }).waitFor();
  await p.page.waitForFunction(() => /rows: 0/.test(document.body.innerText) && !/raw sum: 0\n/.test(document.body.innerText));
  await sleep(500);
  const ptext = await p.page.locator("[data-testid=openui-root]").innerText();
  const liveExp = await runDirect("spike-b-probes", "sales_by_customer", { start_date: "2016-01-01", end_date: "2016-01-31" });
  const rawSum = liveExp.rows.reduce((a, x) => a + Number(x.sales_amount), 0);
  check("decimal strings: @Sum is a float sum (raw)", ptext.includes(`raw sum: ${rawSum}`), { rawSum, exactCents: liveExp.rows.reduce((a, x) => a + Math.round(Number(x.sales_amount) * 100), 0) / 100 });
  const bars = await p.page.locator(".openui-horizontal-bar-chart-main-container svg").evaluateAll((svgs) => svgs.map((s) => [...s.querySelectorAll("path")].map((x) => x.getAttribute("d")).join("|")));
  check("decimal strings and @Round numbers draw identical bars", bars.length >= 2 && bars[0] === bars[1] && bars[0].length > 0, { charts: bars.length });
  // Pie: react-ui's 1-D charts (Pie, Radial, SingleStackedBar) map non-number values to 0.
  const pie = await p.page.evaluate(() => {
    const leaf = [...document.querySelectorAll("[data-testid=openui-root] *")].find((e) => e.children.length === 0 && e.textContent.trim() === "pair: pie");
    let card = leaf;
    while (card && card.querySelectorAll("svg").length === 0) card = card.parentElement;
    return card ? [...card.children].slice(1).map((c) => c.innerText) : [];
  });
  check("PieChart: decimal strings render as 0% slices; @Round numbers render correctly", pie.length === 2 && /0\.0%/.test(pie[0]) && !/\b[1-9]\d?\.\d%/.test(pie[0]) && /\b[1-9]\d?\.\d%/.test(pie[1]), { pie: pie.map((t) => t.slice(0, 120)) });
  for (const kind of ["bar", "line"]) {
    const halves = await p.page.evaluate((title) => {
      const leaf = [...document.querySelectorAll("[data-testid=openui-root] *")].find((e) => e.children.length === 0 && e.textContent.trim() === title);
      let card = leaf;
      while (card && card.querySelectorAll("svg path").length === 0) card = card.parentElement;
      if (!card) return null;
      const svgs = [...card.querySelectorAll("svg")].filter((sv) => [...sv.querySelectorAll("path")].some((x) => (x.getAttribute("d") ?? "").length > 30));
      const ds = svgs.map((sv) => [...sv.querySelectorAll("path")].map((x) => x.getAttribute("d")).join("|"));
      return { n: ds.length, a: ds.slice(0, ds.length / 2).join("#"), b: ds.slice(ds.length / 2).join("#") };
    }, `pair: ${kind}`);
    check(`decimal strings and @Round numbers draw identical ${kind} chart paths`, halves && halves.n >= 2 && halves.n % 2 === 0 && halves.a.length > 0 && halves.a === halves.b, { svgs: halves?.n, same: halves ? halves.a === halves.b : null });
  }
  check("empty rows: count 0, empty chart and table render without errors", ptext.includes("rows: 0") && (await diagnostics(p.page, "openui-errors")) === "[]", {});

  // auto-refresh: 4th Query argument = 2 seconds
  await resetCalls();
  await sleep(5200);
  const live = (await getCalls()).filter((c) => c.query_id === "sales_by_customer" && c.params.start_date === "2016-01-01");
  check("Query refresh interval (2 s) refetches on a timer", live.length >= 2, { liveCalls: live.length });

  // per-keystroke re-query: type "1001" fast into an Input bound to $cid
  await resetCalls();
  await p.page.getByPlaceholder("e.g. 1001").pressSequentially("1001", { delay: 40 });
  const want = await runDirect("spike-b-probes", "customer_invoices", { customer_id: 1001 });
  await sleep(2500);
  const log = (await toolLog(p.page)).split("\n").filter((l) => l.includes("customer_invoices"));
  const sent = log.filter((l) => l.startsWith("sent")).map((l) => l.match(/"customer_id":(\d+)/)?.[1]);
  const okOrder = log.filter((l) => l.startsWith("ok")).map((l) => l.match(/"customer_id":(\d+)/)?.[1]);
  const invRows = await tableRows(p.page, 0);
  check("typing re-queries per keystroke (no debounce)", sent.join(",") === "1,10,100,1001", { sent, okOrder });
  check("final render shows the last input's result even if responses arrived out of order", JSON.stringify(invRows.map((x) => x[0])) === JSON.stringify(want.rows.map((x) => String(x.invoice_id))), { okOrder, invRows: invRows.map((x) => x[0]) });
  await p.page.screenshot({ path: join(ART, "9-probes.png"), fullPage: true });
  allRequests.push(...p.requests);
  await p.context.close();

  // ---------------------------------------------------------------- 10. egress and hard-coding
  const offHost = allRequests.filter((u) => !u.startsWith(APP) && !u.startsWith("data:") && !u.startsWith("blob:"));
  check("every browser request went to the local app origin", offHost.length === 0, { offHost: [...new Set(offHost)], total: allRequests.length });

  const toolNames = ["sales_by_customer", "customer_invoices", "q_rev_by_cust_v7", "q_cust_inv_v3"];
  const hits = [];
  const walk = (dir) => {
    for (const f of readdirSync(dir)) {
      const full = join(dir, f);
      if (statSync(full).isDirectory()) walk(full);
      else for (const n of toolNames) if (readFileSync(full, "utf8").includes(n)) hits.push(`${full}: ${n}`);
    }
  };
  walk(join(REPO, "frontend", "src"));
  check("no query id is written in frontend/src", hits.length === 0, { hits });
} finally {
  await browser.close();
  writeFileSync(join(ART, "spike-b-report.json"), `${JSON.stringify({ at: new Date().toISOString(), results }, null, 2)}\n`);
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exitCode = failed ? 1 : 0;
}
