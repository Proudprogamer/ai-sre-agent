import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import IncidentPage from "./IncidentPage";

const XSS = '<script>window.__pwned = 1</script>';
const base = {
  id: 7, symptom: "checkout returns errors", affected_service: "flask-test-app", environment: "production", source: "manual, dashboard",
  state: "AwaitingApproval", proposed_priority: "P1", verified_priority: "P1", current_stage: "checkpoint 2", paused_reason: null,
  created_at: "2026-12-07T17:22:00Z", waiting_on: "checkpoint 2", live: false,
};
const gate = (passed: boolean, output: string) => ({ passed, output, timed_out: false, exit_code: passed ? 0 : 1 });
const data = () => ({
  incident: { ...base } as Record<string, unknown>,
  measures: { token_cap: 120000, model_calls: { tokens: 61400, by_stage: { "hypotheses and priority": { tokens: 25100 }, "write fix": { tokens: 26500 } } } },
  checkpoint: null as unknown,
  evidence: [
    { id: 1, source: "render_logs", query: "logs", queried_at: "2026-12-07T17:14:00Z", link: "https://dashboard.render.com/web/srv/logs", body: `KeyError ${XSS}`, missing: false, missing_reason: null },
    { id: 2, source: "render_deploys", query: "deploys", queried_at: "2026-12-07T17:12:00Z", link: "https://dashboard.render.com/web/srv/events", missing: false, missing_reason: null,
      body: "d3 status=live trigger=api commit=a82f6c3aaaa msg='Read gateway URL strictly' created=2026-12-07T17:12:00Z started=x finished=y\n" +
            "d2 status=live trigger=api commit=4e1d07bbbbb msg='Add order totals cache' created=2026-12-07T16:40:00Z started=x finished=y\n" +
            "d1 status=deactivated trigger=api commit=c09b5e2cccc msg='Bump Flask' created=2026-12-06T10:00:00Z started=x finished=y" },
    { id: 3, source: "github_diff", query: "compare", queried_at: "2026-12-07T17:23:00Z", link: "https://github.com/acme/app/compare/4e1d07bbbbb...a82f6c3aaaa", missing: false, missing_reason: null,
      body: JSON.stringify({ base: "4e1d07bbbbb", head: "a82f6c3aaaa", ahead_by: 1, files: [{ filename: "app/payments.py", status: "modified", additions: 1, deletions: 1, patch: `-    gateway = os.environ.get("X")\n+    gateway = os.environ["X"]\n+${XSS}` }] }) },
    { id: 4, source: "render_metrics", query: null, queried_at: "2026-12-07T17:23:00Z", link: null, body: null, missing: true, missing_reason: "free tier" },
  ],
  deploys: [] as unknown[],
  hypotheses: [
    { id: 11, statement: "Deploy removed the default -> KeyError -> 500", supporting: [1, 3], contradicting: [], confidence: "high", test_plan: "unset the key and call checkout", status: "confirmed", rank: 1,
      deciding_checks: [{ check: "errors on the previous deploy?", answer: "no", evidence: [1] }], status_reason: null },
    { id: 12, statement: "Gateway outage", supporting: [1], contradicting: [3], confidence: "low", test_plan: "ping the gateway", status: "refuted", rank: 2,
      deciding_checks: [{ check: "did the failure start at the failing deploy?", answer: "yes", evidence: [] }], status_reason: "3 attempts without passing the three gates (looping without progress)" },
  ] as unknown[],
  tests: [
    { id: 21, incident_id: 7, hypothesis_id: 11, branch: "fix/inc-7-11", stop_reason: null, attempts: [
      { id: 31, attempt_number: 1, commit_sha: "71b0e44aaaa", diff: `+ first\n${XSS}`, test_output: "", outcome_reason: "failed gate(s): repro_flips",
        gate_results: { passed: false, tamper: [], gates: { repro_flips: gate(false, `Expected 200, got 500 ${XSS}`), existing_suite: gate(true, "38 passed"), build: gate(true, "ok") } } },
      { id: 32, attempt_number: 2, commit_sha: "9f3c2a1bbbb", diff: "+ second", test_output: "", outcome_reason: "all three gates passed",
        gate_results: { passed: true, tamper: [], gates: { repro_flips: gate(true, "1 passed"), existing_suite: gate(true, "38 passed"), build: gate(true, "ok") } } },
    ] },
    { id: 22, incident_id: 7, hypothesis_id: 12, branch: "fix/inc-7-12", stop_reason: "3 attempts without passing the three gates (looping without progress)", attempts: [
      { id: 33, attempt_number: 1, commit_sha: "aaa1111", diff: "", test_output: "", outcome_reason: "failed gate(s): build",
        gate_results: { passed: false, tamper: [], gates: { build: gate(false, "boom") } } },
    ] },
  ] as unknown[],
  calls: [
    { id: 1, stage: "hypotheses and priority", tokens: 18200, duration_ms: 41000, attempts: 2, outcome: "ok" },
    { id: 2, stage: "write fix", tokens: 12600, duration_ms: 108000, attempts: 1, outcome: "schema error" },
  ],
  timeline: [
    { source: "timeline", at: "2026-12-07T17:22:00Z", actor: "platform", action: "acknowledge", input_summary: null, output_summary: null, evidence_links: [], stage: "acknowledge", reason: null, status: "ok" },
    { source: "timeline", at: "2026-12-07T17:23:00Z", actor: "platform", action: "evidence gathered", input_summary: null, output_summary: null,
      evidence_links: ["https://github.com/acme/app/compare/a...b", "https://evil.example/x", "javascript:alert(1)", 1], stage: "gather evidence", reason: "partial: metrics", status: "partial" },
    { source: "timeline", at: "2026-12-07T17:24:00Z", actor: "model", action: `note ${XSS}`, input_summary: null, output_summary: null, evidence_links: [], stage: "test", reason: null, status: "failed" },
  ],
});

