// Still crops of real components from the two generated apps, for the OpenUI scene.
//   node video/capture/tiles.mjs <explorer-app-id> <dashboard-app-id>
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { launch, newContext, OUT, sleep } from "./lib.mjs";

const BASE = process.env.FORMA_URL ?? "http://127.0.0.1:8120";
const [explorer, dashboard] = process.argv.slice(2);
const dir = join(OUT, "tiles");
mkdirSync(dir, { recursive: true });
const browser = await launch();
const context = await newContext(browser, { cursor: false });
const page = await context.newPage();
// A narrow page, so the components are captured large enough to read as tiles.
await page.setViewportSize({ width: 760, height: 1500 });

/** Screenshot the union of some elements' boxes, padded. */
async function crop(name, locators, { pad = 14, maxH } = {}) {
  let box = null;
  for (const l of locators) {
    const b = await l.boundingBox();
    if (!b) continue;
    box = box ? { x: Math.min(box.x, b.x), y: Math.min(box.y, b.y), r: Math.max(box.r, b.x + b.width), b: Math.max(box.b, b.y + b.height) } : { x: b.x, y: b.y, r: b.x + b.width, b: b.y + b.height };
  }
  if (!box) throw new Error(`nothing to crop for ${name}`);
  const clip = { x: box.x - pad, y: box.y - pad, width: box.r - box.x + 2 * pad, height: Math.min(maxH ?? 1e9, box.b - box.y + 2 * pad) };
  await page.screenshot({ path: join(dir, `${name}.png`), clip });
  console.log(name, Math.round(clip.width * 1.5), "x", Math.round(clip.height * 1.5));
}

await page.goto(`${BASE}/?app=${explorer}`);
await page.waitForSelector("table");
await sleep(2500);
const pickers = page.locator(".openui-date-picker-renderer-floating-container");
await crop("dates", [page.getByText("From", { exact: true }).first(), pickers.nth(0), pickers.nth(1), page.getByText("To (not included)").first()]);
await crop("table", [page.locator("table").first()], { maxH: 269, pad: 0 });
const kpi = page.getByText("Invoiced sales (excl. tax)", { exact: true }).first();
await kpi.scrollIntoViewIfNeeded();
await sleep(600);
{
  // The two KPI cards have no stable hook: take the band around their labels, as wide as the table.
  const label = await kpi.boundingBox();
  const table = await page.locator("table").first().boundingBox();
  await page.screenshot({ path: join(dir, "kpis.png"), clip: { x: table.x - 6, y: label.y - 34, width: table.width + 12, height: 112 } });
}
const bars = page.locator('svg[role="img"]').first();
await bars.scrollIntoViewIfNeeded();
await sleep(900);
await crop("bars", [bars], { pad: 10 });

await page.goto(`${BASE}/?app=${dashboard}`);
await page.waitForSelector('svg[role="img"]');
await sleep(2500);
await crop("line", [page.locator('svg[role="img"]').first()], { pad: 10 });
await browser.close();
