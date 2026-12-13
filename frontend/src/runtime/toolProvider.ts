/**
 * Builds the OpenUI `toolProvider` function map for one app from its bundle's query contracts.
 *
 * - One entry per contract, keyed by `query_id`. No tool name is written in this file.
 * - Each entry normalises the program's arguments to the contract's input schema, then POSTs
 *   `{params}` to `/api/apps/{app_id}/queries/{query_id}/run`. The server validates again and is
 *   the authority; this layer only bridges UI value types to the contract.
 * - Non-2xx responses throw, so the Renderer reports a query error rather than plucking fields
 *   out of an error body.
 */
import { emptyResult, isRecord, type AppBundle, type JsonSchema, type JsonValue, type QueryContract } from "./bundle";

export type ToolFn = (args: Record<string, unknown>) => Promise<unknown>;
export type ToolMap = Record<string, ToolFn>;

export interface ToolCallEvent {
  queryId: string;
  args: Record<string, unknown>;
  params?: Record<string, JsonValue>;
  outcome: "sent" | "ok" | "error" | "not-ready";
  status?: number;
  ms?: number;
  message?: string;
}

export interface ToolProviderOptions {
  /** Origin of the API. Empty means same origin (the Vite proxy in development). */
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  onCall?: (event: ToolCallEvent) => void;
}

/** A failed run: HTTP status plus the server's structured error, when it sent one. */
export class QueryRunError extends Error {
  readonly queryId: string;
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(queryId: string, status: number, code: string, message: string, details?: unknown) {
    super(`${code}: ${message}`);
    this.name = "QueryRunError";
    this.queryId = queryId;
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** The program referenced an argument the contract does not declare, or a value cannot be coerced. */
export class ParamError extends Error {
  constructor(queryId: string, message: string) {
    super(`${queryId}: ${message}`);
    this.name = "ParamError";
  }
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const INTEGER = /^-?\d+$/;

function pad(n: number, width = 2): string {
  return String(n).padStart(width, "0");
}

/** A calendar date as YYYY-MM-DD from the date's *local* parts (toISOString would shift the day). */
export function localIsoDate(d: Date): string {
  return `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function isMissing(value: unknown): boolean {
  return value === undefined || value === null || value === "";
}

/** Coerce one UI value to the JSON type a contract property declares. */
function coerce(queryId: string, key: string, schema: JsonSchema, value: unknown): JsonValue {
  const fail = (why: string): never => {
    throw new ParamError(queryId, `argument "${key}" ${why} (got ${JSON.stringify(value)})`);
  };
  switch (schema.type) {
    case "string":
      if (schema.format === "date") {
        if (value instanceof Date) return Number.isNaN(value.getTime()) ? fail("is an invalid date") : localIsoDate(value);
        if (typeof value === "string" && ISO_DATE.test(value)) return value;
        return fail("is not a YYYY-MM-DD date");
      }
      if (typeof value === "string") return value;
      if (typeof value === "number") return String(value);
      return fail("is not a string");
    case "integer":
      if (typeof value === "number" && Number.isInteger(value)) return value;
      if (typeof value === "string" && INTEGER.test(value.trim())) return Number.parseInt(value, 10);
      return fail("is not an integer");
    case "number":
      if (typeof value === "number" && Number.isFinite(value)) return value;
      if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
      return fail("is not a number");
    case "boolean":
      if (typeof value === "boolean") return value;
      if (value === "true" || value === "false") return value === "true";
      return fail("is not a boolean");
    default:
      return fail(`has an unsupported schema type ${String(schema.type)}`);
  }
}

export type PreparedParams =
  | { kind: "ready"; params: Record<string, JsonValue> }
  | { kind: "not-ready"; missing: string[] };

/**
 * Map the program's arguments onto the contract's inputs: reject undeclared keys, coerce declared
 * ones, and report "not ready" while a required input is unset (null, undefined or "").
 */
export function prepareParams(contract: QueryContract, args: Record<string, unknown>): PreparedParams {
  const props = contract.input_schema.properties ?? {};
  const required = new Set(contract.input_schema.required ?? []);
  const unknown = Object.keys(args).filter((k) => !(k in props));
  if (unknown.length > 0) {
    throw new ParamError(contract.query_id, `undeclared argument(s): ${unknown.join(", ")}`);
  }
  const params: Record<string, JsonValue> = {};
  const missing: string[] = [];
  for (const [key, schema] of Object.entries(props)) {
    const value = args[key];
    if (isMissing(value)) {
      if (required.has(key)) missing.push(key);
      continue;
    }
    params[key] = coerce(contract.query_id, key, schema, value);
  }
  return missing.length > 0 ? { kind: "not-ready", missing } : { kind: "ready", params };
}

async function readJson(res: Response): Promise<unknown> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

export function runUrl(baseUrl: string, appId: string, queryId: string): string {
  return `${baseUrl}/api/apps/${encodeURIComponent(appId)}/queries/${encodeURIComponent(queryId)}/run`;
}

/** The per-app function map for `<Renderer toolProvider={...}>`. Build once per bundle. */
export function buildToolProvider(
  bundle: Pick<AppBundle, "app_id" | "queries">,
  options: ToolProviderOptions = {},
): ToolMap {
  const baseUrl = options.baseUrl ?? "";
  const doFetch = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const emit = options.onCall ?? (() => {});
  // No prototype, so a program cannot reach "toString" or "constructor" as a tool.
  const map: ToolMap = Object.create(null) as ToolMap;

  for (const contract of bundle.queries) {
    const queryId = contract.query_id;
    const url = runUrl(baseUrl, bundle.app_id, queryId);
    map[queryId] = async (args) => {
      const prepared = prepareParams(contract, isRecord(args) ? args : {});
      if (prepared.kind === "not-ready") {
        emit({ queryId, args, outcome: "not-ready", message: `waiting for ${prepared.missing.join(", ")}` });
        return emptyResult(contract.output_schema);
      }
      const started = performance.now();
      emit({ queryId, args, params: prepared.params, outcome: "sent" });
      const res = await doFetch(url, {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify({ params: prepared.params }),
      });
      const body = await readJson(res);
      const ms = Math.round(performance.now() - started);
      if (!res.ok) {
        const err = isRecord(body) && isRecord(body["error"]) ? body["error"] : {};
        const code = typeof err["code"] === "string" ? err["code"] : `http_${res.status}`;
        const message = typeof err["message"] === "string" ? err["message"] : res.statusText;
        emit({ queryId, args, params: prepared.params, outcome: "error", status: res.status, ms, message });
        throw new QueryRunError(queryId, res.status, code, message, err["details"]);
      }
      emit({ queryId, args, params: prepared.params, outcome: "ok", status: res.status, ms });
      return body;
    };
  }
  return map;
}
