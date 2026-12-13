// Stills of the architecture graphic (video/stage/diagram.js) for the article: at build time,
// and at runtime with the build-time half switched off. PNG at 2x, transparent background.
//   node video/export-diagram.mjs [out-dir] [light|dark]     (default: docs/series/img, both themes)
import { mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { OUT, REPO, chromium } from "./capture/lib.mjs";
import { diagramSVG } from "./stage/diagram.js";

const dir = resolve(process.argv[2] ?? join(REPO, "docs", "series", "img"));
mkdirSync(dir, { recursive: true });
const fonts = join(REPO, "frontend", "node_modules", "@fontsource-variable");
const font = (family, file, weights) =>
  `@font-face { font-family: "${family}"; src: url("${pathToFileURL(join(fonts, file)).href}") format("woff2"); font-weight: ${weights}; }`;
const variants = [
  { name: "light-architecture", theme: "light", off: 0 },
  { name: "light-architecture-runtime", theme: "light", off: 1 },
  { name: "dark-architecture", theme: "dark", off: 0 },
  { name: "dark-architecture-runtime", theme: "dark", off: 1 },
].filter((v) => !process.argv[3] || v.theme === process.argv[3]);

const browser = await chromium.launch({ channel: "chrome", args: ["--force-color-profile=srgb"] });
const page = await browser.newPage({ viewport: { width: 1200, height: 840 }, deviceScaleFactor: 2 });
const html = join(OUT, "exp", "diagram.html");
mkdirSync(join(OUT, "exp"), { recursive: true });
for (const v of variants) {
  // flow 0.75 puts the travelling dots mid-edge.
  const svg = diagramSVG({ theme: v.theme, off: v.off, flow: 0.75, width: 1200 });
  writeFileSync(
    html,
    `<!doctype html><meta charset="utf-8"><style>
${font("Inter Variable", "inter/files/inter-latin-wght-normal.woff2", "100 900")}
${font("Bricolage Grotesque Variable", "bricolage-grotesque/files/bricolage-grotesque-latin-wght-normal.woff2", "200 800")}
html, body { margin: 0; background: transparent; } svg { display: block; }</style>${svg}`,
  );
  await page.goto(pathToFileURL(html).href);
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => Promise.all([document.fonts.load('700 36px "Bricolage Grotesque Variable"'), document.fonts.load('500 22px "Inter Variable"')]));
  const file = join(dir, `${v.name}.png`);
  await page.screenshot({ path: file, omitBackground: true });
  console.log(file);
}
await browser.close();
