import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ApprovalCheckpoint from "./ApprovalCheckpoint";
import PriorityCheckpoint from "./PriorityCheckpoint";

const XSS = "<script>window.__pwned = 1</script>";
const C1 = "9f3c2a1".padEnd(40, "b"), C2 = "7e1d0c4".padEnd(40, "c");
const gate = (passed: boolean, output: string) => ({ passed, output });
const tl = (action: string, at: string) => ({ source: "timeline", at, actor: "platform", action, input_summary: null, output_summary: null, evidence_links: [], stage: null, reason: null, status: "ok" });

const p1 = (over: Record<string, unknown> = {}) => ({
  checkpoint: 1, proposed_priority: "P2", outcome: "proposed", summary: "2 hypotheses; proposed Priority P2", missing: [], needed: [],
  priority: { level: "P2", reason: `Login fails for old sessions ${XSS}`, inputs: [{ input: "error rate", finding: "31% of POST /login", evidence: [1] }] }, ...over,
});
const p2 = (over: Record<string, unknown> = {}) => ({
  checkpoint: 2, tested_commit: C1, branch: "fix/incident-7-h11", void: null, current_commit: C1, summary: `Read the key inside charge() ${XSS}`,
  statement: "model cause", hypothesis_id: 11, evidence: [1], diff: null, gates: {}, reproduce: "git checkout fix/incident-7-h11 && python -m pytest tests/t.py", ...over,
});

let pending: unknown, state: string, timeline: unknown[], posts: { url: string; body: any }[], reply: { status: number; body: unknown };
const evidence = [{ id: 1, source: "render_logs", query: "logs", queried_at: "2026-12-07T17:14:00Z", link: "https://dashboard.render.com/x", body: "b", missing: false, missing_reason: null }];
const hypotheses = [{ id: 11, statement: `Deploy removed the default ${XSS}`, supporting: [1], contradicting: [], confidence: "high", test_plan: null, status: "confirmed", rank: 1, deciding_checks: [], status_reason: null }];
const tests = () => [{ id: 21, hypothesis_id: 11, branch: "fix/incident-7-h11", stop_reason: null, attempts: [
  { id: 32, attempt_number: 1, commit_sha: C1, diff: `app/payments.py\n-    old\n+    new ${XSS}`, test_output: "", outcome_reason: "ok",
    gate_results: { passed: true, tamper: [], gates: { repro_flips: gate(true, `1 passed ${XSS}`), existing_suite: gate(true, "38 passed"), build: gate(true, "ok") } } }] }];

beforeEach(() => {
  pending = p1(); state = "AwaitingPriority"; posts = []; reply = { status: 200, body: { state: "Fixing" } };
  timeline = [tl("Investigating -> AwaitingPriority", "2026-12-07T17:40:00Z"), tl("Fixing -> AwaitingApproval", "2026-12-07T18:10:00Z")];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const u = url.replace(/^\/api\/incidents\/7/, "");
    if (init?.method === "POST") {
      posts.push({ url: u, body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify(reply.body), { status: reply.status });
    }
    const out: Record<string, unknown> = {
      "": { id: 7, symptom: `login fails ${XSS}`, state, affected_service: "app" }, "/checkpoint": pending, "/evidence": evidence,
      "/hypotheses": hypotheses, "/attempts": tests(), "/timeline/export": { entries: timeline },
    };
    return new Response(JSON.stringify(out[u]), { status: 200 });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); delete (window as any).__pwned; });

const s3 = async () => { render(<PriorityCheckpoint id={7} pollMs={60000} />); await screen.findByText(/Checkpoint 1/); };
const s4 = async (pollMs = 60000) => { state = "AwaitingApproval"; pending = p2(); render(<ApprovalCheckpoint id={7} pollMs={pollMs} />); await screen.findByTestId("commit"); };
const name = (v = "Sam") => fireEvent.change(screen.getByLabelText("Your name"), { target: { value: v } });
const click = (re: RegExp, role = "button") => fireEvent.click(screen.getByRole(role, { name: re }));

