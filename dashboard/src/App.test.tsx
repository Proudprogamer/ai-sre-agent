import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Incident, Notification } from "./api";

const inc = (id: number, over: Partial<Incident> = {}): Incident => ({
  id, service: "flask-test-app", symptom: `symptom ${id}`, state: "Queued", proposed_priority: null, verified_priority: null,
  current_stage: "queue", raised_at: new Date().toISOString(), paused_reason: null, waiting_on: "queue", live: false, ...over,
});
const note = (id: number, incident_id: number, kind = "received"): Notification => ({ id, incident_id, kind, at: new Date().toISOString(), read: false });

let incidents: Incident[];
let notes: Notification[];
let calls: { url: string; method: string; body?: any }[];
let pending: unknown;
let raiseReply: { status: number; body: unknown };

const json = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status }));

beforeEach(() => {
  incidents = [];
  notes = [];
  pending = undefined;
  calls = [];
  raiseReply = { status: 202, body: { id: 99, status: "accepted" } };
  location.hash = "";
  vi.stubGlobal("fetch", (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(init.body as string) : undefined });
    if (url === "/api/incidents" && method === "GET") return json(200, incidents);
    if (url === "/api/incidents" && method === "POST") return json(raiseReply.status, raiseReply.body);
    if (url === "/api/notifications?unread=1") return json(200, notes);
    const m = url.match(/^\/api\/notifications\/(\d+)\/read$/);
    if (m && method === "POST") {
      notes = notes.filter((n) => n.id !== Number(m[1]));
      return json(200, { id: Number(m[1]), read: true });
    }
    const s = url.match(/^\/api\/incidents\/(\d+)(\/.*)?$/);
    if (s && method === "GET") {
      const id = Number(s[1]);
      if (!s[2]) return json(200, { ...inc(id), symptom: `symptom ${id}` });
      if (s[2] === "/timeline/export") return json(200, { entries: [] });
      if (s[2] === "/checkpoint" && pending) return json(200, pending);
      if (["/evidence", "/deploys", "/hypotheses", "/attempts", "/model-calls"].includes(s[2])) return json(200, []);
    }
    return json(404, { error: "not found" });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("polling", () => {
  it("shows new incidents and notifications without a reload", async () => {
    incidents = [inc(1)];
    render(<App pollMs={40} />);
    await screen.findByText("symptom 1");
    expect(screen.queryByText("symptom 2")).toBeNull();

    incidents = [inc(2, { state: "Investigating", live: true }), inc(1)];
    notes = [note(5, 2)];
    await screen.findByText("symptom 2");
    expect(screen.getByText("Live")).toBeTruthy();
    await screen.findByText(/INC-0002 received/);
  });
});

describe("raise form", () => {
  const open = async () => {
    render(<App pollMs={60000} />);
    fireEvent.click(await screen.findByRole("button", { name: "Raise incident" }));
    return await screen.findByRole("dialog");
  };

  it("refuses an empty symptom without calling the API", async () => {
    const dlg = await open();
    fireEvent.click(within(dlg).getByRole("button", { name: "Raise" }));
    await within(dlg).findByText("Symptom is required");
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/incidents")).toBe(false);
  });

  it("refuses a symptom over 2000 characters", async () => {
    const dlg = await open();
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Symptom/ }), { target: { value: "x".repeat(2001) } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Raise" }));
    await within(dlg).findByText(/at most 2000/);
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/incidents")).toBe(false);
  });

  it("posts the incident, closes, and refetches the list", async () => {
    const dlg = await open();
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Symptom/ }), { target: { value: "  checkout returns errors  " } });
    incidents = [inc(99, { symptom: "checkout returns errors" })];
    fireEvent.click(within(dlg).getByRole("button", { name: "Raise" }));
    await screen.findByText("checkout returns errors");
    const iPost = calls.findIndex((c) => c.method === "POST" && c.url === "/api/incidents");
    expect(calls.slice(iPost + 1).some((c) => c.method === "GET" && c.url === "/api/incidents")).toBe(true);
    const post = calls.find((c) => c.method === "POST" && c.url === "/api/incidents")!;
    expect(post.body).toMatchObject({ symptom: "checkout returns errors", source: "manual, dashboard" });
    expect(post.body).not.toHaveProperty("affected_service");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows the API's validation error and stays open", async () => {
    raiseReply = { status: 400, body: { error: "symptom is required", field: "symptom" } };
    const dlg = await open();
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Symptom/ }), { target: { value: "boom" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Raise" }));
    await within(dlg).findByText("symptom is required");
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("notifications", () => {
  it("marks a notification read when it is dismissed", async () => {
    notes = [note(7, 3, "inconclusive")];
    render(<App pollMs={1000} />);
    await screen.findByText("INC-0003 needs you");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss INC-0003 needs you" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/notifications/7/read")).toBe(true));
  });
});

