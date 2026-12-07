import { Badge, type BadgeTone } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import type { Attempt, Evidence, HypTest, Hypothesis, IncidentData, ModelCall, TimelineEntry } from "./api";
import { CodeBlock } from "./code-block";
import { clock, duration, isSha, kTokens, linkOf, parseDeploys, parseDiff, safeUrl, short } from "./model";

// Everything below renders untrusted text (diffs, logs, model output) as React text. No raw HTML anywhere.

export function Ext({ href, children }: { href: unknown; children: React.ReactNode }) {
  const u = safeUrl(href);
  return u ? <a href={u} target="_blank" rel="noreferrer noopener">{children}</a> : <>{children}</>;
}

function Refs({ ids, evidence }: { ids: number[]; evidence: Evidence[] }) {
  if (!ids.length) return <>none</>;
  return <>{ids.map((id, i) => (
    <span key={id}>{i > 0 && ", "}<Ext href={evidence.find((e) => e.id === id)?.link}>{`evidence ${id}`}</Ext></span>
  ))}</>;
}

export function DiffView({ text }: { text: string }) {
  return (
    <pre className="inc-pre" aria-label="diff">
      {text.split("\n").map((l, i) => (
        <span key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : "ctx"}>{l || " "}</span>
      ))}
    </pre>
  );
}

const Empty = ({ children }: { children: React.ReactNode }) => <p className="inc-dim">{children}</p>;

export function EvidenceView({ evidence }: Pick<IncidentData, "evidence">) {
  const missing = evidence.filter((e) => e.missing);
  const items = evidence.filter((e) => !e.missing);
  return (
    <section className="inc-card" aria-label="Evidence">
      <div className="inc-between">
        <h2>Evidence <span className="inc-dim">{items.length}</span></h2>
        <span className="inc-dim">masked before storing</span>
      </div>
      {missing.map((e) => <p key={e.id} className="inc-alert">Missing: {e.source}{e.missing_reason ? ` (${e.missing_reason})` : ""}</p>)}
      {items.length === 0 && <Empty>No evidence yet.</Empty>}
      {items.map((e) => (
        <div key={e.id} className="inc-in">
          <div className="inc-between"><strong>{e.source}</strong><span className="inc-dim">{clock(e.queried_at)}</span><Ext href={e.link}>Open in source</Ext></div>
          {e.query && <span className="inc-mono inc-dim">{e.query}</span>}
          <CodeBlock code={e.body ?? ""} wrap maxHeight={260} filename={e.source} />
        </div>
      ))}
    </section>
  );
}

