// Thin client for platform/aisre/api. The dashboard only reads incidents/notifications, raises incidents
// and marks notifications read; there is deliberately no deploy/merge/Render-settings call.
export const BASE = "/api";

export type Incident = {
  id: number;
  service: string;
  symptom: string;
  state: string;
  proposed_priority: string | null;
  verified_priority: string | null;
  current_stage: string | null;
  raised_at: string;
  paused_reason: string | null;
  waiting_on: string | null;
  live: boolean;
};

export type Notification = { id: number; incident_id: number; kind: string; at: string; read: boolean };

export type RaiseInput = { symptom: string; detected_at?: string; affected_service?: string };

export class ApiError extends Error {
  constructor(message: string, public field?: string) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, init);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(body.error ?? `request failed (${res.status})`, body.field);
  return body as T;
}

export const listIncidents = () => call<Incident[]>("/incidents");
export const listNotifications = () => call<Notification[]>("/notifications?unread=1");
export const markRead = (id: number) => call<Notification>(`/notifications/${id}/read`, { method: "POST" });
export const raiseIncident = (input: RaiseInput) =>
  call<{ id: number }>("/incidents", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...input, source: "manual, dashboard" }),
  });
