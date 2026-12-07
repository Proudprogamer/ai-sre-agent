// Pure rules for S3 and S4: request bodies, validation and the waiting reminder (NFR-17).
import type { TimelineEntry } from "../incident/api";

export const LEVELS = ["P1", "P2", "P3", "P4"] as const;
export type Level = (typeof LEVELS)[number];
export type Choice1 = "accept" | "change" | "noise" | "not_fixable";

/** When the incident last moved into the checkpoint's waiting state, from the timeline ("<from> -> AwaitingPriority"). */
export function waitingSince(timeline: TimelineEntry[], checkpoint: 1 | 2): string | null {
  const to = checkpoint === 1 ? "AwaitingPriority" : "AwaitingApproval";
  const hit = timeline.filter((t) => t.action.endsWith(`-> ${to}`)).map((t) => t.at).sort();
  return hit.length ? hit[hit.length - 1] : null;
}

export const waitingText = (since: string | null) =>
  since ? `Waiting on you since ${new Date(since).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}` : "Waiting on you";

/** The checkpoint 1 body, or an error message. `accept` needs a proposal; `change` needs a level. */
export function body1(choice: Choice1, person: string, level: Level | null, note: string, proposed: string | null):
  { body: Record<string, unknown> } | { error: string } {
  if (!person.trim()) return { error: "Your name is required." };
  if (choice === "accept" && !proposed) return { error: "No Priority was proposed: choose change level, noise or not fixable." };
  if (choice === "change" && !level) return { error: "Pick a level." };
  const b: Record<string, unknown> = { person: person.trim(), choice };
  if (choice === "change") b.priority = level;
  if (note.trim()) b.reason = note.trim();
  return { body: b };
}

export type Choice2 = "approve" | "reject" | "request_changes";
export function body2(choice: Choice2, o: { person: string; commit?: string | null; reason?: string; keep?: boolean }):
  { body: Record<string, unknown> } | { error: string } {
  const person = o.person.trim(), reason = (o.reason ?? "").trim();
  if (!person) return { error: "Your name is required." };
  if (choice === "approve") {
    if (!o.commit) return { error: "There is no tested commit to approve." };
    return { body: { person, choice, commit: o.commit } };
  }
  if (!reason) return { error: choice === "reject" ? "A reason is required to reject." : "A comment is required to request changes." };
  return { body: choice === "reject" ? { person, choice, reason, keep_branch: o.keep !== false } : { person, choice, reason } };
}
