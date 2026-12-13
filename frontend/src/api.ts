/** Small typed helpers for Forma's own API. Error bodies are `{error: {code, message}}`. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function readError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    return new ApiError(res.status, body.error?.code ?? "http_error", body.error?.message ?? `HTTP ${res.status}`);
  } catch {
    return new ApiError(res.status, "http_error", `HTTP ${res.status}`);
  }
}

export async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: { accept: "application/json" } });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

export async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

export interface Health {
  ok: boolean;
  runtime_only: boolean;
}

export interface AppSummary {
  app_id: string;
  title: string;
  description: string;
  created_at: string;
  dataset_id: string;
}

export type Stage = "planning" | "clarify" | "discovering" | "preparing" | "building" | "validating" | "done" | "failed";

export interface BuildEvent {
  at: string;
  stage: Stage;
  message: string;
  query_id: string | null;
  level: "info" | "ok" | "error";
}

export interface BuildResult {
  status: "draft" | "needs_clarification" | "failed";
  build_id: string;
  draft_id: string | null;
  clarifying_question: string | null;
  failure: string | null;
}

export interface Job {
  job_id: string;
  request: string;
  clarification: string | null;
  started_at: string;
  status: "running" | BuildResult["status"];
  events: BuildEvent[];
  result: BuildResult | null;
}

export interface InspectQuery {
  query_id: string;
  title: string;
  description: string;
  parameters: string[];
  defaults: Record<string, unknown>;
  limits: { max_rows: number; timeout_ms: number };
  assumptions: string[];
  ontology_question: string;
  ontology_answers: { question: string; coverage: number | null; certified_definitions: string[]; agreement: (number | null)[] }[];
  sql?: string;
  original_sql?: string;
}

export interface Inspection {
  app_id: string;
  title: string;
  original_request: string;
  assumptions: string[];
  build_id: string;
  clarification: string | null;
  sql_shown: boolean;
  queries: InspectQuery[];
}
