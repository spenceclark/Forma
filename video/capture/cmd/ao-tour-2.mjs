// Parts 2 and 3 of the Auto Ontology footage (see ao-tour.mjs): the database explorer, then
// the Invoice Line term and its certified SQL attribute.
export default async ({ page, sleep, mark, glide, clickOn, smoothScroll }) => {
  await clickOn(page.locator('a[href="/chat"]').first(), { ms: 600 });
  await page.waitForURL(/\/chat/);
  await sleep(800);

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
  const lines = page.locator("span", { hasText: /^invoicelines$/ }).first();
  await lines.waitFor({ timeout: 15_000 });
  const y = await lines.evaluate((e) => e.getBoundingClientRect().y);
  await smoothScroll(Math.round(y - 150), 2200);
  mark("data-invoices");
  await sleep(2800);
  mark("data-end");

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
  const ay = await attr.evaluate((e) => e.getBoundingClientRect().y);
  await smoothScroll(Math.round(ay - 560), 1500);
  mark("term-scrolled");
  await sleep(1400);
  await clickOn(attr, { ms: 700 });
  await page.waitForURL(/sqlAttr=/);
  mark("attr-open");
  await glide(900, 600, 700);
  await sleep(4500);
  mark("attr-end");
  return "data and glossary recorded";
};