export function CommitView({ deploys, evidence }: Pick<IncidentData, "deploys" | "evidence">) {
  const list = parseDeploys(deploys[0]?.body ?? null);
  const gd = evidence.find((e) => e.source === "github_diff");
  const diff = parseDiff(gd?.body ?? null);
  // Mark by position, as the platform's derive_shas does: the newest deploy is Failing, the first later live or
  // deactivated deploy with a commit is Last good, even when both share a sha (a config-only regression).
  const goodIdx = list.findIndex((d, i) => i > 0 && ["live", "deactivated"].includes(d.status) && d.sha);
  const failing = diff.head ?? list[0]?.sha;
  const good = diff.base ?? list[goodIdx]?.sha;
  const repo = /^(https:\/\/github\.com\/[^/]+\/[^/]+)\/compare\//.exec(gd?.link ?? "")?.[1];
  const add = diff.files.reduce((n, f) => n + (f.additions ?? 0), 0);
  const del = diff.files.reduce((n, f) => n + (f.deletions ?? 0), 0);
  return (
    <section className="inc-cards" aria-label="Commit">
      <div className="inc-card" style={{ flex: "1 1 360px" }}>
        <strong>Render deploys</strong>
        {list.length === 0 && <Empty>No deploys recorded.</Empty>}
        {list.map((d, i) => {
          const tag = i === 0 ? "Failing" : i === goodIdx ? "Last good" : "Older";
          return (
            <div key={d.id} className="inc-row" data-testid={`deploy-${d.id}`}>
              <span>{d.msg}</span><span className="inc-chip">{short(d.sha)}</span>
              <Badge tone={tag === "Failing" ? "danger" : tag === "Last good" ? "success" : "neutral"}>{tag}</Badge>
              <span className="inc-dim">{d.created ? clock(d.created) : ""}</span>
              {deploys[0]?.link && <Ext href={deploys[0].link}>Render</Ext>}
              {repo && isSha(d.sha) && <Ext href={`${repo}/commit/${d.sha}`}>Commit</Ext>}
            </div>
          );
        })}
      </div>
      <div className="inc-card" style={{ flex: "2 1 520px" }}>
        <div className="inc-between">
          <div><strong>Last good → failing</strong><div className="inc-mono inc-dim">{good ? short(good) : "?"} → {failing ? short(failing) : "?"}</div></div>
          <div className="inc-row"><Badge tone="success">+{add}</Badge><Badge tone="danger">−{del}</Badge><span className="inc-dim">across {diff.files.length} files</span></div>
        </div>
        {gd?.link && <Ext href={gd.link}>Open diff on GitHub</Ext>}
        {gd?.missing && <p className="inc-alert">GitHub diff missing{gd.missing_reason ? `: ${gd.missing_reason}` : ""}</p>}
        {!gd && <Empty>No diff yet.</Empty>}
        {diff.truncated && <p className="inc-alert">Diff truncated, open on GitHub{gd?.link ? "" : " (no link recorded)"}.</p>}
        {gd && !gd.missing && !diff.truncated && diff.files.length === 0 && <CodeBlock code={gd.body ?? ""} wrap />}
        {diff.files.map((f) => (
          <div key={f.filename} className="inc-in">
            <div className="inc-between"><span>{f.filename}</span><span className="inc-mono"><span className="inc-ok">+{f.additions ?? 0}</span> <span className="inc-bad">−{f.deletions ?? 0}</span></span></div>
            {f.patch ? <DiffView text={f.patch} /> : <Empty>No patch text.</Empty>}
          </div>
        ))}
      </div>
    </section>
  );
}

const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  proposed: { label: "Proposed", tone: "neutral" }, testing: { label: "Testing", tone: "info" },
  confirmed: { label: "Confirmed", tone: "success" }, refuted: { label: "Refuted", tone: "danger" },
};
const UNUSABLE = ["inconclusive", "model_output_unusable"];

