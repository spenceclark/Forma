// The on-camera interactions with a customer explorer: narrow the date range, pick two other
// customers, then look at the selected customer's invoices. Works on the Create preview and on
// a saved app alike; INTERACT_* in the take's interact.json say which date and how far to scroll.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export default async ({ page, clickOn, glide, smoothScroll, sleep, mark, dir }) => {
  const cfg = { year: "2015", month: "July", day: "1", picker: 1, ...(existsSync(join(dir, "interact.json")) ? JSON.parse(readFileSync(join(dir, "interact.json"), "utf-8")) : {}) };
  const ran = () => page.waitForResponse((r) => /\/queries\/[^/]+\/run$/.test(r.url()), { timeout: 8000 }).catch(() => null);
  const scrollTo = async (y, ms) => smoothScroll(Math.round(y - (await page.evaluate(() => window.scrollY))), ms);
  const docY = (locator) => locator.evaluate((e) => e.getBoundingClientRect().y + window.scrollY);

  // Start with the date range and the top of the customer list in view.
  const opener = page.locator(".openui-date-picker-renderer-floating-input-container").nth(cfg.picker);
  if (((await opener.getAttribute("class")) ?? "").includes("container-open")) await opener.click();
  await scrollTo((await docY(opener)) - 324, 900);
  await glide(760, 330, 500);
  await sleep(900);

  // 1. Date range: To -> 1 July 2015.
  mark("date-start");
  await clickOn(opener, { ms: 700 });
  mark("date-open");
  await sleep(700);
  await clickOn(page.locator(".openui-calendar-years-dropdown"), { ms: 500 });
  await page.getByRole("listbox").waitFor();
  await sleep(350);
  await clickOn(page.getByRole("option", { name: cfg.year, exact: true }), { ms: 450 });
  await page.getByRole("listbox").waitFor({ state: "detached" });
  mark("date-year");
  await sleep(350);
  await clickOn(page.locator(".openui-calendar-months-dropdown"), { ms: 450 });
  await page.getByRole("listbox").waitFor();
  await sleep(350);
  await clickOn(page.getByRole("option", { name: cfg.month, exact: true }), { ms: 450 });
  await page.getByRole("listbox").waitFor({ state: "detached" });
  mark("date-month");
  await sleep(450);
  const day = page.locator(".openui-calendar-month-grid button").filter({ hasText: new RegExp(`^${cfg.day}$`) }).first();
  const response = ran();
  await clickOn(day, { ms: 550 });
  mark("date-picked");
  await response;
  mark("date-updated");
  await sleep(500);
  if (((await opener.getAttribute("class")) ?? "").includes("container-open")) {
    await clickOn(opener, { ms: 400 });
    mark("date-closed");
  }
  await glide(820, 420, 600);
  await sleep(2000);
  mark("date-end");

  // 2. Pick two customers from the bottom of the first page, with the detail in view below.
  const views = page.getByRole("button", { name: "View", exact: true });
  const count = await views.count();
  const last = views.nth(count - 1);
  const prev = views.nth(count - 2);
  await scrollTo((await docY(prev)) - 62, 1500);
  mark("detail-in-view");
  await sleep(1300);
  let r = ran();
  await clickOn(last, { ms: 650 });
  mark("customer-1");
  await r;
  await sleep(1900);
  r = ran();
  await clickOn(prev, { ms: 500 });
  mark("customer-2");
  await r;
  await glide(900, 300, 700);
  await sleep(1900);
  mark("customer-end");

  // 3. Their invoices.
  const invoices = page.locator("th", { hasText: /^Invoice date$/ }).first();
  await scrollTo((await docY(invoices)) - 110, 1500);
  mark("invoices-in-view");
  await sleep(2200);
  mark("invoices-end");
  return { selected: await page.locator("text=/^Selected customer/").first().innerText().catch(() => null) };
};
