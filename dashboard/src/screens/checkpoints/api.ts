// Fetch helpers for S3 and S4. Only checkpoint decisions are written; no deploy, merge or Render call exists here.
import { BASE } from "../../api";
import type { Evidence, HypTest, Hypothesis, TimelineEntry } from "../incident/api";

export type Incident = { id: number; symptom: string; state: string; affected_service?: string; service?: string };
export type PriorityInput = { input: string; finding: string; evidence: number[] };
export type Gates = { passed?: boolean; tamper?: string[]; gates?: Record<string, { passed: boolean; output?: string }> };
// GET /incidents/<id>/checkpoint (T11 `pending`): the stage result plus the checkpoint fields. Everything but `checkpoint` may be absent.
export type Pending = {
  checkpoint: 1 | 2 | null;
  // checkpoint 1
  proposed_priority?: string | null; outcome?: string; summary?: string; missing?: string[]; needed?: string[];
  priority?: { level: string; reason: string; inputs: PriorityInput[] };
  // checkpoint 2
  tested_commit?: string | null; branch?: string | null; void?: string | null; current_commit?: string | null;
  statement?: string; hypothesis_id?: number; evidence?: unknown; diff?: string | null; gates?: Gates; reproduce?: string; test_path?: string;
};

export class CkError extends Error {
  constructor(message: string, public status: number, public body: { current_commit?: string | null; void?: string | null } = {}) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit, nullOn404 = false): Promise<T> {
  const res = await fetch(BASE + path, init);
  if (nullOn404 && res.status === 404) return null as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new CkError(body.error ?? `request failed (${res.status})`, res.status, body);
  return body as T;
}
const post = (path: string, body: unknown) =>
  call<Record<string, unknown>>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export type CheckpointData = {
  incident: Incident; pending: Pending | null; evidence: Evidence[]; hypotheses: Hypothesis[]; tests: HypTest[]; timeline: TimelineEntry[];
};

export async function loadCheckpoint(id: number): Promise<CheckpointData> {
  const p = `/incidents/${id}`;
  const [incident, pending, evidence, hypotheses, tests, exported] = await Promise.all([
    call<Incident>(p), call<Pending | null>(p + "/checkpoint", undefined, true), call<Evidence[]>(p + "/evidence"),
    call<Hypothesis[]>(p + "/hypotheses"), call<HypTest[]>(p + "/attempts"), call<{ entries: TimelineEntry[] }>(p + "/timeline/export"),
  ]);
  return { incident, pending, evidence, hypotheses, tests, timeline: exported.entries ?? [] };
}

export const postCheckpoint1 = (id: number, b: Record<string, unknown>) => post(`/incidents/${id}/checkpoint1`, b);
export const postCheckpoint2 = (id: number, b: Record<string, unknown>) => post(`/incidents/${id}/checkpoint2`, b);
export const markRecovered = (id: number, person: string) => post(`/incidents/${id}/recovered`, { person });
