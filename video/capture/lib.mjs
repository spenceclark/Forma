// Shared helpers for the demo-video captures.
//
// A "take" is a folder of JPEG frames plus manifest.json: every frame Chromium painted, with
// its wall-clock time, and every scripted event (clicks, markers) on the same clock. The
// compositor (video/render.mjs) picks frames by time, so real-time footage stays real time
// and accelerated footage is a pure time mapping.
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
export const REPO = resolve(HERE, "..", "..");
export const OUT = join(REPO, "var", "video");

// Playwright is installed for the browser suites; reuse it rather than installing it twice.
const require = createRequire(join(REPO, "tests", "browser", "package.json"));
export const { chromium } = require("playwright");

// 1280x720 CSS pixels at 1.5x: a 1920x1080 frame with UI large enough to read on a phone.
export const VIEWPORT = { width: 1280, height: 720 };
export const SCALE = 1.5;

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** A visible pointer and click ripple: headless Chromium paints no mouse cursor. */
const CURSOR_SCRIPT = `(() => {
  if (window.__formaCursor) return;
  window.__formaCursor = true;
  const make = () => {
    const c = document.createElement("div");
    c.id = "__forma_cursor";
    c.style.cssText = "position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transform:translate(-100px,-100px);will-change:transform";
    c.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2l15 7.2-6.4 2.1-2.3 6.5z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.documentElement.appendChild(c);
    const move = (e) => { c.style.transform = "translate(" + (e.clientX - 3) + "px," + (e.clientY - 2) + "px)"; };
    window.addEventListener("mousemove", move, true);
    window.addEventListener("mousedown", (e) => {
      const r = document.createElement("div");
      r.style.cssText = "position:fixed;left:" + (e.clientX - 16) + "px;top:" + (e.clientY - 16) + "px;width:32px;height:32px;border-radius:50%;border:2.5px solid rgba(99,91,255,.9);background:rgba(99,91,255,.18);z-index:2147483646;pointer-events:none;transition:transform .45s ease-out,opacity .45s ease-out";
      document.documentElement.appendChild(r);
      requestAnimationFrame(() => { r.style.transform = "scale(1.9)"; r.style.opacity = "0"; });
      setTimeout(() => r.remove(), 500);
    }, true);
  };
  if (document.documentElement) make(); else document.addEventListener("DOMContentLoaded", make);
})();`;

export async function launch({ headless = true } = {}) {
  return chromium.launch({ channel: "chrome", headless, args: ["--force-color-profile=srgb", "--hide-scrollbars", `--force-device-scale-factor=${SCALE}`] });
}

export async function newContext(browser, { storageState, colorScheme = "light", cursor = true } = {}) {
  const context = await browser.newContext({
    viewport: VIEWPORT,
    deviceScaleFactor: SCALE,
    colorScheme,
    locale: "en-GB",
    timezoneId: "Europe/London",
    storageState,
  });
  if (cursor) await context.addInitScript(CURSOR_SCRIPT);
  return context;
}

/** Record a page into var/video/takes/<name>. Returns { mark, stop }. */
export async function record(page, name, { quality = 92 } = {}) {
  const dir = join(OUT, "takes", name);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(join(dir, "frames"), { recursive: true });
  const frames = [];
  const events = [];
  let n = 0;
  const session = await page.context().newCDPSession(page);
  session.on("Page.screencastFrame", (f) => {
    const file = `${String(n++).padStart(6, "0")}.jpg`;
    writeFileSync(join(dir, "frames", file), Buffer.from(f.data, "base64"));
    frames.push({ t: f.metadata.timestamp, file });
    session.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => undefined);
  });
  await session.send("Page.startScreencast", { format: "jpeg", quality, everyNthFrame: 1 });
  const mark = (label, extra = {}) => {
    const e = { t: Date.now() / 1000, label, ...extra };
    events.push(e);
    console.log(`[${name}] ${label}${Object.keys(extra).length ? " " + JSON.stringify(extra) : ""}`);
    return e;
  };
  const flush = async () => {
    const manifest = { name, viewport: VIEWPORT, scale: SCALE, frames, events };
    writeFileSync(join(dir, "manifest.json"), JSON.stringify(manifest));
    return manifest;
  };
  const stop = async () => {
    await session.send("Page.stopScreencast").catch(() => undefined);
    await sleep(150);
    const manifest = await flush();
    console.log(`[${name}] ${frames.length} frames, ${(frames.at(-1).t - frames[0].t).toFixed(1)} s`);
    return manifest;
  };
  // A navigation rebuilds the page, and the drawn pointer with it: put it back where it was.
  page.on("framenavigated", (frame) => {
    if (frame !== page.mainFrame() || !page.__pointer) return;
    const { x, y } = page.__pointer;
    page.mouse.move(x + 1, y).then(() => page.mouse.move(x, y)).catch(() => undefined);
  });
  return { mark, stop, flush, dir };
}

/** Move the pointer along an eased path at about 60 Hz, so the movement is visible on film. */
export async function glide(page, x, y, ms = 650) {
  const from = page.__pointer ?? { x: VIEWPORT.width / 2, y: VIEWPORT.height / 2 };
  const steps = Math.max(2, Math.round(ms / 16));
  const start = Date.now();
  for (let i = 1; i <= steps; i++) {
    const p = i / steps;
    const e = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
    await page.mouse.move(from.x + (x - from.x) * e, from.y + (y - from.y) * e);
    const due = start + (ms * i) / steps;
    const wait = due - Date.now();
    if (wait > 0) await sleep(wait);
  }
  page.__pointer = { x, y };
}

/** Glide to the centre of a locator (or an offset inside it) and click it. */
export async function clickOn(page, locator, { ms = 650, dx = 0.5, dy = 0.5, pause = 120 } = {}) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box) throw new Error("clickOn: element has no box");
  const x = box.x + box.width * dx;
  const y = box.y + box.height * dy;
  await glide(page, x, y, ms);
  await sleep(pause);
  await page.mouse.down();
  await sleep(60);
  await page.mouse.up();
  return { x, y };
}

/** Scroll the page smoothly by dy CSS pixels. */
export async function smoothScroll(page, dy, ms = 700) {
  const steps = Math.max(2, Math.round(ms / 16));
  let done = 0;
  const start = Date.now();
  for (let i = 1; i <= steps; i++) {
    const p = i / steps;
    const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
    const target = Math.round(dy * e);
    await page.mouse.wheel(0, target - done);
    done = target;
    const wait = start + (ms * i) / steps - Date.now();
    if (wait > 0) await sleep(wait);
  }
}
