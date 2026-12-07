import { useRef, useState } from "react";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { TextArea } from "../../components/ui/text-area";
import { TextField } from "../../components/ui/text-field";
import { incId } from "../../format";
import { usePoll } from "../../usePoll";
import type { Evidence } from "../incident/api";
import { Ext, DiffView } from "../incident/views";
import "../incident/incident.css";
import { ApprovalCard, type ApprovalStatus } from "./approval-card";
import { CkError, loadCheckpoint, postCheckpoint2, type CheckpointData, type Gates } from "./api";
import "./checkpoints.css";
import { body2, waitingSince, waitingText } from "./model";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const GATE_NAMES: Record<string, string> = { repro_flips: "Failing test now passes", existing_suite: "Existing tests pass", build: "Build and import check" };

function Gate({ name, g }: { name: string; g: { passed: boolean; output?: string } }) {
  return (
    <li>
      <div className="inc-row"><Badge tone={g.passed ? "success" : "danger"}>{g.passed ? "passed" : "failed"}</Badge><span>{GATE_NAMES[name] ?? name}</span></div>
      {g.output && <details className="inc-details"><summary>output</summary><pre className="inc-pre">{g.output}</pre></details>}
    </li>
  );
}

// Everything shown here (diffs, logs, model text, symptom) is untrusted and renders as React text. Links go through Ext (safeUrl).
function Page({ id, pollMs }: { id: number; pollMs?: number }) {
  const { data, error, refresh } = usePoll<CheckpointData>(() => loadCheckpoint(id), pollMs);
  const [person, setPerson] = useState("");
  const [reason, setReason] = useState("");
  const [keep, setKeep] = useState(true);
  const [status, setStatus] = useState<ApprovalStatus>("pending");
  const [err, setErr] = useState<string>();
  const [conflict, setConflict] = useState<string>();
  const [done, setDone] = useState<string>();
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);

  if (!data) return <div className="ck">{error ? <p className="form-error" role="alert">Cannot reach the API: {error}</p> : <p className="inc-dim">Loading…</p>}</div>;
  const { incident, pending, evidence, hypotheses, tests, timeline } = data;
  const name = incId(id);
  const waiting = pending?.checkpoint === 2;
  const commit = pending?.tested_commit ?? null;
  const voidWhy = waiting ? (pending?.void ?? (commit ? null : "there is no tested commit")) : null;

  const hyp = hypotheses.find((h) => h.id === pending?.hypothesis_id);
  const test = tests.find((t) => t.branch === pending?.branch) ?? tests.find((t) => t.hypothesis_id === pending?.hypothesis_id);
  const attempt = test?.attempts.find((a) => a.commit_sha === commit);
  const diff = attempt?.diff ?? pending?.diff ?? null;
  const gates: Gates = attempt?.gate_results ?? pending?.gates ?? {};
  const ids = Array.isArray(pending?.evidence) ? (pending!.evidence as unknown[]).filter((x): x is number => typeof x === "number") : hyp?.supporting ?? [];
  const cited = ids.map((e) => evidence.find((x) => x.id === e)).filter((e): e is Evidence => !!e);

  const run = async (choice: "approve" | "reject" | "request_changes"): Promise<boolean> => {
    if (sending.current) return false;
    if (choice === "approve" && voidWhy) {
      setErr(`Approval is void: ${voidWhy}. It cannot be approved.`);
      return false;
    }
    const r = body2(choice, { person, commit, reason, keep });
    if ("error" in r) return (setErr(r.error), false);
    sending.current = true;
    setBusy(true);
    setErr(undefined);
    setConflict(undefined);
    try {
      const res = await postCheckpoint2(id, r.body);
      setDone(choice === "approve" ? `Fix approved: ${String(res.branch ?? pending?.branch ?? "")} at ${String(res.commit ?? commit)}. Merging and deploying are yours; the platform does not do them.`
        : choice === "reject" ? `Fix rejected. ${keep ? "The Fix branch was kept." : res.release_error ? "The Fix branch may not have been deleted (see below); delete the pushed branch on GitHub yourself." : "The platform's local copy of the Fix branch was deleted; delete the pushed branch on GitHub yourself."}`
        : "Changes requested: the platform is reworking the Fix.");
      if (res.release_error) setErr(`The decision was recorded, but cleanup failed: ${String(res.release_error)}`);
      if (choice !== "request_changes") setStatus(choice === "approve" ? "approved" : "denied");
      void refresh();
      return true;
    } catch (e) {
      if (e instanceof CkError && e.status === 409) {
        const cur = e.body.current_commit;
        // Only a different commit with no void reason is "a newer commit"; a void (new deploy, stale tip) shows the server's reason.
        setConflict(!e.body.void && cur && cur !== commit ? cur : undefined);
        void refresh(); // the card now shows the current commit; the engineer must approve again by hand (AC-11)
      }
      setErr(msg(e) + (e instanceof CkError && e.body.void && !msg(e).includes(e.body.void) ? ` (${e.body.void})` : ""));
      return false;
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  return (
    <div className="ck">
      <a href={`#/incidents/${id}`}>← {name}</a>
      {error && <p className="form-error" role="alert">Cannot reach the API: {error}</p>}
      {done && <p className="inc-ok" role="status">{done}</p>}
      {!waiting ? (
        <>
          <p className="inc-text" role="status">{name} is not waiting at checkpoint 2 ({incident.state}).{" "}
            {pending?.checkpoint === 1 && <a href={`#/incidents/${id}/priority`}>Verify the Priority</a>}</p>
        </>
      ) : (
        <>
          <p className="inc-alert" role="status" data-testid="waiting">{waitingText(waitingSince(timeline, 2))}. Nothing is approved or denied automatically.</p>
          {voidWhy && <p className="inc-alert" data-tone="danger" role="alert" data-testid="void">Approval is void: {voidWhy}. Approving is blocked.</p>}
          <div onKeyDownCapture={(e) => { if (e.key === "Escape" || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) e.preventDefault(); }}>
          <ApprovalCard
            shortcuts={false}
            title={`Approve the Fix for ${name}`}
            description={<>{incident.symptom} · <span className="inc-mono">{pending?.branch ?? "no branch"}</span></>}
            details={[
              { label: "Commit", value: <span className="inc-mono" data-testid="commit">{commit ?? "none"}</span> },
              { label: "Branch", value: <span className="inc-mono">{pending?.branch ?? "none"}</span> },
            ]}
            status={status}
            allowAlways={false}
            approveLabel="Approve this commit"
            denyLabel="Reject"
            onApprove={async () => { if (!(await run("approve"))) throw new Error("not approved"); }}
            onDeny={() => void run("reject")}
          >
            <div className="ck-fields">
              <TextField label="Your name" value={person} onChange={(e) => setPerson(e.target.value)} />
              <TextArea label="Reason (to reject) or comment (to request changes)" value={reason} onChange={(e) => setReason(e.target.value)} />
              <fieldset style={{ border: 0, margin: 0, padding: 0 }} className="inc-row">
                <legend className="inc-dim">Fix branch if you reject</legend>
                <label><input type="radio" name="keep" checked={keep} onChange={() => setKeep(true)} /> Keep</label>
                <label><input type="radio" name="keep" checked={!keep} onChange={() => setKeep(false)} /> Delete</label>
              </fieldset>
              <p className="inc-dim">Deleting only removes the platform's local copy. You delete the pushed branch on GitHub yourself.</p>
              <div className="ck-actions"><Button variant="secondary" loading={busy} onClick={() => void run("request_changes")}>Request changes</Button></div>
              {conflict && <p className="inc-alert" data-tone="danger" role="alert" data-testid="conflict">The platform has a newer commit: <span className="inc-mono">{conflict}</span>. The card now shows it; review it, then approve again.</p>}
              {err && <p className="form-error" role="alert">{err}</p>}
            </div>
          </ApprovalCard>
          </div>

          <section className="inc-card" aria-label="Trace">
            <h2>Trace: evidence → cause → change → tests</h2>
            <ol className="inc-tl">
              <li><strong>Evidence</strong>{cited.length ? cited.map((e) => <span key={e.id}><Ext href={e.link}>{`evidence ${e.id}`}</Ext> ({e.source})</span>) : <span className="inc-dim">none cited</span>}</li>
              <li><strong>Cause</strong><span>{hyp?.statement ?? pending?.statement ?? "unknown"}</span></li>
              <li><strong>Change</strong><span>{pending?.summary ?? "no summary"}</span></li>
              <li><strong>Tests</strong><span>{gates.passed ? "all three gates passed" : "gates did not all pass"}</span></li>
            </ol>
          </section>
          <section className="inc-card" aria-label="Diff">
            <h2>Diff</h2>
            {diff ? <DiffView text={diff} /> : <p className="inc-dim">No diff recorded.</p>}
          </section>
          <section className="inc-card" aria-label="Gates">
            <h2>Gate results</h2>
            <ul className="inc-tl">{Object.entries(gates.gates ?? {}).map(([k, g]) => <Gate key={k} name={k} g={g} />)}</ul>
            {gates.tamper && gates.tamper.length > 0 && <p className="inc-bad">Tamper flagged: {gates.tamper.join(", ")}</p>}
          </section>
          <section className="inc-card" aria-label="Reproduction steps">
            <h2>Reproduction steps</h2>
            {pending?.reproduce ? <pre className="inc-pre">{pending.reproduce}</pre> : <p className="inc-dim">None recorded.</p>}
          </section>
        </>
      )}
    </div>
  );
}

/** S4. Mount as <ApprovalCheckpoint id={n} />; the key resets the form when the id changes. */
export default function ApprovalCheckpoint({ id, pollMs }: { id: number; pollMs?: number }) {
  return <Page key={id} id={id} pollMs={pollMs} />;
}
