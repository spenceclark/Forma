/**
 * Shapes of a persisted app bundle and its query contracts. Shared by the browser runtime and the
 * build-time CLI (tools/openui-cli.ts). Nothing here names a specific query: every tool name and
 * schema comes from a bundle at runtime.
 */

export type JsonPrimitive = string | number | boolean | null;
export type JsonValue = JsonPrimitive | JsonValue[] | { [key: string]: JsonValue };

/** The subset of JSON Schema that query contracts use. */
export interface JsonSchema {
  type?: "object" | "array" | "string" | "integer" | "number" | "boolean";
  format?: "date" | "decimal" | string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  additionalProperties?: boolean;
}

export interface QueryContract {
  query_id: string;
  title: string;
  description: string;
  input_schema: JsonSchema;
  output_schema: JsonSchema;
  /** Spike-only: which canned data generator the stub uses (stands in for the SQL definition). */
  stub_fixture?: string;
}

export interface AppBundle {
  format: "forma.bundle/spike-b" | "forma.bundle/v1";
  app_id: string;
  title: string;
  created_at: string;
  ui_source: string;
  queries: QueryContract[];
  openui_versions: Record<string, string>;
  validation: Record<string, JsonValue>;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A minimal structural check of a bundle fetched from the API. */
export function assertBundle(value: unknown): AppBundle {
  if (!isRecord(value)) throw new Error("bundle is not an object");
  if (value["format"] !== "forma.bundle/spike-b" && value["format"] !== "forma.bundle/v1") throw new Error("unknown bundle format");
  if (typeof value["app_id"] !== "string") throw new Error("bundle has no app_id");
  if (typeof value["ui_source"] !== "string") throw new Error("bundle has no ui_source");
  const queries = value["queries"];
  if (!Array.isArray(queries)) throw new Error("bundle has no queries");
  for (const q of queries) {
    if (!isRecord(q) || typeof q["query_id"] !== "string" || !isRecord(q["input_schema"])) {
      throw new Error("bundle has a malformed query contract");
    }
  }
  return value as unknown as AppBundle;
}

/**
 * An empty result shaped like a contract's output: arrays empty, booleans false, the rest null.
 * Used as the Query default and for "not ready" calls (a required input is still unset).
 */
export function emptyResult(schema: JsonSchema): JsonValue {
  switch (schema.type) {
    case "object": {
      const out: Record<string, JsonValue> = {};
      for (const [key, prop] of Object.entries(schema.properties ?? {})) out[key] = emptyResult(prop);
      return out;
    }
    case "array":
      return [];
    case "boolean":
      return false;
    default:
      return null;
  }
}
