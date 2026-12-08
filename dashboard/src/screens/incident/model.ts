import type { Evidence } from "./api";

// FR-01 stages, as the worker names them (platform/aisre/states.py STAGES).
export const STAGES = ["acknowledge", "create record", "queue", "gather evidence", "hypotheses and priority", "checkpoint 1",
  "reproduce", "write fix", "test", "rework", "checkpoint 2"];
const DONE = ["FixApproved", "FixRejected", "Recovered"];

/** Index of the current stage, or STAGES.length when the platform's work is over. -1 when unknown. */
export function stageIndex(state: string, stage: string | null) {
  if (DONE.includes(state)) return STAGES.length;
  if (state === "AwaitingPriority") return STAGES.indexOf("checkpoint 1");
  if (state === "AwaitingApproval") return STAGES.indexOf("checkpoint 2");
  return stage ? STAGES.indexOf(stage) : -1;
}

export const CANCELLABLE = (state: string) => !["FixApproved", "FixRejected", "Recovered", "Cancelled", "Stopped"].includes(state);
export const RECOVERABLE = (state: string) => ["FixApproved", "FixRejected", "Inconclusive"].includes(state);

/** Only http(s) URLs on the allow-listed hosts become links; anything else is shown as text. */
export const HOSTS = ["dashboard.render.com", "github.com"];
export function safeUrl(u: unknown): string | null {
  if (typeof u !== "string") return null;
  try {
    const x = new URL(u);
    return (x.protocol === "http:" || x.protocol === "https:") && HOSTS.includes(x.hostname) ? x.href : null;
  } catch {
    return null;
  }
}

export type Deploy = { id: string; status: string; sha: string; msg: string; created: string };
/** Parses the render_deploys evidence body written by the adapter, newest first. */
export function parseDeploys(body: string | null): Deploy[] {
  const re = /^(\S+) status=(\S*) trigger=\S* commit=(\S*) msg=(.*) created=(\S*) started=\S* finished=\S*$/;
  return (body ?? "").split("\n").flatMap((l) => {
    const m = re.exec(l);
    return m ? [{ id: m[1], status: m[2], sha: m[3] === "None" ? "" : m[3], msg: m[4].replace(/^(['"])(.*)\1$/, "$2"), created: m[5] }] : [];
  });
}

export type DiffFile = { filename: string; status?: string; additions?: number; deletions?: number; patch?: string };
export type GitDiff = { base?: string; head?: string; ahead_by?: number; files: DiffFile[]; truncated?: boolean };
/** The github_diff evidence body is JSON {base, head, files}; plain text (e.g. "same commit ...") has no files.
 *  JSON cut off at the 30000-char cap does not parse: flag it and pull base and head out by regex. */
export function parseDiff(body: string | null): GitDiff {
  try {
    const j = JSON.parse(body ?? "");
    return { base: j.base, head: j.head, ahead_by: j.ahead_by, files: Array.isArray(j.files) ? j.files : [] };
  } catch {
    if (!/^\s*\{/.test(body ?? "")) return { files: [] };
    const pick = (k: string) => new RegExp(`"${k}"\\s*:\\s*"([0-9a-f]{7,40})"`).exec(body ?? "")?.[1];
    return { base: pick("base"), head: pick("head"), files: [], truncated: true };
  }
}
export const isSha = (s: unknown): s is string => typeof s === "string" && /^[0-9a-f]{7,40}$/.test(s);

export const short = (sha?: string | null) => (sha ? sha.slice(0, 7) : "");
export const kTokens = (n: number) => (n < 1000 ? String(n) : `${(n / 1000).toFixed(n < 10000 ? 1 : 0)}k`);
export function duration(ms: number | null) {
  if (ms == null) return "—";
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}
export const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** A timeline evidence link is stored as an http(s) URL or an evidence id; anything else is not shown. */
export function linkOf(l: unknown, evidence: Evidence[]): { href: string | null; label: string } | null {
  if (typeof l === "number") return { href: safeUrl(evidence.find((e) => e.id === l)?.link), label: `evidence ${l}` };
  const href = safeUrl(l);
  return href ? { href, label: href } : null;
}