describe("S3 priority", () => {
  it("accept posts person and choice", async () => {
    await s3(); name(); click(/confirm: accept p2/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ url: "/checkpoint1", body: { person: "Sam", choice: "accept" } });
  });
  it("change sends the level; noise and not fixable carry the note", async () => {
    await s3(); name(); click(/change the level/i, "radio"); click(/^P1$/, "radio"); click(/confirm: set p1/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ person: "Sam", choice: "change", priority: "P1" });
    click(/mark as noise/i, "radio"); fireEvent.change(screen.getByLabelText(/note/i), { target: { value: "synthetic" } }); click(/confirm: noise/i);
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1].body).toEqual({ person: "Sam", choice: "noise", reason: "synthetic" });
    click(/not fixable/i, "radio"); click(/confirm: not fixable/i);
    await waitFor(() => expect(posts).toHaveLength(3));
    expect(posts[2].body).toMatchObject({ choice: "not_fixable" });
  });
  it("requires a name", async () => {
    await s3(); click(/confirm: accept/i);
    expect(await screen.findByText(/name is required/i)).toBeTruthy();
    expect(posts).toHaveLength(0);
  });
  it("shows the waiting reminder", async () => {
    await s3();
    expect(screen.getByTestId("waiting").textContent).toMatch(/^Waiting on you since .*17:40|^Waiting on you since/);
    expect(screen.getByTestId("waiting").textContent).not.toBe("Waiting on you");
  });
  it("inconclusive: accept disabled, missing evidence shown, change still works", async () => {
    pending = p1({ proposed_priority: null, outcome: "inconclusive", priority: undefined, summary: "inconclusive: no cause", missing: ["render metrics"], needed: ["error rate by endpoint"] });
    await s3();
    expect(screen.getByTestId("inconclusive").textContent).toMatch(/render metrics.*error rate by endpoint/);
    expect((screen.getByRole("radio", { name: /^1\s*Accept/ }) as HTMLButtonElement).disabled).toBe(true);
    name(); click(/confirm: set/i);
    expect(await screen.findByText(/pick a level/i)).toBeTruthy();
    click(/^P3$/, "radio"); click(/confirm: set p3/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ person: "Sam", choice: "change", priority: "P3" });
  });
  it("renders model text as text", async () => {
    await s3();
    expect(document.querySelector("script")).toBeNull();
    expect(screen.getAllByText(/window.__pwned = 1/).length).toBeGreaterThan(0);
    expect((window as any).__pwned).toBeUndefined();
  });
});

