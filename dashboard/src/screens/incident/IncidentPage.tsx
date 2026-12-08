import { useState } from "react";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { AlertDialog } from "../../components/ui/dialog";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { TextArea } from "../../components/ui/text-area";
import { TextField } from "../../components/ui/text-field";
import { incId, stateLabel, stateTone } from "../../format";
import { usePoll } from "../../usePoll";
import { cancelIncident, exportTimeline, loadIncident, markRecovered, type IncidentData } from "./api";
import "./incident.css";
import { CANCELLABLE, RECOVERABLE, STAGES, kTokens, stageIndex } from "./model";
import { TokenBudget } from "./token-budget";
import { AttemptsView, CommitView, EvidenceView, HypothesesView, TimelineView } from "./views";

const VIEWS = ["Evidence", "Commit", "Hypotheses", "Attempts", "Timeline"] as const;
type View = (typeof VIEWS)[number];
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

function StageTracker({ state, stage }: { state: string; stage: string | null }) {
  const at = stageIndex(state, stage);
  const done = Math.min(Math.max(at, 0), STAGES.length);
  return (
    <section className="inc-card" aria-label="Stages">
      <div className="inc-between"><strong>Stages</strong><span>{done}<span className="inc-dim">/{STAGES.length}</span></span></div>
      <div className="inc-bar" role="progressbar" aria-label="Stage progress" aria-valuemin={0} aria-valuemax={STAGES.length} aria-valuenow={done}><div style={{ width: `${(done / STAGES.length) * 100}%` }} /></div>
      <ol className="inc-stages">
        {STAGES.map((s, i) => {
          const st = i < at ? "done" : i === at ? "current" : "todo";
          return <li key={s} data-s={st} aria-current={st === "current" ? "step" : undefined}><span className="inc-dot" aria-hidden="true">{st === "done" ? "✓" : ""}</span>{s}</li>;
        })}
      </ol>
    </section>
  );
}

function Tokens({ measures }: { measures: IncidentData["measures"] }) {
  const used = measures?.model_calls?.tokens ?? 0;
  const cap = measures?.token_cap;
  const stages = Object.entries(measures?.model_calls?.by_stage ?? {});
  return (
    <section className="inc-card" aria-label="Tokens">
      <div className="inc-between">
        <strong>Tokens</strong>
        <span className="inc-dim">warns at 80% · pauses at the cap</span>
      </div>
      <div className="inc-row">
        <strong style={{ fontSize: 24 }}>{kTokens(used)}</strong><span className="inc-dim">used{cap ? ` of ${kTokens(cap)}` : ""}</span>
        {cap && used >= 0.8 * cap && <Badge tone="warning">{used >= cap ? "At the cap" : "80% of the cap"}</Badge>}
      </div>
      {cap ? <TokenBudget title="Incident total" runs={[{ id: "total", label: "Incident total", tokens: used }]} limit={cap} /> : null}
      {stages.length > 0 && (
        <ul className="inc-quiet" aria-label="Tokens by stage">
          {stages.map(([s, v]) => <li key={s}>{s}: {kTokens(v.tokens)}</li>)}
        </ul>
      )}
    </section>
  );
}

