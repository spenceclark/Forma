// The Auto Ontology footage, in one pass: the term graph, the database explorer, and the
// Invoice Line term with its certified "Amount Excluding Tax" SQL attribute.
const AO = "http://localhost:3000";
export default async ({ page, sleep, mark, glide, clickOn, smoothScroll }) => {
  // 1. The graph of business terms assembling itself.
  await page.goto(`${AO}/exploration`);
  mark("graph-goto");
  await glide(820, 420, 500);
  await page.waitForSelector("canvas", { timeout: 30_000 });
  mark("graph-canvas");
  await sleep(10_000);
  mark("graph-settled");
  await clickOn(page.locator('button[aria-label="Reset View to Initial Position"]'), { ms: 800 });
  mark("graph-fit");
  await sleep(2600);
  const search = page.locator('input[placeholder^="Search terms"]').first();
  await clickOn(search, { ms: 700, dx: 0.45 });
  await sleep(250);
  await search.pressSequentially("Invoice", { delay: 75 });
  mark("graph-typed");
  await sleep(900);
  await clickOn(page.getByText("Invoice", { exact: true }).first(), { ms: 450 });
  mark("graph-picked");
  await glide(1010, 330, 900);
  await sleep(3600);
  mark("graph-end");

  // 2. The database explorer: database -> sales schema -> tables, down to invoices.
  await clickOn(page.locator('a[href="/data"]').first(), { ms: 800 });
  await page.waitForURL(/\/data/);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  mark("data-open");
  await sleep(1400);
  await clickOn(page.getByText("wideworldimporters", { exact: true }).last(), { ms: 700 });
  await page.waitForLoadState("networkidle").catch(() => undefined);
  mark("data-db");
  await sleep(1700);
  await clickOn(page.getByText("sales", { exact: true }).last(), { ms: 700 });
  await page.waitForLoadState("networkidle").catch(() => undefined);
  mark("data-sales");
  await sleep(1500);
  await glide(820, 430, 500);
  const invoices = page.locator("h2,h3", { hasText: /^invoices$/ }).first();
  const box = await invoices.boundingBox();
  await smoothScroll(Math.round(box.y - 180), 2200);
  mark("data-invoices");
  await sleep(2600);
  mark("data-end");

  // 3. The glossary: Invoice Line, then its certified SQL attribute.
  await clickOn(page.locator('a[href="/terms"]').first(), { ms: 800 });
  await page.waitForURL(/\/terms/);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  mark("terms-open");
  await sleep(1300);
  const find = page.locator('input[placeholder^="Search Terms"]').first();
  await clickOn(find, { ms: 700, dx: 0.3 });
  await find.pressSequentially("Invoice Line", { delay: 60 });
  mark("terms-typed");
  await sleep(1600);
  await clickOn(page.locator("h2", { hasText: /^Invoice Line$/ }).first(), { ms: 600 });
  await page.waitForLoadState("networkidle").catch(() => undefined);
  mark("term-open");
  await sleep(2200);
  await glide(700, 430, 500);
  const attr = page.getByText("Amount Excluding Tax", { exact: true }).first();
  const abox = await attr.boundingBox();
  await smoothScroll(Math.round(abox.y - 560), 1500);
  mark("term-scrolled");
  await sleep(1400);
  await clickOn(attr, { ms: 700 });
  await page.waitForURL(/sqlAttr=/);
  mark("attr-open");
  await glide(900, 600, 700);
  await sleep(4500);
  mark("attr-end");
  return "tour recorded";
};
