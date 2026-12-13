/**
 * The three hand-written screens: Library (`/`), Create (`?new`, builder mode only) and Run
 * (`?app=<id>`). Everything inside a running app is generated; these screens are generic.
 */
import { ThemeProvider } from "@openuidev/react-ui";
import { useEffect, useState } from "react";
import { getJson, type Health } from "./api";
import { assertBundle, type AppBundle } from "./runtime/bundle";
import { AppView } from "./screens/AppView";
import { Create } from "./screens/Create";
import { Library } from "./screens/Library";

function Run({ appId }: { appId: string }) {
  const [bundle, setBundle] = useState<AppBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getJson<unknown>(`/api/apps/${encodeURIComponent(appId)}/bundle`)
      .then((v) => setBundle(assertBundle(v)))
      .catch((e: unknown) => setError(String(e)));
  }, [appId]);
  if (error) return <p role="alert">{error}</p>;
  if (!bundle) return <p>Loading app…</p>;
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <header style={{ display: "flex", gap: 12, alignItems: "baseline" }}>
        <a href="?">← Apps</a>
        <h1 style={{ fontSize: 20, margin: 0 }}>{bundle.title}</h1>
        <code data-testid="app-id">{bundle.app_id}</code>
        <span data-testid="tool-names" style={{ fontSize: 12, color: "#555" }}>
          {bundle.queries.map((q) => q.query_id).join(", ")}
        </span>
      </header>
      <AppView bundle={bundle} />
    </div>
  );
}

export function App() {
  const params = new URLSearchParams(window.location.search);
  const appId = params.get("app");
  const wantsCreate = params.has("new");
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    getJson<Health>("/api/health").then(setHealth, () => setHealth({ ok: false, runtime_only: true }));
  }, []);
  const canCreate = health !== null && !health.runtime_only;

  return (
    <ThemeProvider>
      <div style={{ maxWidth: 1100, margin: "0 auto", padding: 24 }}>
        {appId ? (
          <Run appId={appId} />
        ) : wantsCreate ? (
          health === null ? <p>Loading…</p> : canCreate ? <Create /> : <p role="alert">Creating apps is not available in runtime mode.</p>
        ) : (
          <Library canCreate={canCreate} />
        )}
      </div>
    </ThemeProvider>
  );
}
