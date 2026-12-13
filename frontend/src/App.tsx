import { Renderer, useRendererQuery, type OpenUIError } from "@openuidev/react-lang";
import { ThemeProvider } from "@openuidev/react-ui";
import { openuiLibrary } from "@openuidev/react-ui/genui-lib";
import { formaLibrary } from "./runtime/library";

// ?library=upstream renders with the unmodified upstream library, to reproduce the DatePicker issue.
const library = new URLSearchParams(window.location.search).get("library") === "upstream" ? openuiLibrary : formaLibrary;
import { useEffect, useMemo, useState } from "react";
import { assertBundle, type AppBundle } from "./runtime/bundle";
import { buildToolProvider, type ToolCallEvent } from "./runtime/toolProvider";

interface AppSummary {
  app_id: string;
  title: string;
}

type Load<T> = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; value: T };

async function getJson(url: string): Promise<unknown> {
  const res = await fetch(url, { headers: { accept: "application/json" } });
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

function AppList() {
  const [apps, setApps] = useState<Load<AppSummary[]>>({ state: "loading" });
  useEffect(() => {
    getJson("/api/apps")
      .then((v) => setApps({ state: "ready", value: v as AppSummary[] }))
      .catch((e: unknown) => setApps({ state: "error", message: String(e) }));
  }, []);
  if (apps.state === "loading") return <p>Loading apps…</p>;
  if (apps.state === "error") return <p role="alert">{apps.message}</p>;
  return (
    <ul data-testid="app-list">
      {apps.value.map((a) => (
        <li key={a.app_id}>
          <a href={`?app=${encodeURIComponent(a.app_id)}`}>{a.title}</a> <code>{a.app_id}</code>
        </li>
      ))}
    </ul>
  );
}

/**
 * Query errors. The default Renderer keeps showing the last good (or default) values when a query
 * fails, with no visible sign; Renderer.Content instead hides the whole program, controls included,
 * so the user cannot fix the input that caused it. We keep the program visible but mark it stale.
 */
function QueryErrorBanner() {
  const { errors } = useRendererQuery();
  return (
    <Renderer.QueryError>
      <div role="alert" data-testid="query-error" style={{ border: "1px solid #c0392b", padding: 8, margin: "8px 0", borderRadius: 6 }}>
        <strong>Data could not be loaded; values below are out of date.</strong>
        <ul style={{ margin: "4px 0" }}>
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
    <div data-stale={errors.length > 0 ? "true" : "false"} style={{ opacity: errors.length > 0 ? 0.5 : 1 }}>
      <Renderer.DefaultContent />
    </div>
  );
}

function AppRun({ bundle }: { bundle: AppBundle }) {
  const [errors, setErrors] = useState<OpenUIError[]>([]);
  const [calls, setCalls] = useState<ToolCallEvent[]>([]);
  // One function map per bundle: tool names and schemas come from the bundle, not from code.
  const toolProvider = useMemo(
    () => buildToolProvider(bundle, { onCall: (e) => setCalls((prev) => [...prev.slice(-49), e]) }),
    [bundle],
  );
  return (
    <>
      <header style={{ display: "flex", gap: 12, alignItems: "baseline" }}>
        <h1 style={{ fontSize: 20, margin: 0 }}>{bundle.title}</h1>
        <code data-testid="app-id">{bundle.app_id}</code>
        <span data-testid="tool-names">{bundle.queries.map((q) => q.query_id).join(", ")}</span>
      </header>
      <main data-testid="openui-root">
        <Renderer.Root response={bundle.ui_source} library={library} toolProvider={toolProvider} onError={setErrors}>
          <QueryErrorBanner />
          <ProgramContent />
        </Renderer.Root>
      </main>
      <aside style={{ fontSize: 12, marginTop: 24 }}>
        <details open={errors.length > 0}>
          <summary>OpenUI errors ({errors.length})</summary>
          <pre data-testid="openui-errors">{JSON.stringify(errors, null, 2)}</pre>
        </details>
        <details>
          <summary>Tool calls ({calls.length})</summary>
          <pre data-testid="tool-calls">
            {calls.map((c) => `${c.outcome} ${c.queryId} ${JSON.stringify(c.params ?? c.args)} ${c.status ?? ""} ${c.ms ?? ""}ms ${c.message ?? ""}`).join("\n")}
          </pre>
        </details>
      </aside>
    </>
  );
}

export function App() {
  const appId = new URLSearchParams(window.location.search).get("app");
  const [bundle, setBundle] = useState<Load<AppBundle>>({ state: "loading" });
  useEffect(() => {
    if (!appId) return;
    getJson(`/api/apps/${encodeURIComponent(appId)}/bundle`)
      .then((v) => setBundle({ state: "ready", value: assertBundle(v) }))
      .catch((e: unknown) => setBundle({ state: "error", message: String(e) }));
  }, [appId]);

  return (
    <ThemeProvider>
      <div style={{ maxWidth: 1100, margin: "0 auto", padding: 24 }}>
        {!appId ? (
          <AppList />
        ) : bundle.state === "loading" ? (
          <p>Loading bundle…</p>
        ) : bundle.state === "error" ? (
          <p role="alert">{bundle.message}</p>
        ) : (
          <AppRun bundle={bundle.value} />
        )}
      </div>
    </ThemeProvider>
  );
}
