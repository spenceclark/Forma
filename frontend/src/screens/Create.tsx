/**
 * Create: request → coarse build progress (SSE) → clarifying question, failure, or a live preview
 * of the real generated app → Save or Discard. Save stays disabled until the preview has loaded
 * every query with no query or OpenUI errors.
 */
import { Button, Callout, Card, CardHeader, Steps, StepsItem, TextArea } from "@openuidev/react-ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { getJson, postJson, type BuildEvent, type Job, type Stage } from "../api";
import { assertBundle, type AppBundle } from "../runtime/bundle";
import { AppView, type RenderStatus } from "./AppView";

const STAGES: { stage: Stage; title: string }[] = [
  { stage: "planning", title: "Understanding the request" },
  { stage: "discovering", title: "Discovering data" },
  { stage: "preparing", title: "Preparing queries" },
  { stage: "building", title: "Building the interface" },
  { stage: "validating", title: "Validating" },
];

function stageDetails(events: BuildEvent[], stage: Stage): string {
  const mine = events.filter((e) => e.stage === stage);
  if (mine.length === 0) return "Waiting";
  const last = mine[mine.length - 1]!;
  return `${last.query_id ? `${last.query_id}: ` : ""}${last.message}`;
}

export function Create() {
  const [request, setRequest] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<AppBundle | null>(null);
  const [status, setStatus] = useState<RenderStatus>({ queryErrors: 0, openuiErrors: 0, allLoaded: false });
  const [saving, setSaving] = useState(false);
  const source = useRef<EventSource | null>(null);

  const follow = useCallback((started: Job) => {
    setJob(started);
    source.current?.close();
    const es = new EventSource(`/api/builds/${encodeURIComponent(started.job_id)}/events?after=${started.events.length}`);
    source.current = es;
    es.addEventListener("stage", (m) => {
      const event = JSON.parse((m as MessageEvent<string>).data) as BuildEvent;
      setJob((j) => (j ? { ...j, events: [...j.events, event] } : j));
    });
    es.addEventListener("end", () => {
      es.close();
      getJson<Job>(`/api/builds/${encodeURIComponent(started.job_id)}`).then(setJob, (e: unknown) => setError(String(e)));
    });
    es.onerror = () => {
      // The stream ended or dropped: re-read the job; the build itself keeps running server-side.
      es.close();
      getJson<Job>(`/api/builds/${encodeURIComponent(started.job_id)}`).then((j) => (j.status === "running" ? follow(j) : setJob(j)), (e: unknown) => setError(String(e)));
    };
  }, []);

  // A reload during a build re-attaches to it.
  useEffect(() => {
    getJson<Job | null>("/api/builds/current").then((j) => {
      if (j && j.status === "running") {
        setRequest(j.request);
        follow(j);
      }
    }, () => undefined);
    return () => source.current?.close();
  }, [follow]);

  // A finished draft build loads its bundle for the preview.
  useEffect(() => {
    const draftId = job?.result?.draft_id;
    if (job?.status !== "draft" || !draftId) return;
    getJson<unknown>(`/api/apps/${encodeURIComponent(draftId)}/bundle`).then((b) => setDraft(assertBundle(b)), (e: unknown) => setError(String(e)));
  }, [job?.status, job?.result?.draft_id]);

  const start = async (clarification: string | null) => {
    setError(null);
    setDraft(null);
    try {
      follow(await postJson<Job>("/api/builds", { request, clarification }));
    } catch (e) {
      setError(String(e));
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      const saved = await postJson<{ app_id: string }>(`/api/drafts/${encodeURIComponent(draft.app_id)}/save`, {});
      window.location.search = `?app=${encodeURIComponent(saved.app_id)}`;
    } catch (e) {
      setError(String(e));
      setSaving(false);
    }
  };

  const discard = async () => {
    if (!draft) return;
    await postJson(`/api/drafts/${encodeURIComponent(draft.app_id)}/discard`, {}).catch((e: unknown) => setError(String(e)));
    setDraft(null);
    setJob(null);
  };

  const running = job?.status === "running";
  const canSave = draft !== null && status.allLoaded && status.queryErrors === 0 && status.openuiErrors === 0 && !saving;
  const onStatus = useCallback((s: RenderStatus) => setStatus(s), []);

  return (
    <>
      <header className="forma-page-header">
        <a className="forma-eyebrow" href="?">
          ← Apps
        </a>
        <h1 className="forma-title">New app</h1>
        <p className="forma-subtitle">Describe an app in plain words. Forma plans it, checks every query against the data, builds the screen and shows you a live preview before anything is saved.</p>
      </header>
      <Card variant="card">
        <CardHeader title="Describe the app" subtitle="What should it show, and what should you be able to change? Data comes from the Wide World Importers dataset." />
        <TextArea data-testid="request" rows={5} value={request} disabled={running} onChange={(e) => setRequest(e.target.value)} placeholder="For example: a sales dashboard with a date range, the total, a monthly trend and a breakdown by stock group." />
        <div className="forma-actions">
          <Button variant="primary" data-testid="generate" disabled={running || request.trim().length < 10} onClick={() => void start(null)}>
            {running ? "Generating…" : "Generate"}
          </Button>
        </div>
      </Card>

      {error && <Callout variant="danger" title="Something went wrong" description={error} />}

      {job && (
        <Card variant="sunk" data-testid="progress">
          <Steps>
            {STAGES.map((s, i) => (
              <StepsItem key={s.stage} number={i + 1} title={s.title} details={stageDetails(job.events, s.stage)} />
            ))}
          </Steps>
        </Card>
      )}

      {job?.status === "needs_clarification" && job.result?.clarifying_question && (
        <Card variant="card" data-testid="clarify">
          <CardHeader title="One question first" subtitle={job.result.clarifying_question} />
          <TextArea rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <div className="forma-actions">
            <Button variant="primary" disabled={answer.trim().length === 0} onClick={() => void start(answer.trim())}>
              Answer and continue
            </Button>
          </div>
        </Card>
      )}

      {job?.status === "failed" && (
        <Callout data-testid="failure" variant="danger" title="The app could not be generated" description={job.result?.failure ?? "The build failed."} />
      )}

      {draft && (
        <section className="forma-preview" data-testid="preview">
          <div className="forma-preview-head">
            <div className="forma-preview-title">
              <span className="forma-eyebrow">Preview · not saved yet</span>
              <h2>{draft.title}</h2>
            </div>
            <Button variant="secondary" buttonType="destructive" onClick={() => void discard()} data-testid="discard">
              Discard
            </Button>
            <Button variant="primary" disabled={!canSave} onClick={() => void save()} data-testid="save">
              Save
            </Button>
          </div>
          {!canSave && !saving && (
            <p className="forma-muted">
              {status.queryErrors + status.openuiErrors > 0 ? "Save is disabled while the preview shows errors." : "Save is enabled once every query has loaded."}
            </p>
          )}
          <AppView bundle={draft} onStatus={onStatus} />
        </section>
      )}
    </>
  );
}