let d: ReturnType<typeof data>;
let calls: { url: string; method: string; body?: any }[];
let failPath: string | null;
let postReply: { status: number; body: unknown };
const json = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status }));

beforeEach(() => {
  d = data();
  calls = [];
  postReply = { status: 200, body: { ok: true } };
  failPath = null;
  (window as any).__pwned = undefined;
  vi.stubGlobal("fetch", (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(init.body as string) : undefined });
    if (method === "POST") return json(postReply.status, postReply.body);
    if (failPath && url.endsWith(failPath)) return json(500, { error: "internal error" });
    const m = url.match(/^\/api\/incidents\/7(\/.*)?$/);
    if (!m) return json(404, { error: "not found" });
    switch (m[1]) {
      case undefined: return json(200, d.incident);
      case "/evidence": return json(200, d.evidence);
      case "/deploys": return json(200, d.evidence.filter((e) => e.source === "render_deploys"));
      case "/hypotheses": return json(200, d.hypotheses);
      case "/attempts": return json(200, d.tests);
      case "/model-calls": return json(200, d.calls);
      case "/measures": return json(200, d.measures);
      case "/checkpoint": return d.checkpoint ? json(200, d.checkpoint) : json(404, { error: "not found" });
      case "/timeline/export": return json(200, { incident_id: 7, entries: d.timeline });
    }
    return json(404, { error: "not found" });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (view?: string, pollMs = 60000) => {
  render(<IncidentPage id={7} pollMs={pollMs} />);
  await screen.findByText("checkout returns errors");
  if (view) fireEvent.click(screen.getByRole("tab", { name: view }));
};
const posts = () => calls.filter((c) => c.method === "POST");

describe("header (FR-22)", () => {
  it("shows state, Priority, the stage tracker with the current stage, and tokens against the cap", async () => {
    await open();
    expect(screen.getByText("Awaiting approval")).toBeTruthy();
    expect(screen.getByText("P1 · verified")).toBeTruthy();
    const stages = within(screen.getByLabelText("Stages"));
    expect(stages.getByText("checkpoint 2").getAttribute("aria-current")).toBe("step");
    expect(stages.getByText("reproduce").getAttribute("aria-current")).toBeNull();
    expect(stages.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("10");
    const tokens = within(screen.getByLabelText("Tokens"));
    expect(tokens.getAllByText("61k").length).toBeGreaterThan(0);
    expect(tokens.getByText("used of 120k")).toBeTruthy();
    expect(tokens.getByText("hypotheses and priority: 25k")).toBeTruthy();
    expect(tokens.getByText("write fix: 27k")).toBeTruthy();
    expect(screen.queryByText(/^Paused:/)).toBeNull();
  });

  it("shows a proposed Priority, the Paused reason and the 80% warning", async () => {
    Object.assign(d.incident, { state: "Paused", verified_priority: null, paused_reason: "token cap reached", current_stage: "write fix" });
    d.measures.model_calls.tokens = 100000;
    await open();
    expect(screen.getByText("P1 · proposed")).toBeTruthy();
    expect(screen.getByText("Paused: token cap reached")).toBeTruthy();
    expect(screen.getByText("80% of the cap")).toBeTruthy();
  });

  it("offers no manual pause, resume, deploy, merge or Render action", async () => {
    await open();
    expect(screen.queryByRole("button", { name: /pause|resume|deploy|merge|render/i })).toBeNull();
  });
});

describe("cancel (FR-15)", () => {
  it("warns it cannot be undone, then posts person, reason and keep/delete", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Cancel incident" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(within(dlg).getByText(/cannot be undone/)).toBeTruthy();
    expect(posts()).toHaveLength(0);
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Your name/ }), { target: { value: "Siddharth" } });
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Reason/ }), { target: { value: "wrong service" } });
    fireEvent.click(within(dlg).getByRole("radio", { name: "Delete Fix branch" }));
    fireEvent.click(within(dlg).getAllByRole("button", { name: "Cancel incident" }).at(-1)!);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ url: "/api/incidents/7/cancel", body: { person: "Siddharth", reason: "wrong service", keep_branch: false } });
  });

  it("asks for a reason first and keeps the dialog open on an API error", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Cancel incident" }));
    const dlg = await screen.findByRole("alertdialog");
    fireEvent.click(within(dlg).getAllByRole("button", { name: "Cancel incident" }).at(-1)!);
    await within(dlg).findByText(/name and a reason are required/);
    expect(posts()).toHaveLength(0);
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Your name/ }), { target: { value: "S" } });
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Reason/ }), { target: { value: "r" } });
    postReply = { status: 409, body: { error: "cannot cancel a Recovered incident" } };
    fireEvent.click(within(dlg).getAllByRole("button", { name: "Cancel incident" }).at(-1)!);
    await within(dlg).findByText("cannot cancel a Recovered incident");
    expect(posts()[0].body).toMatchObject({ keep_branch: true });
  });

  it.each(["FixApproved", "FixRejected", "Recovered", "Cancelled"])("is not offered in %s", async (state) => {
    d.incident.state = state;
    await open();
    expect(screen.queryByRole("button", { name: "Cancel incident" })).toBeNull();
  });
});

