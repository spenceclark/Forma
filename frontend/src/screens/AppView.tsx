/**
 * The generic renderer for one bundle: the generated program, its per-app tool provider and
 * a read-only inspection drawer. Used by the Run screen and by the preview in Create.
 */
import { Renderer, useRendererQuery, type OpenUIError } from "@openuidev/react-lang";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger, CodeBlock, Tag } from "@openuidev/react-ui";
import { useEffect, useMemo, useState } from "react";
import { getJson, type Inspection } from "../api";
import type { AppBundle } from "../runtime/bundle";
import { formaLibrary, openuiUpstreamLibrary } from "../runtime/library";
import { buildToolProvider, type ToolCallEvent } from "../runtime/toolProvider";

// ?library=upstream renders with the unmodified upstream library, to reproduce the DatePicker issue.
const library = new URLSearchParams(window.location.search).get("library") === "upstream" ? openuiUpstreamLibrary : formaLibrary;

/** What the preview needs to know before Save is allowed. */
export interface RenderStatus {
  queryErrors: number;
  openuiErrors: number;
  /** Every query in the bundle has returned at least once. */
  allLoaded: boolean;
}

/**
 * Query errors. The default Renderer keeps showing the last good (or default) values when a query
 * fails, with no visible sign; Renderer.Content instead hides the whole program, controls included,
 * so the user cannot fix the input that caused it. We keep the program visible but mark it stale.
 */
function QueryErrorBanner({ onCount }: { onCount: (n: number) => void }) {
  const { errors } = useRendererQuery();
  useEffect(() => onCount(errors.length), [errors.length, onCount]);
  return (
    <Renderer.QueryError>
      <div role="alert" data-testid="query-error" className="forma-alert">
        <strong>Data could not be loaded; values below are out of date.</strong>
        <ul>
          {errors.map((e, i) => (
            <li key={i}>{e.message}</li>
          ))}
        </ul>
        <Renderer.Retry>Retry</Renderer.Retry>
      </div>
    </Renderer.QueryError>
  );
}

function ProgramContent() {
  const { errors } = useRendererQuery();
  return (
    <div className="forma-stale" data-stale={errors.length > 0 ? "true" : "false"}>
      <Renderer.DefaultContent />
    </div>
  );
}

function InspectDrawer({ appId }: { appId: string }) {
  const [data, setData] = useState<Inspection | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getJson<Inspection>(`/api/apps/${encodeURIComponent(appId)}/inspect`)
      .then(setData)
      .catch((e: unknown) => setError(String(e)));
  }, [appId]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p>Loading…</p>;
  return (
    <div data-testid="inspect" className="forma-inspect">
      <div>
        <h3>Request</h3>
        <p>{data.original_request || "(not recorded)"}</p>
        {data.clarification && (
          <p>
            <strong>Clarification (user):</strong> {data.clarification}
          </p>
        )}
      </div>
      {data.assumptions.length > 0 && (
        <div>
          <h3>Assumptions</h3>
          <ul>
            {data.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      {data.queries.map((q) => (
        <div key={q.query_id} className="forma-query">
          <div className="forma-query-head">
            <code>{q.query_id}</code>
            <Tag size="sm" text={`inputs: ${q.parameters.join(", ") || "none"}`} />
            <Tag size="sm" text={`≤ ${q.limits.max_rows} rows, ${q.limits.timeout_ms} ms`} />
          </div>
          <p>{q.description}</p>
          <p>
            <strong>Asked the ontology:</strong> {q.ontology_question}
          </p>
          {q.ontology_answers.map((a, i) => (
            <p key={i} className="forma-muted">
              coverage {a.coverage ?? "?"} · certified definitions: {a.certified_definitions.join(", ") || "none"} · agreement{" "}
              {a.agreement.map((n) => (n === null ? "–" : n)).join("/") || "not recorded"}
            </p>
          ))}
          {q.assumptions.length > 0 && (
            <ul>
              {q.assumptions.map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          )}
          {q.sql ? <CodeBlock language="sql" codeString={q.sql} /> : <p className="forma-muted">SQL is not sent to the browser in runtime mode.</p>}
        </div>
      ))}
    </div>
  );
}

export function AppView({ bundle, onStatus }: { bundle: AppBundle; onStatus?: (s: RenderStatus) => void }) {
  const [errors, setErrors] = useState<OpenUIError[]>([]);
  const [calls, setCalls] = useState<ToolCallEvent[]>([]);
  const [queryErrors, setQueryErrors] = useState(0);
  // One function map per bundle: tool names and schemas come from the bundle, not from code.
  const toolProvider = useMemo(
    () => buildToolProvider(bundle, { onCall: (e) => setCalls((prev) => [...prev.slice(-49), e]) }),
    [bundle],
  );
  const loaded = useMemo(() => new Set(calls.filter((c) => c.outcome === "ok").map((c) => c.queryId)), [calls]);
  const allLoaded = bundle.queries.every((q) => loaded.has(q.query_id));
  useEffect(() => onStatus?.({ queryErrors, openuiErrors: errors.length, allLoaded }), [queryErrors, errors.length, allLoaded, onStatus]);

  return (
    <>
      <div data-testid="openui-root" className="forma-surface">
        <Renderer.Root response={bundle.ui_source} library={library} toolProvider={toolProvider} onError={setErrors}>
          <QueryErrorBanner onCount={setQueryErrors} />
          <ProgramContent />
        </Renderer.Root>
      </div>
      <aside className="forma-aside">
        <Accordion type="multiple" variant="sunk">
          <AccordionItem value="inspect">
            <AccordionTrigger text="How this app was built (read-only)" />
            <AccordionContent>
              <InspectDrawer appId={bundle.app_id} />
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="diagnostics">
            <AccordionTrigger text={`Diagnostics: ${errors.length} OpenUI errors, ${calls.length} query calls`} />
            <AccordionContent>
              <pre data-testid="openui-errors" className="forma-log">
                {JSON.stringify(errors, null, 2)}
              </pre>
              <pre data-testid="tool-calls" className="forma-log">
                {calls.map((c) => `${c.outcome} ${c.queryId} ${JSON.stringify(c.params ?? c.args)} ${c.status ?? ""} ${c.ms ?? ""}ms ${c.message ?? ""}`).join("\n")}
              </pre>
            </AccordionContent>
          </AccordionItem>
        </Accordion>
      </aside>
    </>
  );
}
