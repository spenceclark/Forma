import { Button, Tag } from "@openuidev/react-ui";
import type { AppSummary } from "../api";
import { hueStyle } from "../Shell";

function initials(title: string): string {
  const words = title.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  return (words[0]?.[0] ?? "?").toUpperCase() + (words[1]?.[0] ?? "").toUpperCase();
}

function shortDate(iso: string | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function Library({ apps, error, canCreate }: { apps: AppSummary[] | null; error: string | null; canCreate: boolean }) {
  return (
    <>
      <header className="forma-page-header">
        <h1 className="forma-title">Apps</h1>
        <p className="forma-subtitle">
          Saved, read-only apps. Each one runs a fixed set of checked queries; no model is called while you use it.
        </p>
      </header>
      {error && <p role="alert">{error}</p>}
      {apps === null && !error && <p className="forma-muted">Loading apps…</p>}
      {apps?.length === 0 && (
        <div className="forma-empty">
          No saved apps yet.{canCreate ? " Describe one with + New app, top right." : ""}
        </div>
      )}
      <div data-testid="app-list" className="forma-grid">
        {apps?.map((a) => {
          const created = shortDate(a.created_at);
          return (
            <article key={a.app_id} className="forma-card" data-app-id={a.app_id} style={hueStyle(a.app_id)}>
              <div className="forma-card-head">
                <div className="forma-tile" aria-hidden="true">
                  {initials(a.title)}
                </div>
                <h2>{a.title}</h2>
              </div>
              {a.description ? <p>{a.description}</p> : <span />}
              <div className="forma-card-foot">
                {a.dataset_id && <Tag size="sm" text={a.dataset_id} />}
                {created && <Tag size="sm" text={created} />}
                <span style={{ flex: 1 }} />
                <Button variant="primary" size="small" onClick={() => (window.location.search = `?app=${encodeURIComponent(a.app_id)}`)}>
                  Open
                </Button>
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}
