/**
 * The three hand-written screens: Library (`/`), Create (`?new`, builder mode only) and Run
 * (`?app=<id>`), inside the shared Shell. Everything inside a running app is generated; these
 * screens are generic.
 */
import { ThemeProvider } from "@openuidev/react-ui";
import { useEffect, useState } from "react";
import { getJson, type AppSummary, type Health } from "./api";
import { assertBundle, type AppBundle } from "./runtime/bundle";
import { AppView } from "./screens/AppView";
import { Create } from "./screens/Create";
import { Library } from "./screens/Library";
import { Shell, useColorMode } from "./Shell";
import { darkTheme, lightTheme } from "./theme";

function Run({ appId }: { appId: string }) {
  const [bundle, setBundle] = useState<AppBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getJson<unknown>(`/api/apps/${encodeURIComponent(appId)}/bundle`)
      .then((v) => {
        const b = assertBundle(v);
        setBundle(b);
        document.title = `${b.title} · Forma`;
      })
      .catch((e: unknown) => setError(String(e)));
  }, [appId]);
  if (error) return <p role="alert">{error}</p>;
  if (!bundle) return <p className="forma-muted">Loading app…</p>;
  return (
    <>
      <header className="forma-page-header">
        <a className="forma-eyebrow" href="?">
          ← Apps
        </a>
        <h1 className="forma-title">{bundle.title}</h1>
        <div className="forma-meta">
          <code data-testid="app-id">{bundle.app_id}</code>
          <span data-testid="tool-names">{bundle.queries.map((q) => q.query_id).join(" · ")}</span>
        </div>
      </header>
      <AppView bundle={bundle} />
    </>
  );
}

export function App() {
  const params = new URLSearchParams(window.location.search);
  const appId = params.get("app");
  const wantsCreate = params.has("new");
  const [health, setHealth] = useState<Health | null>(null);
  const [apps, setApps] = useState<AppSummary[] | null>(null);
  const [appsError, setAppsError] = useState<string | null>(null);
  const { mode, setMode } = useColorMode();
  useEffect(() => {
    getJson<Health>("/api/health").then(setHealth, () => setHealth({ ok: false, runtime_only: true }));
    getJson<AppSummary[]>("/api/apps").then(setApps, (e: unknown) => setAppsError(String(e)));
  }, []);
  const canCreate = health !== null && !health.runtime_only;

  return (
    <ThemeProvider mode={mode} lightTheme={lightTheme} darkTheme={darkTheme}>
      <Shell apps={apps} currentApp={appId} onLibrary={!appId && !wantsCreate} canCreate={canCreate} mode={mode} onMode={setMode}>
        {appId ? (
          <Run appId={appId} />
        ) : wantsCreate ? (
          health === null ? (
            <p className="forma-muted">Loading…</p>
          ) : canCreate ? (
            <Create />
          ) : (
            <p role="alert">Creating apps is not available in runtime mode.</p>
          )
        ) : (
          <Library apps={apps} error={appsError} canCreate={canCreate} />
        )}
      </Shell>
    </ThemeProvider>
  );
}
