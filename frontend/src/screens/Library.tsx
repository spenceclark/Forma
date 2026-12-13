import { Button, Card, CardHeader, Tag } from "@openuidev/react-ui";
import { useEffect, useState } from "react";
import { getJson, type AppSummary } from "../api";

export function Library({ canCreate }: { canCreate: boolean }) {
  const [apps, setApps] = useState<AppSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    getJson<AppSummary[]>("/api/apps")
      .then(setApps)
      .catch((e: unknown) => setError(String(e)));
  }, []);

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h1 style={{ fontSize: 22, margin: 0 }}>Apps</h1>
        {canCreate && (
          <Button variant="primary" onClick={() => (window.location.search = "?new")} data-testid="new-app">
            New app
          </Button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {apps === null && !error && <p>Loading apps…</p>}
      {apps?.length === 0 && <p>No saved apps yet.{canCreate ? " Start one with New app." : ""}</p>}
      <div data-testid="app-list" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))", gap: 12 }}>
        {apps?.map((a) => (
          <Card key={a.app_id} variant="card" data-app-id={a.app_id}>
            <CardHeader title={a.title} subtitle={a.description} />
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 8 }}>
              <Tag size="sm" text={a.dataset_id} />
              <Tag size="sm" text={new Date(a.created_at).toLocaleDateString()} />
              <span style={{ flex: 1 }} />
              <Button variant="secondary" size="small" onClick={() => (window.location.search = `?app=${encodeURIComponent(a.app_id)}`)}>
                Open
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
