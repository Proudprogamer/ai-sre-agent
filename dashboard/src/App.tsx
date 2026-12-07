import { useEffect, useMemo, useState } from "react";
import { listIncidents, listNotifications, markRead } from "./api";
import { Badge } from "./components/ui/badge";
import { Button } from "./components/ui/button";
import { DecisionInbox, type Decision } from "./components/ui/decision-inbox";
import { NotificationStack } from "./components/ui/notification-stack";
import { SegmentedControl } from "./components/ui/segmented-control";
import { GROUPS, groupOf, incId, priorityOf, raisedAt, stateLabel, stateTone, toNotice, type Group } from "./format";
import { RaiseDialog } from "./RaiseDialog";
import ApprovalCheckpoint from "./screens/checkpoints/ApprovalCheckpoint";
import PriorityCheckpoint from "./screens/checkpoints/PriorityCheckpoint";
import IncidentPage from "./screens/incident/IncidentPage";
import { usePoll } from "./usePoll";

const useHash = () => {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => setHash(location.hash);
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return hash.replace(/^#/, "") || "/";
};

export function App({ pollMs }: { pollMs?: number }) {
  const route = useHash();
  const { data: incidents = [], error, refresh: refreshIncidents } = usePoll(listIncidents, pollMs);
  const { data: unread = [], error: notesError, refresh: refreshNotes } = usePoll(listNotifications, pollMs);
  const [filter, setFilter] = useState<Group>("All");
  const [raising, setRaising] = useState(false);
  const [readError, setReadError] = useState<string>();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.key.toLowerCase() === "n" && !e.ctrlKey && !e.metaKey && !/INPUT|TEXTAREA|SELECT/.test(t.tagName) && !t.isContentEditable) setRaising(true);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  const notices = useMemo(() => unread.map(toNotice), [unread]);
  const decisions: Decision[] = useMemo(
    () =>
      incidents.flatMap((i): Decision[] =>
        i.state === "AwaitingApproval"
          ? [{ id: `approval-${i.id}`, title: `Approve the Fix for ${incId(i.id)}?`, detail: i.symptom, primary: "Review Fix", secondary: "Open incident" }]
          : i.state === "AwaitingPriority"
            ? [{ id: `priority-${i.id}`, title: `Verify the Priority for ${incId(i.id)}?`, detail: `${i.symptom} · proposed ${i.proposed_priority ?? "—"}`, primary: "Verify", secondary: "Open incident" }]
            : [],
      ),
    [incidents],
  );
  const decide = (d: Decision, answer: "primary" | "secondary") => {
    const [kind, id] = d.id.split("-");
    location.hash = answer === "secondary" ? `/incidents/${id}` : `/incidents/${id}/${kind}`;
  };

  const counts = (g: Group) => (g === "All" ? incidents.length : incidents.filter((i) => groupOf(i.state) === g).length);
  const rows = filter === "All" ? incidents : incidents.filter((i) => groupOf(i.state) === filter);

  const screen = route.match(/^\/incidents\/(\d+)(?:\/(priority|approval))?$/);
  return (
    <div className="shell">
      <nav className="nav">
        <div className="brand">AI SRE</div>
        <a href="#/">Incidents</a>
      </nav>
      <main className="main">
        {screen ? (
          screen[2] === "priority" ? <PriorityCheckpoint id={Number(screen[1])} />
          : screen[2] === "approval" ? <ApprovalCheckpoint id={Number(screen[1])} />
          : <IncidentPage id={Number(screen[1])} />
        ) : (
          <>
            <header className="head">
              <div>
                <h1>Incidents</h1>
                <p>{counts("Active")} active · {incidents.filter((i) => i.state === "Queued").length} queued</p>
              </div>
              <Button size="lg" onClick={() => setRaising(true)}>Raise incident</Button>
            </header>
            {(error ?? notesError ?? readError) && <p className="form-error" role="alert">Cannot reach the API: {error ?? notesError ?? readError}</p>}
            <div className="cols">
              <section className="panel">
                <div className="filters">
                  <SegmentedControl
                    aria-label="Filter by state"
                    value={filter}
                    onChange={setFilter}
                    options={GROUPS.map((g) => ({ value: g, label: g, count: counts(g) }))}
                  />
                </div>
                <div className="scroll">
                  <table>
                    <thead>
                      <tr><th>Incident</th><th>Service</th><th>Symptom</th><th>State</th><th>Priority</th><th>Current stage</th><th>Raised</th><th>Waiting on</th></tr>
                    </thead>
                    <tbody>
                      {rows.map((i) => (
                        <tr key={i.id}>
                          <td>
                            <a className="mono" href={`#/incidents/${i.id}`}>{incId(i.id)}</a>
                            {i.live && <Badge tone="info" dot live style={{ marginLeft: 8 }}>Live</Badge>}
                          </td>
                          <td>{i.service}</td>
                          <td>{i.symptom}</td>
                          <td><Badge tone={stateTone(i.state)}>{stateLabel(i.state)}</Badge></td>
                          <td><Badge>{priorityOf(i)}</Badge></td>
                          <td className="muted">{i.current_stage ?? "—"}</td>
                          <td className="dim">{raisedAt(i.raised_at)}</td>
                          <td className="muted">{i.waiting_on ?? "—"}</td>
                        </tr>
                      ))}
                      {rows.length === 0 && <tr><td colSpan={8} className="dim">No incidents here.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </section>
              <aside className="side" aria-label="Needs you and notifications">
                <DecisionInbox decisions={decisions} onDecide={decide} />
                <NotificationStack notices={notices} onDismiss={(n) =>
                    void markRead(Number(n.id)).then(() => (setReadError(undefined), refreshNotes()), (e) => setReadError(e instanceof Error ? e.message : String(e)))
                  } />
              </aside>
            </div>
          </>
        )}
      </main>
      <RaiseDialog open={raising} onClose={() => setRaising(false)} onRaised={() => void refreshIncidents().then(refreshNotes)} />
    </div>
  );
}