describe("commit view (FR-23)", () => {
  it("marks the failing and last good deploys with SHA, time and links, and shows the diff", async () => {
    await open("Commit");
    const failing = screen.getByTestId("deploy-d3");
    expect(within(failing).getByText("Failing")).toBeTruthy();
    expect(within(failing).getByText("a82f6c3")).toBeTruthy();
    expect(within(failing).getByRole("link", { name: "Render" }).getAttribute("href")).toBe("https://dashboard.render.com/web/srv/events");
    expect(within(failing).getByRole("link", { name: "Commit" }).getAttribute("href")).toBe("https://github.com/acme/app/commit/a82f6c3aaaa");
    expect(within(screen.getByTestId("deploy-d2")).getByText("Last good")).toBeTruthy();
    expect(within(screen.getByTestId("deploy-d1")).getByText("Older")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open diff on GitHub" }).getAttribute("href")).toBe("https://github.com/acme/app/compare/4e1d07bbbbb...a82f6c3aaaa");
    expect(screen.getByText("app/payments.py")).toBeTruthy();
    expect(screen.getByText(/gateway = os.environ\["X"\]/, { selector: "span.add" })).toBeTruthy();
  });
});

describe("commit view edge cases", () => {
  it("marks Last good by position when both deploys share a sha (config-only regression)", async () => {
    const dep = d.evidence.find((e) => e.source === "render_deploys")!;
    dep.body = "d3 status=live trigger=api commit=a82f6c3aaaa msg='Change env' created=2026-12-07T17:12:00Z started=x finished=y\n" +
      "d2 status=live trigger=api commit=a82f6c3aaaa msg='Initial' created=2026-12-07T16:40:00Z started=x finished=y";
    d.evidence.find((e) => e.source === "github_diff")!.body = "same commit a82f6c3aaaa on both deploys; the change between them is not in git (trigger: api)";
    await open("Commit");
    expect(within(screen.getByTestId("deploy-d3")).getByText("Failing")).toBeTruthy();
    expect(within(screen.getByTestId("deploy-d2")).getByText("Last good")).toBeTruthy();
  });

  it("says the diff is truncated and links to GitHub when the JSON is cut off", async () => {
    d.evidence.find((e) => e.source === "github_diff")!.body = '{"base": "4e1d07bbbbb", "head": "a82f6c3aaaa", "ahead_by": 1, "files": [{"filename": "app/pay';
    await open("Commit");
    expect(screen.getByText(/Diff truncated, open on GitHub/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open diff on GitHub" }).getAttribute("href")).toContain("/compare/4e1d07bbbbb...a82f6c3aaaa");
    expect(screen.getByText("4e1d07b → a82f6c3")).toBeTruthy();
  });

  it("builds a commit link only for a valid sha", async () => {
    const dep = d.evidence.find((e) => e.source === "render_deploys")!;
    dep.body = dep.body!.replace("commit=a82f6c3aaaa", "commit=../../evil");
    await open("Commit");
    expect(within(screen.getByTestId("deploy-d3")).queryByRole("link", { name: "Commit" })).toBeNull();
  });
});

describe("hypotheses view (FR-24)", () => {
  it("shows every FR-06 field, the rank, deciding checks and why", async () => {
    await open("Hypotheses");
    const h1 = within(screen.getByRole("article", { name: "Hypothesis H11" }));
    expect(h1.getByText("Confirmed")).toBeTruthy();
    expect(h1.getByText(/confidence high · rank 1/)).toBeTruthy();
    expect(h1.getByText(/Deploy removed the default/)).toBeTruthy();
    expect(h1.getByText(/Supporting:/).textContent).toContain("evidence 1, evidence 3");
    expect(h1.getAllByRole("link", { name: "evidence 1" }).map((a) => a.getAttribute("href"))).toEqual(Array(2).fill("https://dashboard.render.com/web/srv/logs"));
    expect(h1.getByText(/Test: unset the key/)).toBeTruthy();
    expect(h1.getByText(/errors on the previous deploy\?/).textContent).toContain("no");
    const h2 = within(screen.getByRole("article", { name: "Hypothesis H12" }));
    expect(h2.getByText("Refuted")).toBeTruthy();
    expect(h2.getByText(/Contradicting:/).textContent).toContain("evidence 3");
    expect(h2.getByText(/Why refuted: 3 attempts/)).toBeTruthy();
  });

  it.each(["inconclusive", "model_output_unusable"])("shows the %s checkpoint result with missing evidence and what would settle it", async (outcome) => {
    d.checkpoint = { checkpoint: 1, outcome, missing: ["render_metrics: free tier"], needed: ["app logs from before the deploy"] };
    d.hypotheses = [{ ...(d.hypotheses[0] as object), status: "proposed", status_reason: "inconclusive: not confirmed" }];
    await open("Hypotheses");
    const alert = within(screen.getByRole("alert"));
    expect(alert.getByText(outcome === "inconclusive" ? /Inconclusive: no cause/ : /Model output unusable/)).toBeTruthy();
    expect(alert.getByText(/Missing evidence: render_metrics: free tier/)).toBeTruthy();
    expect(alert.getByText(/What would settle it: app logs from before the deploy/)).toBeTruthy();
    expect(screen.getByText("Escalated")).toBeTruthy();
    expect(screen.getByText(/Why escalated: inconclusive: not confirmed/)).toBeTruthy();
  });
});

describe("attempts view (FR-25)", () => {
  it("shows tests side by side with attempts, SHA, gates, output, diff and retry or stop reason", async () => {
    await open("Attempts");
    const t1 = within(screen.getByLabelText("Hypothesis test H11"));
    const a1 = within(t1.getByLabelText("Attempt 1"));
    expect(a1.getByText("71b0e44")).toBeTruthy();
    expect(a1.getByText("1 failing test flips: failed")).toBeTruthy();
    expect(a1.getByText("2 existing suite: passed")).toBeTruthy();
    expect(a1.getByText("3 build: passed")).toBeTruthy();
    expect(a1.getByText(/Retry reason: failed gate\(s\): repro_flips/)).toBeTruthy();
    expect(a1.getByText(/Expected 200, got 500/)).toBeTruthy();
    expect(a1.getByText("+ first")).toBeTruthy();
    const a2 = within(t1.getByLabelText("Attempt 2"));
    expect(a2.getByText(/Result: all three gates passed/)).toBeTruthy();
    const t2 = within(screen.getByLabelText("Hypothesis test H12"));
    expect(t2.getByText(/Stopped: 3 attempts/)).toBeTruthy();
    expect(t2.getByText("1 failing test flips: not run")).toBeTruthy();
    expect(t2.getByText("3 build: failed")).toBeTruthy();
    expect(t2.getByText(/Stop reason: failed gate\(s\): build/)).toBeTruthy();
  });

  it("lists model calls with stage, tokens, duration, retries and outcome", async () => {
    await open("Attempts");
    const row = screen.getByText("hypotheses and priority", { selector: "td" }).closest("tr")!;
    expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["hypotheses and priority", "18k", "41s", "1", "ok"]);
    const row2 = screen.getByText("write fix", { selector: "td" }).closest("tr")!;
    expect(within(row2).getAllByRole("cell").map((c) => c.textContent)).toEqual(["write fix", "13k", "1m 48s", "0", "schema error"]);
  });
});

describe("timeline (FR-27)", () => {
  it("lists entries in order with actor, stage, status and http(s) evidence links only", async () => {
    await open("Timeline");
    const items = within(screen.getByLabelText("Timeline")).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0].textContent).toContain("acknowledge");
    expect(items[1].textContent).toContain("platform · gather evidence");
    expect(items[1].textContent).toContain("partial");
    expect(within(items[1]).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["https://github.com/acme/app/compare/a...b", "https://dashboard.render.com/web/srv/logs"]);
    expect(items[1].textContent).not.toContain("evil.example");
    expect(items[1].textContent).not.toContain("javascript:");
  });

  it("exports GET /timeline/export as a JSON download", async () => {
    const blobs: Blob[] = [];
    URL.createObjectURL = (b: Blob | MediaSource) => (blobs.push(b as Blob), "blob:x");
    URL.revokeObjectURL = () => {};
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await open("Timeline");
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(calls.some((c) => c.url === "/api/incidents/7/timeline/export")).toBe(true);
    expect(JSON.parse(await new Promise<string>((ok) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.readAsText(blobs[0]); }))).toMatchObject({ incident_id: 7 });
    click.mockRestore();
  });

  it.each(["FixApproved", "FixRejected", "Inconclusive"])("offers Mark recovered in %s and posts the person", async (state) => {
    d.incident.state = state;
    await open("Timeline");
    fireEvent.click(screen.getByRole("button", { name: "Mark recovered" }));
    const dlg = await screen.findByRole("alertdialog");
    fireEvent.change(within(dlg).getByRole("textbox", { name: /Your name/ }), { target: { value: "Siddharth" } });
    fireEvent.click(within(dlg).getAllByRole("button", { name: "Mark recovered" }).at(-1)!);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ url: "/api/incidents/7/recovered", body: { person: "Siddharth" } });
  });

  it.each(["Queued", "Investigating", "AwaitingPriority", "Fixing", "AwaitingApproval", "Paused", "Recovered", "Cancelled", "Stopped"])("does not offer Mark recovered in %s", async (state) => {
    d.incident.state = state;
    await open("Timeline");
    expect(screen.queryByRole("button", { name: "Mark recovered" })).toBeNull();
  });
});

