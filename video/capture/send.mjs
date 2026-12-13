// Queue a command file for a running session (session.mjs) and print its result.
//
//   node video/capture/send.mjs <take> <command.mjs> [timeout-seconds]
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { OUT, sleep } from "./lib.mjs";

const [take, file, timeout = "120"] = process.argv.slice(2);
const cmdDir = join(OUT, "takes", take, "cmd");
mkdirSync(cmdDir, { recursive: true });
const n = readdirSync(cmdDir).filter((f) => f.endsWith(".mjs")).length;
const name = `${String(n).padStart(3, "0")}-${basename(file)}`;
copyFileSync(file, join(cmdDir, name));
const out = join(cmdDir, name.replace(/\.mjs$/, ".out.json"));
const deadline = Date.now() + Number(timeout) * 1000;
while (!existsSync(out) && Date.now() < deadline) await sleep(200);
if (!existsSync(out)) {
  console.log(`no result for ${name} after ${timeout} s (still running)`);
  process.exit(3);
}
const result = JSON.parse(readFileSync(out, "utf-8"));
console.log(typeof result.value === "string" ? result.value : JSON.stringify(result, null, 1));
if (!result.ok) process.exit(1);