export function HypothesesView({ hypotheses, evidence, checkpoint, incident }: Pick<IncidentData, "hypotheses" | "evidence" | "checkpoint" | "incident">) {
  const outcome = checkpoint?.outcome && UNUSABLE.includes(checkpoint.outcome) ? checkpoint.outcome : incident.state === "Inconclusive" ? "inconclusive" : null;
  const escalated = (h: Hypothesis) => !["confirmed", "refuted"].includes(h.status) && (outcome !== null || /^inconclusive/.test(h.status_reason ?? ""));
  const out = hypotheses.filter((h) => h.status === "refuted").length;
  return (
    <section className="inc-card" aria-label="Hypotheses">
      <div className="inc-between"><h2>Hypotheses</h2><span className="inc-dim">{hypotheses.length} hypotheses · {out} ruled out</span></div>
      {outcome && (
        <div className="inc-alert" role="alert" data-tone="danger">
          <strong>{outcome === "inconclusive" ? "Inconclusive: no cause was established." : "Model output unusable: the model's answer could not be used."}</strong>
          {checkpoint?.summary && <div>{checkpoint.summary}</div>}
          <div>Missing evidence: {checkpoint?.missing?.length ? checkpoint.missing.join("; ") : "none listed"}</div>
          <div>What would settle it: {checkpoint?.needed?.length ? checkpoint.needed.join("; ") : "none listed"}</div>
        </div>
      )}
      {hypotheses.length === 0 && !outcome && <Empty>No hypotheses yet.</Empty>}
      {hypotheses.map((h) => {
        const s = escalated(h) ? { label: "Escalated", tone: "warning" as BadgeTone } : STATUS[h.status] ?? { label: h.status, tone: "neutral" as BadgeTone };
        return (
          <article key={h.id} className="inc-in" aria-label={`Hypothesis H${h.id}`}>
            <div className="inc-between">
              <div className="inc-row"><strong>H{h.id}</strong><Badge tone={s.tone}>{s.label}</Badge></div>
              <span className="inc-dim">confidence {h.confidence ?? "—"} · rank {h.rank ?? "—"}</span>
            </div>
            <p className="inc-text">{h.statement}</p>
            <p className="inc-ok">Supporting: <Refs ids={h.supporting} evidence={evidence} /></p>
            <p className="inc-bad">Contradicting: <Refs ids={h.contradicting} evidence={evidence} /></p>
            <p className="inc-quiet">Test: {h.test_plan ?? "—"}</p>
            {h.deciding_checks.length > 0 && (
              <ul className="inc-quiet" aria-label="Deciding checks">
                {h.deciding_checks.map((c) => <li key={c.check}>{c.check} <strong>{c.answer}</strong>{c.evidence?.length ? <> (<Refs ids={c.evidence} evidence={evidence} />)</> : null}</li>)}
              </ul>
            )}
            {(h.status === "confirmed" || h.status === "refuted" || escalated(h)) && (
              <p className="inc-text">Why {escalated(h) ? "escalated" : h.status}: {h.status_reason ?? (h.status === "confirmed" ? "reproduced in the Sandbox with all three gates passing" : "no reason recorded")}</p>
            )}
          </article>
        );
      })}
    </section>
  );
}

const GATES: [string, string][] = [["repro_flips", "1 failing test flips"], ["existing_suite", "2 existing suite"], ["build", "3 build"]];

function AttemptRow({ a, next, test }: { a: Attempt; next: boolean; test: HypTest }) {
  const g = a.gate_results ?? {};
  const passed = g.passed === true;
  const label = passed ? "Result" : next ? "Retry reason" : test.stop_reason ? "Stop reason" : "Reason";
  return (
    <div className="inc-in" aria-label={`Attempt ${a.attempt_number}`}>
      <div className="inc-row"><strong>Attempt {a.attempt_number}</strong>{a.commit_sha && <span className="inc-chip">{short(a.commit_sha)}</span>}</div>
      <div className="inc-row">
        {GATES.map(([k, name]) => {
          const r = g.gates?.[k];
          return <Badge key={k} tone={!r ? "neutral" : r.passed ? "success" : "danger"}>{name}: {!r ? "not run" : r.passed ? "passed" : "failed"}</Badge>;
        })}
      </div>
      {(g.tamper?.length ?? 0) > 0 && <p className="inc-bad">Locked test changed: {g.tamper!.join(", ")}</p>}
      <p className="inc-quiet">{label}: {a.outcome_reason ?? "—"}</p>
      {GATES.map(([k, name]) => g.gates?.[k]?.output ? (
        <details key={k} className="inc-details"><summary>{name} output</summary><CodeBlock code={g.gates![k].output!} wrap maxHeight={220} /></details>
      ) : null)}
      {!g.gates && a.test_output && <details className="inc-details"><summary>Test output</summary><CodeBlock code={a.test_output} wrap maxHeight={220} /></details>}
      {a.diff && <details className="inc-details"><summary>Diff</summary><DiffView text={a.diff} /></details>}
    </div>
  );
}