describe("decision inbox", () => {
  it("lists only incidents that wait on the engineer and offers no deploy/merge actions", async () => {
    incidents = [
      inc(7, { state: "AwaitingApproval" }),
      inc(5, { state: "AwaitingPriority", proposed_priority: "P2" }),
      inc(6, { state: "Fixing", live: true }),
    ];
    render(<App pollMs={1000} />);
    await screen.findByText("Approve the Fix for INC-0007?");
    expect(screen.getByText("Verify the Priority for INC-0005?")).toBeTruthy();
    expect(screen.queryByText(/INC-0006\?/)).toBeNull();
    expect(screen.getByText("2 need your input")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /deploy|merge|render/i })).toBeNull();
  });

  it("opens the checkpoint route from the inbox", async () => {
    incidents = [inc(7, { state: "AwaitingApproval" })];
    render(<App pollMs={1000} />);
    fireEvent.click(await screen.findByRole("button", { name: "Review Fix" }));
    expect(location.hash).toBe("#/incidents/7/approval");
  });
});

describe("filter", () => {
  it("filters the list by group", async () => {
    incidents = [inc(1, { state: "Recovered" }), inc(2, { state: "AwaitingApproval" })];
    render(<App pollMs={1000} />);
    await screen.findByText("symptom 1");
    fireEvent.click(screen.getByRole("radio", { name: /Done/ }));
    const table = within(screen.getByRole("table"));
    expect(table.queryByText("symptom 2")).toBeNull();
    expect(table.getByText("symptom 1")).toBeTruthy();
  });
});

describe("service column", () => {
  it("shows the service of each incident", async () => {
    incidents = [inc(1, { service: "billing-api" })];
    render(<App pollMs={60000} />);
    await within(await screen.findByRole("table")).findByText("billing-api");
  });
});

describe("routes", () => {
  it("renders S2 for #/incidents/:id", async () => {
    location.hash = "#/incidents/4";
    render(<App pollMs={60000} />);
    expect(await screen.findByRole("heading", { level: 1, name: "symptom 4" })).toBeTruthy();
    expect(screen.queryByText(/built in a later task/)).toBeNull();
  });

  it("renders S3 for #/incidents/:id/priority", async () => {
    pending = { checkpoint: 1, proposed_priority: "P2" };
    incidents = [inc(4, { state: "AwaitingPriority" })];
    location.hash = "#/incidents/4/priority";
    render(<App pollMs={60000} />);
    await screen.findByText(/INC-0004 is not waiting at checkpoint 1|Is P2 right for/);
    expect(screen.queryByText(/built in a later task/)).toBeNull();
    expect(calls.some((c) => c.url === "/api/incidents/4/checkpoint")).toBe(true);
  });

  it("renders S4 for #/incidents/:id/approval", async () => {
    pending = { checkpoint: 2 };
    location.hash = "#/incidents/4/approval";
    render(<App pollMs={60000} />);
    await screen.findByText(/INC-0004 is not waiting at checkpoint 2|Approve the Fix for/);
    expect(screen.queryByText(/built in a later task/)).toBeNull();
    expect(calls.some((c) => c.url === "/api/incidents/4/checkpoint")).toBe(true);
  });
});
