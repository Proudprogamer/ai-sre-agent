// Fetch helpers for S2. Reads only, plus cancel and mark recovered; no deploy, merge or Render call exists here.
import { ApiError, BASE } from "../../api";
import type { Incident } from "../../api";

export type Evidence = {
  id: number; source: string; query: string | null; queried_at: string; link: string | null;
  body: string | null; missing: boolean; missing_reason: string | null;
};
export type Check = { check: string; answer: string; evidence: number[] };
export type Hypothesis = {
  id: number; statement: string; supporting: number[]; contradicting: number[]; confidence: string | null;
  test_plan: string | null; status: string; rank: number | null; deciding_checks: Check[]; status_reason: string | null;
};
export type GateResult = { passed: boolean; output?: string; timed_out?: boolean; exit_code?: number | null };
export type Attempt = {
  id: number; attempt_number: number; commit_sha: string | null; diff: string | null;
  gate_results: { passed?: boolean; tamper?: string[]; gates?: Record<string, GateResult> };
  test_output: string | null; outcome_reason: string | null;
};
export type HypTest = { id: number; hypothesis_id: number; branch: string | null; stop_reason: string | null; attempts: Attempt[] };
export type ModelCall = { id: number; stage: string; tokens: number; duration_ms: number | null; attempts: number; outcome: string | null };
export type TimelineEntry = {
  source?: "timeline" | "decision"; at: string; actor: string; action: string; input_summary: string | null; output_summary: string | null;
  evidence_links: unknown[]; stage: string | null; reason: string | null; status: string;
};
export type Measures = { token_cap?: number; model_calls?: { tokens?: number; by_stage?: Record<string, { tokens: number }> } } | null;
// GET /checkpoint (T11): the stage result of the pending checkpoint. Only the fields S2 reads are typed.
export type Checkpoint = { checkpoint?: 1 | 2 | null; outcome?: string; missing?: string[]; needed?: string[]; summary?: string } | null;

export type IncidentData = {
  // GET /incidents/<id> is SELECT *: affected_service and created_at, not the list's service and raised_at
  incident: Omit<Incident, "service" | "raised_at"> & { service?: string; affected_service?: string; raised_at?: string; created_at?: string; environment?: string; source?: string; detected_at?: string };
  evidence: Evidence[]; deploys: Evidence[]; hypotheses: Hypothesis[]; tests: HypTest[]; calls: ModelCall[];
  timeline: TimelineEntry[]; measures: Measures; checkpoint: Checkpoint;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, init);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(body.error ?? `request failed (${res.status})`, body.field);
  return body as T;
}
const post = (path: string, body: unknown) =>
  call<unknown>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export async function loadIncident(id: number): Promise<IncidentData> {
  const p = `/incidents/${id}`;
  // Only /checkpoint and /measures may be absent (404: no pending checkpoint, or T11 not deployed). Every other failure rejects so
  // usePoll keeps the last good data and shows the error.
  const orNull = async <T,>(path: string): Promise<T | null> => {
    const res = await fetch(BASE + p + path);
    if (res.status === 404) return null;
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new ApiError(body.error ?? `request failed (${res.status})`, body.field);
    return body as T;
  };
  // The Timeline view is built from the export, so it always matches the download (decision rows included).
  const [incident, evidence, deploys, hypotheses, tests, calls, exported, measures, cp] = await Promise.all([
    call<IncidentData["incident"]>(p),
    call<Evidence[]>(p + "/evidence"), call<Evidence[]>(p + "/deploys"), call<Hypothesis[]>(p + "/hypotheses"),
    call<HypTest[]>(p + "/attempts"), call<ModelCall[]>(p + "/model-calls"), call<{ entries: TimelineEntry[] }>(p + "/timeline/export"),
    orNull<Measures>("/measures"), orNull<Checkpoint>("/checkpoint"),
  ]);
  return { incident, evidence, deploys, hypotheses, tests, calls, timeline: exported.entries ?? [], measures, checkpoint: cp };
}

export const cancelIncident = (id: number, b: { person: string; reason: string; keep_branch: boolean }) => post(`/incidents/${id}/cancel`, b);
export const markRecovered = (id: number, person: string) => post(`/incidents/${id}/recovered`, { person });
export const exportTimeline = (id: number) => call<unknown>(`/incidents/${id}/timeline/export`);