export function AttemptsView({ tests, hypotheses, calls }: Pick<IncidentData, "tests" | "hypotheses" | "calls">) {
  return (
    <section className="inc" aria-label="Attempts">
      <div className="inc-card">
        <div className="inc-between"><span><strong>Hypothesis tests</strong> <span className="inc-dim">up to 2 in parallel</span></span><span className="inc-dim">{tests.length} tests</span></div>
        {tests.length === 0 && <Empty>No Hypothesis tests yet.</Empty>}
        <div className="inc-grid2">
          {tests.map((t) => (
            <div key={t.id} className="inc-in" aria-label={`Hypothesis test H${t.hypothesis_id}`}>
              <div className="inc-between"><strong>H{t.hypothesis_id}</strong><span className="inc-dim">{t.branch ?? "no branch"} · {t.attempts.length} of 3 attempts</span></div>
              <p className="inc-text">{hypotheses.find((h) => h.id === t.hypothesis_id)?.statement}</p>
              {t.stop_reason && <p className="inc-bad">Stopped: {t.stop_reason}</p>}
              {t.attempts.map((a, i) => <AttemptRow key={a.id} a={a} next={i < t.attempts.length - 1} test={t} />)}
            </div>
          ))}
        </div>
      </div>
      <CallsTable calls={calls} />
    </section>
  );
}

function CallsTable({ calls }: { calls: ModelCall[] }) {
  const tokens = calls.reduce((n, c) => n + c.tokens, 0);
  return (
    <div className="inc-card" style={{ overflowX: "auto" }}>
      <strong>Model calls</strong>
      {calls.length === 0 ? <Empty>No model calls yet.</Empty> : (
        <table className="inc-table">
          <thead><tr><th>Stage</th><th>Tokens</th><th>Duration</th><th>Retries</th><th>Outcome</th></tr></thead>
          <tbody>{calls.map((c) => (
            <tr key={c.id}><td>{c.stage}</td><td className="inc-mono">{kTokens(c.tokens)}</td><td>{duration(c.duration_ms)}</td><td>{Math.max(0, c.attempts - 1)}</td><td>{c.outcome ?? "—"}</td></tr>
          ))}</tbody>
        </table>
      )}
      <span className="inc-dim">{calls.length} calls · {kTokens(tokens)} tokens</span>
    </div>
  );
}

const TL_TONE = (s: string): BadgeTone => (/fail|error|refus/i.test(s) ? "danger" : /partial|paused|warn/i.test(s) ? "warning" : s === "ok" ? "success" : "neutral");

export function TimelineView({ timeline, evidence, onExport, exportError }: Pick<IncidentData, "timeline" | "evidence"> & { onExport: () => void; exportError?: string }) {
  return (
    <section className="inc-card" aria-label="Timeline" style={{ maxWidth: 760 }}>
      <div className="inc-between"><h2>Timeline</h2><div className="inc-row"><span className="inc-dim">append-only</span><Button variant="secondary" size="sm" onClick={onExport}>Export</Button></div></div>
      {exportError && <p className="inc-bad" role="alert">Export failed: {exportError}</p>}
      {timeline.length === 0 && <Empty>No entries yet.</Empty>}
      <ol className="inc-tl">
        {timeline.map((t: TimelineEntry, n) => (
          <li key={n}>
            <span>{t.action}</span><span className="inc-dim">· {t.source === "decision" ? "decision by " : ""}{t.actor}{t.stage ? ` · ${t.stage}` : ""}</span>
            <Badge tone={TL_TONE(t.status)}>{t.status}</Badge>
            <span className="inc-mono inc-dim">{clock(t.at)}</span>
            {t.reason && <span className="inc-quiet">Reason: {t.reason}</span>}
            {(Array.isArray(t.evidence_links) ? t.evidence_links : []).map((l, i) => { const x = linkOf(l, evidence); return x ? <Ext key={i} href={x.href}>{x.label}</Ext> : null; })}
          </li>
        ))}
      </ol>
    </section>
  );
}

