// The stills for Part 1 of the article: the build-time / run-time diagram
// (stage/build-run-diagram.js), the headline numbers and the runtime-test status board
// (stage/article-stills.js). PNG at 2x, transparent background.
//   node video/export-article-stills.mjs [out-dir] [light|dark]   (default: docs/series/img, both themes)
import { mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { OUT, REPO, chromium } from "./capture/lib.mjs";
import { STATS_SIZE, STATUS_SIZE, statsSVG, statusSVG } from "./stage/article-stills.js";
import { HEIGHT, WIDTH, buildRunSVG } from "./stage/build-run-diagram.js";

const FIGURES = [
  { name: "build-run", width: WIDTH, height: HEIGHT, svg: buildRunSVG },
  { name: "headline-numbers", ...STATS_SIZE, svg: statsSVG },
  { name: "runtime-status", ...STATUS_SIZE, svg: statusSVG },
];

const dir = resolve(process.argv[2] ?? join(REPO, "docs", "series", "img"));
mkdirSync(dir, { recursive: true });
const fonts = join(REPO, "frontend", "node_modules", "@fontsource-variable");
const font = (family, file, weights) =>
  `@font-face { font-family: "${family}"; src: url("${pathToFileURL(join(fonts, file)).href}") format("woff2"); font-weight: ${weights}; }`;
const themes = ["light", "dark"].filter((t) => !process.argv[3] || t === process.argv[3]);

const browser = await chromium.launch({ channel: "chrome", args: ["--force-color-profile=srgb"] });
const html = join(OUT, "exp", "article-still.html");
mkdirSync(join(OUT, "exp"), { recursive: true });
for (const fig of FIGURES) {
  const page = await browser.newPage({ viewport: { width: fig.width, height: fig.height }, deviceScaleFactor: 2 });
  for (const theme of themes) {
    writeFileSync(
      html,
      `<!doctype html><meta charset="utf-8"><style>
${font("Inter Variable", "inter/files/inter-latin-wght-normal.woff2", "100 900")}
${font("Bricolage Grotesque Variable", "bricolage-grotesque/files/bricolage-grotesque-latin-wght-normal.woff2", "200 800")}
html, body { margin: 0; background: transparent; } svg { display: block; }</style>${fig.svg({ theme })}`,
    );
    await page.goto(pathToFileURL(html).href);
    await page.evaluate(() => Promise.all([document.fonts.load('700 36px "Bricolage Grotesque Variable"'), document.fonts.load('italic 600 30px "Bricolage Grotesque Variable"'), document.fonts.load('500 22px "Inter Variable"')]));
    const file = join(dir, `${theme}-${fig.name}.png`);
    await page.screenshot({ path: file, omitBackground: true });
    console.log(file);
  }
  await page.close();
}
await browser.close();