describe("S4 approval", () => {
  it("approve sends the full tested commit shown", async () => {
    await s4();
    expect(screen.getByTestId("commit").textContent).toBe(C1);
    name(); click(/approve this commit/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ url: "/checkpoint2", body: { person: "Sam", choice: "approve", commit: C1 } });
  });
  it("409 shows the current commit, refreshes to it and never retries", async () => {
    await s4(50); name();
    reply = { status: 409, body: { error: "the commit shown is not the tested commit", current_commit: C2 } };
    pending = p2({ tested_commit: C2, current_commit: C2 });
    click(/approve this commit/i);
    expect((await screen.findByTestId("conflict")).textContent).toContain(C2);
    expect(screen.getByText(/not the tested commit/)).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("commit").textContent).toBe(C2));
    await new Promise((r) => setTimeout(r, 250)); // several polls
    expect(posts).toHaveLength(1);
  });
  it("a void 409 on the same commit shows the reason, not a newer-commit banner", async () => {
    await s4(); name();
    reply = { status: 409, body: { error: "approval is void: a new deploy of the service", current_commit: C1, void: "a new deploy of the service" } };
    click(/approve this commit/i);
    expect(await screen.findByText(/a new deploy of the service/)).toBeTruthy();
    expect(screen.queryByTestId("conflict")).toBeNull();
  });
  it("a stale-tip void 409 with another commit shows the reason, not the banner", async () => {
    await s4(); name();
    reply = { status: 409, body: { error: "approval is void: the Fix branch tip moved", current_commit: C2, void: "the Fix branch tip moved" } };
    click(/approve this commit/i);
    expect(await screen.findByText(/branch tip moved/)).toBeTruthy();
    expect(screen.queryByTestId("conflict")).toBeNull();
  });
  it("shows release_error and does not claim the branch was deleted", async () => {
    await s4(); name(); fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: "no" } });
    fireEvent.click(screen.getByLabelText("Delete"));
    reply = { status: 200, body: { state: "FixRejected", release_error: "worktree busy" } };
    click(/^reject/i);
    expect(await screen.findByText(/cleanup failed: worktree busy/)).toBeTruthy();
    expect(screen.queryByText(/local copy of the Fix branch was deleted/)).toBeNull();
  });
  it("Esc and Ctrl+Enter never decide, wherever focus is", async () => {
    await s4(); name(); fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: "typing" } });
    const card = screen.getByRole("group", { name: /Approve the Fix/ });
    for (const el of [screen.getByLabelText(/reason/i), screen.getByLabelText("Your name"), card]) {
      fireEvent.keyDown(el, { key: "Escape" });
      fireEvent.keyDown(el, { key: "Enter", ctrlKey: true });
      fireEvent.keyDown(el, { key: "Enter", metaKey: true });
    }
    await new Promise((r) => setTimeout(r, 100));
    expect(posts).toHaveLength(0);
  });
  it("void blocks approve", async () => {
    state = "AwaitingApproval"; pending = p2({ void: "a new deploy of the service" });
    render(<ApprovalCheckpoint id={7} pollMs={60000} />); await screen.findByTestId("void");
    expect(screen.getByTestId("void").textContent).toMatch(/new deploy/);
    name(); click(/approve this commit/i);
    expect(await screen.findByText(/cannot be approved/i)).toBeTruthy();
    expect(posts).toHaveLength(0);
  });
  it("reject needs a reason and sends keep (default) or delete", async () => {
    await s4(); name(); click(/^reject/i);
    expect(await screen.findByText(/reason is required/i)).toBeTruthy();
    expect(posts).toHaveLength(0);
    fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: "wrong fix" } });
    expect(screen.getByText(/only removes the platform's local copy/i)).toBeTruthy();
    click(/^reject/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ person: "Sam", choice: "reject", reason: "wrong fix", keep_branch: true });
  });
  it("reject with delete sends keep_branch false", async () => {
    await s4(); name(); fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: "no" } });
    fireEvent.click(screen.getByLabelText("Delete")); click(/^reject/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.keep_branch).toBe(false);
  });
  it("request changes needs a comment", async () => {
    await s4(); name(); click(/request changes/i);
    expect(await screen.findByText(/comment is required/i)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: "add a test" } });
    click(/request changes/i);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ person: "Sam", choice: "request_changes", reason: "add a test" });
  });
  it("has no always-allow, countdown or edit", async () => {
    await s4();
    expect(screen.queryByText(/always allow/i)).toBeNull();
    expect(screen.queryByText(/expires in/i)).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /edit/i })).toBeNull();
  });
  it("shows the waiting reminder, trace, gates and reproduction steps", async () => {
    await s4();
    expect(screen.getByTestId("waiting").textContent).toMatch(/^Waiting on you since/);
    expect(screen.getByText(/evidence → cause → change → tests/)).toBeTruthy();
    expect(screen.getByText("Existing tests pass")).toBeTruthy();
    expect(screen.getByText(/python -m pytest tests\/t.py/)).toBeTruthy();
  });
  it("renders diff, gate output and model text as text", async () => {
    await s4();
    expect(document.querySelector("script")).toBeNull();
    expect(document.querySelector('pre[aria-label="diff"]')!.textContent).toContain(XSS);
    expect(screen.getAllByText(/Deploy removed the default/).length).toBeGreaterThan(0);
    expect((window as any).__pwned).toBeUndefined();
  });
});
