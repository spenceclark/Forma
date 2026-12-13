// Three seconds of the Library, to check frame size, sharpness and frame rate before a long take.
import { clickOn, glide, launch, newContext, record, sleep } from "./lib.mjs";

const BASE = process.env.FORMA_URL ?? "http://127.0.0.1:8120";
const browser = await launch();
const context = await newContext(browser);
const page = await context.newPage();
await page.goto(BASE);
await page.waitForSelector(".forma-title");
const take = await record(page, "test");
await sleep(400);
await glide(page, 900, 300, 700);
await clickOn(page, page.locator('[data-testid="new-app"]'));
await page.waitForSelector('[data-testid="request"]');
await sleep(1200);
const manifest = await take.stop();
const ts = manifest.frames.map((f) => f.t);
const gaps = ts.slice(1).map((t, i) => t - ts[i]);
console.log("frames", ts.length, "median gap ms", (gaps.sort((a, b) => a - b)[gaps.length >> 1] * 1000).toFixed(1));
await browser.close();
