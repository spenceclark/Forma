// Render the demo video from the stage (video/stage): step window.stage.renderAt(t) at 30 fps in
// headless Chrome, screenshot each frame, and pipe the frames to ffmpeg.
//
//   node video/render.mjs --stills 2,6,10 [--out var/video/stills]   review frames as JPEG
//   node video/render.mjs --video var/video/out/picture.mp4 [--from 0 --to 70]
//   node video/render.mjs --video out.mp4 --workers 4                 render in parallel pages
import { spawn } from "node:child_process";
import { createReadStream, existsSync, mkdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { OUT, REPO, chromium } from "./capture/lib.mjs";

const FPS = 30;
const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i < 0 ? fallback : args[i + 1];
};

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json", ".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2" };

/** Serve the repository to the stage, on this machine only. */
function serve() {
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://x").pathname;
    if (url === "/favicon.ico") {
      res.writeHead(204).end();
      return;
    }
    const path = normalize(join(REPO, decodeURIComponent(url)));
    if (!path.startsWith(REPO) || !existsSync(path) || !statSync(path).isFile()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "content-type": TYPES[extname(path)] ?? "application/octet-stream", "cache-control": "max-age=3600" });
    createReadStream(path).pipe(res);
  });
  return new Promise((done) => server.listen(0, "127.0.0.1", () => done(server)));
}

async function openStage(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
  page.on("requestfailed", (r) => problems.push(`failed: ${r.url()}`));
  page.on("response", (r) => r.status() >= 400 && problems.push(`${r.status()}: ${r.url()}`));
  await page.goto(`${base}/video/stage/index.html`);
  await page.waitForFunction(() => document.body.dataset.ready === "1", null, { timeout: 30000 }).catch(() => {
    throw new Error(`the stage did not load:\n${problems.join("\n")}`);
  });
  const cdp = await context.newCDPSession(page);
  const shoot = async (t, format, quality) => {
    await page.evaluate((time) => window.stage.renderAt(time), t);
    const { data } = await cdp.send("Page.captureScreenshot", { format, quality, optimizeForSpeed: true });
    return Buffer.from(data, "base64");
  };
  return { page, shoot, problems, close: () => context.close() };
}

const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch({ channel: "chrome", args: ["--force-color-profile=srgb", "--hide-scrollbars"] });
let failed = false;
try {
  if (opt("stills")) {
    const dir = resolve(opt("out", join(OUT, "stills")));
    mkdirSync(dir, { recursive: true });
    const stage = await openStage(browser, base);
    for (const t of opt("stills").split(",").map(Number)) {
      const file = join(dir, `t${t.toFixed(2).padStart(5, "0")}.jpg`);
      writeFileSync(file, await stage.shoot(t, "jpeg", 90));
      console.log(file);
    }
    if (stage.problems.length) console.log(stage.problems.join("\n"));
  } else if (opt("video")) {
    const out = resolve(opt("video"));
    const first = Math.round(Number(opt("from", 0)) * FPS);
    const last = Math.round(Number(opt("to", 70)) * FPS); // exclusive
    const workers = Number(opt("workers", 3));
    const total = last - first;
    // Each worker renders a contiguous run of frames into its own segment; the segments are then
    // joined without re-encoding (each starts on a keyframe).
    const size = Math.ceil(total / workers);
    const runs = Array.from({ length: workers }, (_, i) => ({ a: first + i * size, b: Math.min(last, first + (i + 1) * size) })).filter((r) => r.a < r.b);
    let rendered = 0;
    const started = Date.now();
    const problems = [];
    const parts = await Promise.all(
      runs.map(async (run, index) => {
        const part = out.replace(/\.mp4$/, `.part${index}.mp4`);
        const ff = spawn(
          "ffmpeg",
          ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "png", "-i", "-",
            "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
            "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-r", String(FPS),
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", part],
          { stdio: ["pipe", "inherit", "inherit"] },
        );
        const ffDone = new Promise((done, fail) => ff.on("close", (code) => (code === 0 ? done() : fail(new Error(`ffmpeg exited ${code}`)))));
        const write = (buf) => new Promise((done) => (ff.stdin.write(buf) ? done() : ff.stdin.once("drain", done)));
        const stage = await openStage(browser, base);
        for (let f = run.a; f < run.b; f++) {
          await write(await stage.shoot(f / FPS, "png"));
          rendered++;
          if (rendered % 150 === 0) console.log(`${rendered}/${total} frames, ${((Date.now() - started) / 1000).toFixed(0)} s`);
        }
        problems.push(...stage.problems);
        await stage.close();
        ff.stdin.end();
        await ffDone;
        return part;
      }),
    );
    const list = out.replace(/\.mp4$/, ".parts.txt");
    writeFileSync(list, parts.map((p) => `file '${p.replace(/\\/g, "/")}'`).join("\n"));
    await new Promise((done, fail) =>
      spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list, "-c", "copy", "-movflags", "+faststart", out], { stdio: "inherit" }).on("close", (code) =>
        code === 0 ? done() : fail(new Error(`ffmpeg concat exited ${code}`)),
      ),
    );
    for (const p of [...parts, list]) rmSync(p);
    console.log(`${out}: ${total} frames in ${((Date.now() - started) / 1000).toFixed(0)} s`);
    if (problems.length) {
      failed = true;
      console.log([...new Set(problems)].join("\n"));
    }
  } else {
    console.log("usage: node video/render.mjs --stills 2,6,10 | --video out.mp4 [--from s --to s --workers n]");
  }
} finally {
  await browser.close();
  server.close();
}
process.exit(failed ? 1 : 0);
