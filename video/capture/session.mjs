// A recorded browser session driven by command files, so one take can span a long build and
// interactions that can only be scripted after seeing what was generated.
//
//   node video/capture/session.mjs <take> <url> [--state <storage-state.json>] [--dark]
//
// Commands are .mjs files dropped into var/video/takes/<take>/cmd/ (see send.mjs). Each
// default-exports async (ctx) => result, and runs in filename order. A file exporting
// `done = true` ends the take. Nothing is reloaded between commands, so page state persists.
import { existsSync, mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { clickOn, glide, launch, newContext, OUT, record, sleep, smoothScroll } from "./lib.mjs";

const [take, url, ...flags] = process.argv.slice(2);
if (!take || !url) throw new Error("usage: session.mjs <take> <url> [--state file] [--dark]");
const stateAt = flags.indexOf("--state");
const storageState = stateAt >= 0 ? flags[stateAt + 1] : undefined;

const browser = await launch();
const context = await newContext(browser, { storageState, colorScheme: flags.includes("--dark") ? "dark" : "light" });
const page = await context.newPage();
const consoleErrors = [];
page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text().slice(0, 300)));
page.on("pageerror", (e) => consoleErrors.push(String(e).slice(0, 300)));
await page.goto(url);
const rec = await record(page, take);
const cmdDir = join(rec.dir, "cmd");
mkdirSync(cmdDir, { recursive: true });
rec.mark("start", { url });

/** Visible elements worth scripting against, with their boxes in CSS pixels. */
const dump = (selector = "a,button,input,textarea,select,[role],th,td,h1,h2,h3,label,[data-testid]") =>
  page.evaluate((sel) => {
    const out = [];
    for (const el of document.querySelectorAll(sel)) {
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      out.push({
        tag: el.tagName.toLowerCase(),
        role: el.getAttribute("role"),
        testid: el.getAttribute("data-testid"),
        cls: String(el.className?.baseVal ?? el.className ?? "").slice(0, 80),
        text: (el.innerText ?? el.value ?? "").trim().replace(/\s+/g, " ").slice(0, 80),
        value: "value" in el ? String(el.value).slice(0, 60) : undefined,
        aria: el.getAttribute("aria-label"),
        box: [Math.round(r.x), Math.round(r.y + window.scrollY), Math.round(r.width), Math.round(r.height)],
      });
    }
    return { scrollY: window.scrollY, docHeight: document.documentElement.scrollHeight, items: out };
  }, selector);

const ctx = {
  page,
  mark: rec.mark,
  glide: (x, y, ms) => glide(page, x, y, ms),
  clickOn: (locator, opts) => clickOn(page, locator, opts),
  smoothScroll: (dy, ms) => smoothScroll(page, dy, ms),
  sleep,
  dump,
  shot: (name, opts = {}) => page.screenshot({ path: join(rec.dir, `${name}.png`), ...opts }),
  consoleErrors,
  dir: rec.dir,
};

const seen = new Set();
let finished = false;
while (!finished) {
  const next = readdirSync(cmdDir)
    .filter((f) => f.endsWith(".mjs") && !seen.has(f))
    .sort()[0];
  if (!next) {
    await sleep(200);
    continue;
  }
  seen.add(next);
  const outFile = join(cmdDir, next.replace(/\.mjs$/, ".out.json"));
  let result;
  try {
    const mod = await import(pathToFileURL(join(cmdDir, next)).href);
    rec.mark(`cmd:${next}`);
    const value = mod.default ? await mod.default(ctx) : null;
    finished = mod.done === true;
    result = { ok: true, value };
  } catch (e) {
    result = { ok: false, error: String(e?.stack ?? e).slice(0, 2000) };
  }
  rec.mark(`end:${next}`, { ok: result.ok });
  await rec.flush();
  writeFileSync(outFile, JSON.stringify(result, null, 1));
}
await rec.stop();
await browser.close();
if (!existsSync(join(rec.dir, "manifest.json"))) process.exitCode = 1;
