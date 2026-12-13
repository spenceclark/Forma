// Print a take's events, or copy the frame nearest a time: node video/tools-frame.mjs <take> [label[+seconds] out.jpg]
import { copyFileSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { OUT } from "./capture/lib.mjs";
const [take, at, out] = process.argv.slice(2);
const dir = join(OUT, "takes", take);
const m = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf-8"));
const t0 = m.frames[0].t;
if (!at) {
  console.log(`${m.frames.length} frames over ${(m.frames.at(-1).t - t0).toFixed(1)} s`);
  for (const e of m.events) console.log(`${(e.t - t0).toFixed(2).padStart(8)}  ${e.label}`);
} else {
  const [label, plus = "0"] = at.split("+");
  const ev = /^[\d.]+$/.test(label) ? { t: t0 + Number(label) } : m.events.filter((e) => e.label === label).at(-1);
  const t = ev.t + Number(plus);
  const f = m.frames.filter((x) => x.t <= t).at(-1) ?? m.frames[0];
  copyFileSync(join(dir, "frames", f.file), out);
  console.log(`${f.file} at ${(f.t - t0).toFixed(2)} s`);
}