function Cancel({ id, onDone }: { id: number; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [person, setPerson] = useState("");
  const [reason, setReason] = useState("");
  const [keep, setKeep] = useState<"keep" | "delete">("keep");
  const [error, setError] = useState<string>();
  const confirm = async () => {
    if (!person.trim() || !reason.trim()) {
      setError("Your name and a reason are required");
      throw new Error("missing");
    }
    try {
      await cancelIncident(id, { person: person.trim(), reason: reason.trim(), keep_branch: keep === "keep" });
    } catch (e) {
      setError(msg(e));
      throw e;
    }
    setError(undefined);
    onDone();
  };
  return (
    <>
      <Button variant="destructive" size="lg" onClick={() => setOpen(true)}>Cancel incident</Button>
      <AlertDialog
        open={open}
        onOpenChange={setOpen}
        danger
        title="Cancel this incident?"
        description="Cancelling cannot be undone. All work stops, the Sandbox is thrown away, and the incident cannot be resumed."
        confirmLabel="Cancel incident"
        cancelLabel="Keep working"
        onConfirm={confirm}
      >
        <div className="form">
          <TextField label="Your name" value={person} onChange={(e) => setPerson(e.target.value)} />
          <TextArea label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          <SegmentedControl aria-label="Fix branch" value={keep} onChange={setKeep}
            options={[{ value: "keep", label: "Keep Fix branch" }, { value: "delete", label: "Delete Fix branch" }]} />
          {error && <p className="form-error" role="alert">{error}</p>}
        </div>
      </AlertDialog>
    </>
  );
}

function Recovered({ id, onDone }: { id: number; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [person, setPerson] = useState("");
  const [error, setError] = useState<string>();
  const confirm = async () => {
    if (!person.trim()) {
      setError("Your name is required");
      throw new Error("missing");
    }
    try {
      await markRecovered(id, person.trim());
    } catch (e) {
      setError(msg(e));
      throw e;
    }
    onDone();
  };
  return (
    <>
      <Button variant="secondary" size="lg" onClick={() => setOpen(true)}>Mark recovered</Button>
      <AlertDialog open={open} onOpenChange={setOpen} title="Mark this incident recovered?"
        description="The platform records who and when. It does not check recovery itself." confirmLabel="Mark recovered" onConfirm={confirm}>
        <div className="form">
          <TextField label="Your name" value={person} onChange={(e) => setPerson(e.target.value)} />
          {error && <p className="form-error" role="alert">{error}</p>}
        </div>
      </AlertDialog>
    </>
  );
}

function Page({ id, pollMs }: { id: number; pollMs?: number }) {
  const { data, error, refresh } = usePoll(() => loadIncident(id), pollMs);
  const [view, setView] = useState<View>("Attempts");
  const [exportError, setExportError] = useState<string>();

  if (!data) {
    return <div className="inc"><a href="#/">← Incidents</a>{error ? <p className="form-error" role="alert">Cannot load {incId(id)}: {error}</p> : <p className="inc-dim">Loading…</p>}</div>;
  }
  const { incident: i } = data;
  const prio = i.verified_priority ? `${i.verified_priority} · verified` : i.proposed_priority ? `${i.proposed_priority} · proposed` : "No Priority yet";

  const doExport = async () => {
    try {
      setExportError(undefined);
      const blob = new Blob([JSON.stringify(await exportTimeline(id), null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${incId(id)}-timeline.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setExportError(msg(e));
    }
  };

  return (
    <div className="inc">
      <a href="#/">← Incidents</a>
      {error && <p className="form-error" role="alert">Cannot reach the API: {error}</p>}
      <header className="inc-head">
        <div className="inc-row" style={{ flexDirection: "column", alignItems: "flex-start", gap: 6 }}>
          <div className="inc-row"><span className="inc-mono">{incId(id)}</span><Badge tone={stateTone(i.state)}>{stateLabel(i.state)}</Badge><Badge tone={i.verified_priority ? "danger" : "neutral"}>{prio}</Badge></div>
          <h1>{i.symptom}</h1>
          <p className="inc-meta">{i.service ?? i.affected_service ?? "unknown service"} · {i.environment ?? "production"} · raised {new Date(i.raised_at ?? i.created_at ?? i.detected_at ?? "").toLocaleString()}{i.source ? ` · source: ${i.source}` : ""}</p>
        </div>
        <div className="inc-row">
          {i.state === "AwaitingPriority" && <a href={`#/incidents/${id}/priority`}>Verify Priority</a>}
          {i.state === "AwaitingApproval" && <a href={`#/incidents/${id}/approval`}>Review Fix</a>}
          {RECOVERABLE(i.state) && <Recovered id={id} onDone={() => void refresh()} />}
          {CANCELLABLE(i.state) && <Cancel id={id} onDone={() => void refresh()} />}
        </div>
      </header>
      {i.paused_reason && <p className="inc-alert" role="status">Paused: {i.paused_reason}</p>}
      <div className="inc-cards">
        <StageTracker state={i.state} stage={i.current_stage} />
        <Tokens measures={data.measures} />
      </div>
      <SegmentedControl<View> kind="tabs" aria-label="Views" value={view} onChange={setView} options={VIEWS.map((v) => ({ value: v, label: v }))} />
      {view === "Evidence" && <EvidenceView evidence={data.evidence} />}
      {view === "Commit" && <CommitView deploys={data.deploys} evidence={data.evidence} />}
      {view === "Hypotheses" && <HypothesesView hypotheses={data.hypotheses} evidence={data.evidence} checkpoint={data.checkpoint} incident={i} />}
      {view === "Attempts" && <AttemptsView tests={data.tests} hypotheses={data.hypotheses} calls={data.calls} />}
      {view === "Timeline" && <TimelineView timeline={data.timeline} evidence={data.evidence} onExport={() => void doExport()} exportError={exportError} />}
    </div>
  );
}

/** S2. Mount as <IncidentPage id={n} />; the key resets the page when the id changes. */
export default function IncidentPage({ id, pollMs }: { id: number; pollMs?: number }) {
  return <Page key={id} id={id} pollMs={pollMs} />;
}
