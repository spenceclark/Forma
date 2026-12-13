// Gather what the stage needs that is not footage into var/video/data.json: which takes to use,
// the saved app's real OpenUI source (for the code panel), the component tiles, and the terminal
// lines for the switch-off scene (the commands that were run and lines from their real output).
//   node video/prep.mjs
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { OUT, REPO } from "./capture/lib.mjs";

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Colour one line of OpenUI source: strings, $state and @functions, component names. */
function highlight(line) {
  let html = "";
  const re = /("(?:[^"\\]|\\.)*"?)|([$@][A-Za-z_]\w*)|\b([A-Z][A-Za-z]+)(?=\()|([\s\S])/g;
  for (const m of line.matchAll(re)) {
    if (m[1]) html += `<span class="s">${esc(m[1])}</span>`;
    else if (m[2]) html += `<span class="k">${esc(m[2])}</span>`;
    else if (m[3]) html += `<span class="f">${esc(m[3])}</span>`;
    else html += esc(m[4]);
  }
  return html;
}
const fit = (line, n) => (line.length > n ? `${line.slice(0, n - 1)}…` : line);

const bundle = JSON.parse(readFileSync(join(OUT, "hero-bundle.json"), "utf-8"));
const source = bundle.ui_source.split("\n");
// The lines that show the shape of an app: state, queries, a control, a table, a chart.
const want = [/^root =/, /^\$startDate/, /^\$endDate/, /^\$customerId/, /^top = Query/, /^monthly = Query/, /^invoices = Query/, null, /^startField/, /^endField/, /^topTable/, /^selName/, /^kpiTotal/, /^monthlyChart/, /^invoicesTable/];
const lines = want.map((re) => {
  if (!re) return "";
  const line = source.find((l) => re.test(l));
  if (!line) throw new Error(`the saved app has no line matching ${re}`);
  return highlight(fit(line, 53));
});

const tile = (name, x, y, w, h) => {
  if (!existsSync(join(OUT, "tiles", `${name}.png`))) throw new Error(`missing tile ${name}: run video/capture/tiles.mjs`);
  return { src: `/var/video/tiles/${name}.png`, x, y, w, h };
};

// The switch-off scene's terminal. `at` is seconds into the scene; commands type over `type` s.
const stopLog = readFileSync(join(OUT, "offline", "ao_stop.txt"), "utf-8");
// Auto Ontology's own services. (Its metadata store stopped too; it is left out so nobody takes
// it for the business database, which stays up.)
const stopped = ["auto-ontology-frontend", "auto-ontology", "auto-ontology-ingestion-service"];
for (const name of stopped) if (!stopLog.includes(`Container ${name} Stopped`)) throw new Error(`${name} was not stopped in ao_stop.txt`);
const terminal = [
  { at: 0.3, where: "auto-ontology", cmd: "docker compose stop", type: 0.45 },
  ...stopped.map((name, i) => ({ at: 0.9 + i * 0.13, text: ` Container ${name}  <span class="no">Stopped</span>` })),
  { at: 1.45, text: "" },
  { at: 1.5, where: "forma", cmd: "python scripts/runtime_offline.py", type: 0.5 },
  { at: 2.25, text: "egress guard on; credentials removed from env" },
  { at: 2.42, text: 'positive control api.anthropic.com: <span class="no">refused by guard</span>' },
  { at: 2.6, text: "runtime-only: no builder, no model SDK loaded;" },
  { at: 2.6, text: "serving published apps only" },
];

const data = {
  takes: { ao: "ao", hero: "explorer-build-2", offline: "offline", dash: "dashboard-build" },
  open: { take: "dash", mark: "preview-in-view", plus: -0.55 },
  logos: { nvidia: "/vendor/auto-ontology/mcp/auto_ontology_mcp/nvidia-mark.svg" },
  openui: {
    lines,
    // A column of real components; the table is clipped to its header and three rows.
    tiles: [tile("dates", 1030, 40, 350), tile("table", 1030, 181, 700, 226), tile("kpis", 1030, 425, 700), tile("bars", 1030, 559, 700)],
  },
  terminal,
  app: { id: bundle.app_id, title: bundle.title },
};
writeFileSync(join(OUT, "data.json"), JSON.stringify(data, null, 2));
console.log(`data.json: ${lines.length} code lines, ${data.openui.tiles.length} tiles, ${terminal.length} terminal lines (${REPO})`);
