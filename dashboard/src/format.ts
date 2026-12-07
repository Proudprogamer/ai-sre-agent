import type { BadgeTone } from "./components/ui/badge";
import type { Incident, Notification } from "./api";

export const incId = (id: number) => `INC-${String(id).padStart(4, "0")}`;
export const stateLabel = (s: string) => s.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^(\w+) (\w)/, (_, a, b) => `${a} ${b.toLowerCase()}`);

const NEEDS_YOU = ["AwaitingPriority", "AwaitingApproval", "Paused", "Inconclusive"];
const ACTIVE = ["Queued", "Investigating", "Fixing"];
export type Group = "All" | "Needs you" | "Active" | "Done";
export const GROUPS: Group[] = ["All", "Needs you", "Active", "Done"];
export const groupOf = (s: string): Exclude<Group, "All"> => (NEEDS_YOU.includes(s) ? "Needs you" : ACTIVE.includes(s) ? "Active" : "Done");

export const stateTone = (s: string): BadgeTone =>
  ({ Queued: "neutral", Investigating: "info", Fixing: "info", AwaitingPriority: "warning", AwaitingApproval: "warning",
     Paused: "warning", Inconclusive: "danger", FixRejected: "danger", FixApproved: "purple", Recovered: "success" } as Record<string, BadgeTone>)[s] ?? "neutral";

export const priorityOf = (i: Incident) => i.verified_priority ?? (i.proposed_priority ? `${i.proposed_priority} proposed` : "—");

export function raisedAt(iso: string, now = new Date()) {
  const d = new Date(iso);
  return d.toDateString() === now.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

const NOTE: Record<string, { badge: string; title: (n: string) => string; text: string }> = {
  received: { badge: "Received", title: (n) => `${n} received`, text: "It is queued for investigation." },
  checkpoint_waiting: { badge: "Needs you", title: (n) => `${n} is waiting for your decision`, text: "A checkpoint needs you before it can go on." },
  paused: { badge: "Paused", title: (n) => `${n} is paused`, text: "Open the incident to see why." },
  escalated: { badge: "Escalated", title: (n) => `${n} was escalated`, text: "It needs your attention." },
  inconclusive: { badge: "Inconclusive", title: (n) => `${n} needs you`, text: "No cause was established. Missing evidence is listed on the incident." },
  token_warning: { badge: "Token warning", title: (n) => `${n} is close to its token cap`, text: "The incident will pause and ask you at the cap." },
};

export function toNotice(n: Notification) {
  const name = incId(n.incident_id);
  const t = NOTE[n.kind] ?? { badge: n.kind, title: (x: string) => `${x}: ${n.kind}`, text: "" };
  const time = new Date(n.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return {
    id: String(n.id),
    badge: t.badge,
    title: t.title(name),
    text: `${t.text} ${time}`.trim(),
    action: { label: "Open", href: `#/incidents/${n.incident_id}` },
  };
}
