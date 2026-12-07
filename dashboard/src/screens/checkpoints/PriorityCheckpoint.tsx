import { useState } from "react";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { TextArea } from "../../components/ui/text-area";
import { TextField } from "../../components/ui/text-field";
import { incId } from "../../format";
import { usePoll } from "../../usePoll";
import { Ext } from "../incident/views";
import "../incident/incident.css";
import { loadCheckpoint, postCheckpoint1, type CheckpointData } from "./api";
import "./checkpoints.css";
import { body1, LEVELS, waitingSince, waitingText, type Choice1, type Level } from "./model";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const OUTCOME: Record<string, string> = {
  inconclusive: "The investigation was inconclusive: no Priority could be proposed.",
  model_output_unusable: "The model's output was unusable: no Priority could be proposed.",
};

// Everything shown here (symptom, findings, reasons, evidence) is untrusted text and renders as React text.
function Page({ id, pollMs }: { id: number; pollMs?: number }) {
  const { data, error, refresh } = usePoll<CheckpointData>(() => loadCheckpoint(id), pollMs);
  const [choice, setChoice] = useState<Choice1>("accept");
  const [level, setLevel] = useState<Level | null>(null);
  const [person, setPerson] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string>();

  if (!data) return <div className="ck">{error ? <p className="form-error" role="alert">Cannot reach the API: {error}</p> : <p className="inc-dim">Loading…</p>}</div>;
  const { incident, pending, evidence, timeline } = data;
  const name = incId(id);
  const waiting = pending?.checkpoint === 1;
  const proposed = pending?.proposed_priority ?? null;
  const inconclusive = waiting && !proposed;
  const effective: Choice1 = inconclusive && choice === "accept" ? "change" : choice;

  const submit = async () => {
    const r = body1(effective, person, level, note, proposed);
    if ("error" in r) return setErr(r.error);
    setErr(undefined);
    setBusy(true);
    try {
      const res = await postCheckpoint1(id, r.body);
      setDone(`Recorded: ${String(res.state ?? "done")}${res.verified_priority ? ` at ${String(res.verified_priority)}` : ""}.`);
      void refresh();
    } catch (e) {
      setErr(msg(e));
    } finally {
      setBusy(false);
    }
  };

  const options: { id: Choice1; label: string; hint: string; disabled?: boolean }[] = [
    { id: "accept", label: proposed ? `Accept ${proposed}` : "Accept", hint: proposed ? "Start reproducing and fixing" : "Not available: no Priority was proposed", disabled: !proposed },
    { id: "change", label: "Change the level", hint: "Pick P1, P2, P3 or P4, then start fixing" },
    { id: "noise", label: "Mark as noise", hint: "Not a real incident; stops here" },
    { id: "not_fixable", label: "Not fixable", hint: "For example an external service is down; stops here" },
  ];
  const label = effective === "change" ? `set ${level ?? "…"}` : effective === "accept" ? `accept ${proposed}` : effective === "noise" ? "noise" : "not fixable";

  return (
    <div className="ck">
      <a href={`#/incidents/${id}`}>← {name}</a>
      {error && <p className="form-error" role="alert">Cannot reach the API: {error}</p>}
      {done && <p className="inc-ok" role="status">{done}</p>}
      {!waiting ? (
        <p className="inc-text" role="status">{name} is not waiting at checkpoint 1{incident.state ? ` (${incident.state})` : ""}.{" "}
          {pending?.checkpoint === 2 && <a href={`#/incidents/${id}/approval`}>Review the Fix</a>}</p>
      ) : (
        <section className="inc-card" aria-label="Verify the Priority">
          <div className="inc-between">
            <div className="inc-row"><Badge tone="warning">Needs you</Badge><span className="inc-dim">Checkpoint 1</span></div>
            <span className="inc-dim">No Fix work starts until you decide</span>
          </div>
          <p className="inc-alert" role="status" data-testid="waiting">{waitingText(waitingSince(timeline, 1))}</p>
          <h1>{proposed ? `Is ${proposed} right for “${incident.symptom}”?` : `No Priority proposed for “${incident.symptom}”`}</h1>
          {proposed && pending?.priority ? (
            <>
              <p className="inc-text">{pending.priority.reason}</p>
              <div className="ck-kv">
                {pending.priority.inputs.map((i) => (
                  <div key={i.input} style={{ display: "contents" }}>
                    <span>{i.input}</span>
                    <span>{i.finding}{i.evidence.length > 0 && <> · {i.evidence.map((e, k) => (
                      <span key={e}>{k > 0 && ", "}<Ext href={evidence.find((x) => x.id === e)?.link}>{`evidence ${e}`}</Ext></span>
                    ))}</>}</span>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="inc-alert" data-tone="danger" data-testid="inconclusive">
              <p style={{ margin: 0 }}>{OUTCOME[pending?.outcome ?? ""] ?? `No Priority was proposed (${pending?.outcome ?? "unknown outcome"}).`}</p>
              {pending?.summary && <p style={{ margin: "6px 0 0" }}>{pending.summary}</p>}
              <p style={{ margin: "6px 0 0" }}><strong>Missing evidence:</strong> {pending?.missing?.length ? pending.missing.join("; ") : "none listed"}</p>
              <p style={{ margin: "6px 0 0" }}><strong>What would settle it:</strong> {pending?.needed?.length ? pending.needed.join("; ") : "none listed"}</p>
            </div>
          )}
          <div role="radiogroup" aria-label="Your decision" className="ck-fields" style={{ gap: 2 }}>
            {options.map((o, n) => (
              <button key={o.id} type="button" role="radio" className="ck-opt" aria-checked={effective === o.id} disabled={o.disabled} onClick={() => setChoice(o.id)}>
                <span className="ck-n">{n + 1}</span>
                <span style={{ display: "flex", flexDirection: "column" }}><span>{o.label}</span><span className="inc-dim">{o.hint}</span></span>
              </button>
            ))}
          </div>
          {effective === "change" && (
            <div role="radiogroup" aria-label="Choose level" className="ck-actions">
              {LEVELS.map((l) => (
                <Button key={l} role="radio" aria-checked={level === l} variant={level === l ? "primary" : "secondary"} onClick={() => setLevel(l)}>{l}</Button>
              ))}
            </div>
          )}
          <div className="ck-fields">
            <TextField label="Your name" value={person} onChange={(e) => setPerson(e.target.value)} />
            <TextArea label="Note for the record" optional value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {err && <p className="form-error" role="alert">{err}</p>}
          <div className="ck-actions">
            <span className="inc-dim" style={{ marginRight: "auto" }}>Recorded in the timeline with your name and time</span>
            <Button loading={busy} onClick={() => void submit()}>{`Confirm: ${label}`}</Button>
          </div>
        </section>
      )}
    </div>
  );
}

/** S3. Mount as <PriorityCheckpoint id={n} />; the key resets the form when the id changes. */
export default function PriorityCheckpoint({ id, pollMs }: { id: number; pollMs?: number }) {
  return <Page key={id} id={id} pollMs={pollMs} />;
}
