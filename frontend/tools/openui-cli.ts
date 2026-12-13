/**
 * Build-time OpenUI tooling for the Python builder, called as a subprocess. No model calls, no
 * network: prompt generation and parsing are pure functions in @openuidev/lang-core.
 *
 *   npx tsx tools/openui-cli.ts prompt   --contracts a.json b.json [--rules rules.json]
 *   npx tsx tools/openui-cli.ts validate --program app.openui --contracts a.json b.json
 *   npx tsx tools/openui-cli.ts bundle   --program app.openui --contracts a.json b.json
 *                                        --app-id my-app --title "My app" --out app.bundle.json
 *   validate/bundle also take --allow <error-code>... to downgrade those codes to warnings.
 *
 * Every subcommand prints one JSON document on stdout. Exit code: 0 ok, 1 invalid program,
 * 2 usage or input error.
 */
import { generateSystemPrompt, type ToolSpec } from "@openuidev/lang-core";
import { openuiPromptOptions } from "@openuidev/react-ui/genui-lib";
import { formaLibrary } from "../src/runtime/library";
import { readFileSync, writeFileSync } from "node:fs";
import { isRecord, type AppBundle, type JsonValue, type QueryContract } from "../src/runtime/bundle";
import { checkProgram } from "./check-program";

// Belt and braces: lang-core's runtime telemetry is opt-in and off by default; keep it off.
process.env["OPENUI_TELEMETRY_DISABLED"] = "1";
process.env["DO_NOT_TRACK"] = "1";

/** Forma's rules, appended to the library prompt. They override the chat-oriented defaults. */
export const FORMA_RULES: string[] = [
  "This app runs with NO assistant and NO model at runtime. Never use @ToAssistant, and give every Button an explicit action (@Run, @Set or @Reset); a Button without an action would message an assistant that does not exist.",
  "Never use Mutation(): apps are read-only.",
  "Every business value shown (numbers, names, dates, amounts) must come from a Query result, through plucks or @-builtins. Never write data values as literals, and never invent mock data.",
  "Use ONLY the tools listed under Available Tools, with exactly their input names. Query defaults must be the empty shape shown under Default values, never sample rows.",
  "Amount fields marked format decimal are strings. Wrap them in @Round(..., 2) for KPIs and for PieChart, RadialChart and SingleStackedBarChart values (those draw strings as 0); Bar/Line/Area/HorizontalBar charts and Tables accept the plucked strings directly.",
  "Date inputs: bind a DatePicker(name, \"single\", null, $var) to a $variable that starts as a \"YYYY-MM-DD\" string inside the data's range.",
  "For master-detail, put a Button with @Set($selected, \"\" + row.id) in an action column via @Each, and/or bind a Select of the same ids to $selected; pass $selected to the detail Query.",
];

function versionOf(pkg: string): string {
  // Not require("<pkg>/package.json"): the packages' export maps do not expose it.
  try {
    const url = new URL(`../node_modules/${pkg}/package.json`, import.meta.url);
    return (JSON.parse(readFileSync(url, "utf8")) as { version: string }).version;
  } catch {
    return "unknown";
  }
}

export function openuiVersions(): Record<string, string> {
  return Object.fromEntries(
    ["@openuidev/lang-core", "@openuidev/react-lang", "@openuidev/react-ui"].map((p) => [p, versionOf(p)]),
  );
}

class UsageError extends Error {}

function parseArgs(argv: string[]): { command: string; flags: Map<string, string[]> } {
  const [command = "", ...rest] = argv;
  const flags = new Map<string, string[]>();
  let current: string | null = null;
  for (const arg of rest) {
    if (arg.startsWith("--")) {
      current = arg.slice(2);
      if (!flags.has(current)) flags.set(current, []);
    } else if (current) {
      flags.get(current)!.push(arg);
    } else {
      throw new UsageError(`unexpected argument ${arg}`);
    }
  }
  return { command, flags };
}

function one(flags: Map<string, string[]>, name: string, required = true): string | undefined {
  const v = flags.get(name);
  if (!v || v.length === 0) {
    if (required) throw new UsageError(`--${name} is required`);
    return undefined;
  }
  if (v.length > 1) throw new UsageError(`--${name} takes one value`);
  return v[0];
}

function readJson(path: string): unknown {
  try {
    return JSON.parse(readFileSync(path, "utf8")) as unknown;
  } catch (e) {
    throw new UsageError(`cannot read JSON ${path}: ${String(e)}`);
  }
}