describe("polling (AC-19)", () => {
  it("builds the Timeline from the export, decision rows included", async () => {
    d.timeline.push({ source: "decision", at: "2026-12-07T17:40:00Z", actor: "Siddharth", action: "approve", input_summary: null, output_summary: null, evidence_links: [], stage: "checkpoint 2", reason: "looks right", status: "decided" });
    await open("Timeline");
    const row = screen.getByText("approve").closest("li")!;
    expect(row.textContent).toContain("decision by Siddharth");
    expect(row.textContent).toContain("decided");
    expect(row.textContent).toContain("looks right");
    expect(calls.some((c) => c.url === "/api/incidents/7/timeline")).toBe(false);
  });

  it("treats a 404 on /measures as no measures and still shows the page", async () => {
    d.measures = null as never;
    const f = globalThis.fetch;
    vi.stubGlobal("fetch", (u: string, i?: RequestInit) => (u.endsWith("/measures") ? json(404, { error: "not found" }) : f(u, i)));
    await open();
    expect(within(screen.getByLabelText("Tokens")).getByText("used")).toBeTruthy();
  });

  it("keeps the last good data and shows an error when one sub-request fails", async () => {
    await open("Hypotheses", 40);
    await screen.findByText(/Deploy removed the default/);
    failPath = "/hypotheses";
    await screen.findByText(/Cannot reach the API/);
    expect(screen.getByText(/Deploy removed the default/)).toBeTruthy();
    expect(screen.getByText("checkout returns errors")).toBeTruthy();
  });

  it("updates the header and views without a reload", async () => {
    await open("Timeline", 40);
    expect(screen.queryByText("Fix approved")).toBeNull();
    d.incident.state = "FixApproved";
    d.timeline.push({ source: "timeline", at: "2026-12-07T17:50:00Z", actor: "you", action: "approved the Fix", input_summary: null, output_summary: null, evidence_links: [], stage: "checkpoint 2", reason: null, status: "ok" });
    d.measures.model_calls.tokens = 70000;
    await screen.findByText("approved the Fix");
    expect((await screen.findAllByText("Fix approved")).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Mark recovered" })).toBeTruthy();
    expect(screen.getAllByText("70k").length).toBeGreaterThan(0);
  });
});

describe("untrusted text", () => {
  it.each([
    ["Evidence"],
    ["Commit"],
    ["Attempts", `+ first\n${XSS}`],
    ["Timeline"],
  ])("shows <script> in the %s view as literal text and creates no script element", async (view) => {
    await open(view);
    const hits = screen.getAllByText((_, el) => !!el && el.children.length === 0 && (el.textContent ?? "").includes("<script>window.__pwned = 1</script>"));
    expect(hits.length).toBeGreaterThan(0);
    expect(document.querySelector("script")).toBeNull();
    expect(document.body.innerHTML).not.toContain("<script>");
    expect((window as any).__pwned).toBeUndefined();
  });

  it("never links a non-http(s) URL", async () => {
    d.evidence[0].link = "javascript:alert(1)";
    d.evidence[1].link = "https://evil.example/x";
    (d.hypotheses[0] as any).supporting = [1, 2];
    await open("Hypotheses");
    expect(screen.getAllByText("evidence 1").every((e) => e.tagName !== "A")).toBe(true);
    expect(screen.getAllByText("evidence 2").length).toBeGreaterThan(0);
    expect(screen.getAllByText("evidence 2").every((e) => e.tagName !== "A")).toBe(true);
    expect(document.querySelector('a[href*="evil.example"]')).toBeNull();
    expect(document.querySelector('a[href^="javascript:"]')).toBeNull();
  });
});
