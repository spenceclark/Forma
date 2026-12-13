// Opens a visible Chromium window on Auto Ontology's sign-in page and waits for a person to
// sign in. The session is then saved to var/video/ao-state.json (gitignored) so the capture
// scripts can film AO's own UI. Nothing here reads or types a password.
//
//   node video/capture/ao-signin.mjs
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, OUT } from "./lib.mjs";

const AO = process.env.AO_URL ?? "http://localhost:3000";
const WAIT_MIN = Number(process.env.AO_SIGNIN_WAIT_MIN ?? 40);

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: false, args: ["--window-size=900,760"] });
const context = await browser.newContext({ viewport: null });
const page = await context.newPage();
await page.goto(`${AO}/login`);
console.log(`waiting up to ${WAIT_MIN} min for sign-in at ${AO}/login`);
try {
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: WAIT_MIN * 60_000 });
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await context.storageState({ path: join(OUT, "ao-state.json") });
  console.log(`signed in; now at ${new URL(page.url()).pathname}; session saved`);
} catch (e) {
  console.log(`no sign-in: ${String(e).split("\n")[0]}`);
  process.exitCode = 2;
} finally {
  await browser.close();
}