export function loadContracts(paths: string[]): QueryContract[] {
  if (paths.length === 0) throw new UsageError("--contracts needs at least one file");
  const contracts = paths.map((p) => {
    const c = readJson(p);
    if (!isRecord(c) || typeof c["query_id"] !== "string" || !isRecord(c["input_schema"]) || !isRecord(c["output_schema"])) {
      throw new UsageError(`${p} is not a query contract`);
    }
    return c as unknown as QueryContract;
  });
  const ids = contracts.map((c) => c.query_id);
  const dup = ids.find((id, i) => ids.indexOf(id) !== i);
  if (dup) throw new UsageError(`duplicate query_id ${dup}`);
  return contracts;
}

/** A contract as an OpenUI ToolSpec: the tool name IS the query id. */
export function toToolSpec(c: QueryContract): ToolSpec {
  return {
    name: c.query_id,
    description: `${c.title}. ${c.description}`,
    inputSchema: c.input_schema as Record<string, unknown>,
    outputSchema: c.output_schema as Record<string, unknown>,
    annotations: { readOnlyHint: true },
  };
}

export function buildPrompt(contracts: QueryContract[], extraRules: string[] = []): { prompt: string; tools: ToolSpec[] } {
  const tools = contracts.map(toToolSpec);
  const prompt = generateSystemPrompt({
    library: formaLibrary.toSpec(),
    promptOptions: {
      ...openuiPromptOptions,
      tools,
      toolCalls: true,
      bindings: true,
      additionalRules: [...(openuiPromptOptions.additionalRules ?? []), ...FORMA_RULES, ...extraRules],
    },
  });
  return { prompt, tools };
}

function run(argv: string[]): number {
  const { command, flags } = parseArgs(argv);
  const contracts = () => loadContracts(flags.get("contracts") ?? []);
  // --allow code ...: downgrade these error codes to warnings (for deliberate probes only).
  const allowed = () => new Set(flags.get("allow") ?? []);
  const out = (doc: unknown) => process.stdout.write(`${JSON.stringify(doc, null, 2)}\n`);

  switch (command) {
    case "prompt": {
      const rulesPath = one(flags, "rules", false);
      const extra = rulesPath ? readJson(rulesPath) : [];
      if (!Array.isArray(extra) || !extra.every((r) => typeof r === "string")) throw new UsageError("--rules must be a JSON array of strings");
      const { prompt, tools } = buildPrompt(contracts(), extra);
      out({ ok: true, openui_versions: openuiVersions(), tools, chars: prompt.length, system_prompt: prompt });
      return 0;
    }
    case "validate": {
      const programPath = one(flags, "program")!;
      const report = checkProgram(readFileSync(programPath, "utf8"), formaLibrary, contracts(), allowed());
      out({ program: programPath, openui_versions: openuiVersions(), ...report });
      return report.ok ? 0 : 1;
    }
    case "bundle": {
      const programPath = one(flags, "program")!;
      const source = readFileSync(programPath, "utf8");
      const cs = contracts();
      const report = checkProgram(source, formaLibrary, cs, allowed());
      if (!report.ok) {
        out({ ...report, written: null });
        return 1;
      }
      const bundle: AppBundle = {
        format: "forma.bundle/spike-b",
        app_id: one(flags, "app-id")!,
        title: one(flags, "title")!,
        created_at: new Date().toISOString(),
        ui_source: source,
        queries: cs,
        openui_versions: openuiVersions(),
        validation: {
          ok: report.ok,
          warnings: report.warnings as unknown as JsonValue,
          unchecked: report.unchecked as unknown as JsonValue,
        },
      };
      const outPath = one(flags, "out")!;
      writeFileSync(outPath, `${JSON.stringify(bundle, null, 2)}\n`, "utf8");
      out({ ok: true, written: outPath, app_id: bundle.app_id, warnings: report.warnings, unchecked: report.unchecked });
      return 0;
    }
    default:
      throw new UsageError(`unknown command "${command}" (prompt | validate | bundle)`);
  }
}

try {
  process.exitCode = run(process.argv.slice(2));
} catch (e) {
  process.stdout.write(`${JSON.stringify({ ok: false, error: e instanceof UsageError ? e.message : String(e) }, null, 2)}\n`);
  process.exitCode = 2;
}
