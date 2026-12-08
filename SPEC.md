# Product specification — ai-sre-mvp

> Status: draft. A coding agent must not implement product code until this specification is approved through Genesis.

Owner: Siddharth PG. Built from the AI SRE worksheet's Layers 1–4 (repository `SRE_Agent`: Artifacts 1–4, `GLOSSARY.md`) and the MVP design in `SRE_Agent/.agents/artifacts/ai-sre-mvp/` (request, research, and technical design `04-tdd-ai-sre-mvp.md`, decisions 1–12). Requirement IDs keep Artifact 4's numbers (FR-01, NFR-02, …), so each can be traced back; FR-17 onward and NFR-20 onward are new in the MVP design. Terms in **bold** are defined in `SRE_Agent/GLOSSARY.md`.

## Problem

On-call engineers lose most of their incident time finding the cause of a failure. The evidence is scattered across logs, deployment history and code, and every incident is investigated by hand from scratch. A wrong diagnosis leaves the issue unresolved and can add a new regression.

The MVP shows one working path for a Python web application:
- An engineer raises an **Incident**.
- The AI SRE gathers evidence, proposes a **Priority** and forms hypotheses.
- The engineer verifies the **Priority**.
- The AI SRE reproduces the failure in a **Sandbox**, writes a tested **Fix** on a **Fix branch**, and presents the full trace from evidence to cause to change to tests.
- The engineer approves or rejects it.

The platform never merges or deploys. The MVP's aim is to show that this path works end to end. It does not measure speed or accuracy (limitation D32).

## Users

- **On-call engineer** (primary user):
  - raises **Incidents** from the **Engineer dashboard**
  - verifies the **Priority** (checkpoint 1)
  - reviews and approves or rejects the **Fix** (checkpoint 2)
  - merges and deploys outside the platform
  - marks the **Incident** recovered

  In the first version, any engineer able to review the **Fix** may approve it. In the MVP the builder plays this role.
- **Stand-in client.** A Flask test application deployed by hand on Render plays an **Organization's** production service. It is not part of the AI SRE.
- **Affected parties.** The users of the failing service, and the engineer's time spent at night and away from planned work.

## Functional requirements

- FR-01: After an engineer raises an **Incident**, the platform runs these stages in order: acknowledge; create the **Incident record**; queue the **Incident** when two are already active; gather evidence; form hypotheses and propose a **Priority**; checkpoint 1; reproduce the failure in a **Sandbox**; write the **Fix** on a **Fix branch**; test it; rework on feedback; checkpoint 2. No **Sandbox** work starts before checkpoint 1 is recorded. When no **Fix** can be made, it escalates instead. The platform's work ends at checkpoint 2.
- FR-02: An engineer can raise an **Incident** from the **Engineer dashboard**, the command line or the HTTP API. Until a monitoring system is connected, this is the only way an **Incident** arrives (D30).
- FR-04: When the engineer raises an **Incident**, they type only the symptom, in their own words (for example, "checkout returns errors"). The other fields are filled in as follows:
  - **Organization:** the MVP's single **Organization**.
  - **Environment:** defaults to production.
  - **Detection time:** defaults to now; the engineer can change it.
  - **Source:** where the report came from, set to "manual, dashboard". Not the cause.
  - **Affected service:** optional. It defaults to the single registered Flask service, and the platform works out the actual service and component from the evidence.

  A request without a symptom is rejected with the field named. The platform never guesses a symptom. *(Changed from Artifact 4 FR-04, which assumed monitoring alerts would supply these fields; D30.)*
- FR-05: Evidence is gathered by a fixed step through read-only adapters, in parallel and with timeouts. The sources are Render logs, Render deploys (with commit and time), Render metrics where the free tier allows, and the GitHub diff between the last good and the failing commit. Each item is masked, then stored with its source, query, time and link. Partial results are accepted, and missing sources are listed. The model receives only stored, masked evidence.
- FR-06: Each hypothesis has an ID, a statement (cause → mechanism → symptom), supporting evidence with links, contradicting evidence, a confidence, a confirming or refuting test, and a status (proposed, testing, confirmed or refuted). Hypotheses are ranked by likelihood, separately from the **Priority**.
- FR-07: The platform moves from the symptom to an area, then to specific hypotheses, starting from the deploy diff. No hypothesis exists without cited evidence. The diagnosis is the hypothesis confirmed by reproducing the failure in the **Sandbox**.
- FR-08: Hypotheses are ordered by evidence quality, strong contradictions and symptom coverage. Predefined deciding checks (for example, "errors on the previous deploy?") run before any **Sandbox** test, and their results are recorded.
- FR-09: When no cause is established, the platform states "inconclusive" and gives every hypothesis a status with its evidence. It lists the missing evidence and what would settle it, creates no **Fix branch**, and escalates to the engineer in the dashboard.
- FR-10: Before changing code, the platform writes a failing test that reproduces the production error and confirms it fails. The change is minimal, within the **Incident's** scope, and in Python. Commits go only to the **Fix branch**, and every changed line links to its hypothesis and evidence.
- FR-11: A **Fix** reaches checkpoint 2 only if three gates pass on the same commit in its **Sandbox**:
  1. The failing test fails without the **Fix** and passes with it.
  2. The existing test suite passes.
  3. The build passes: dependencies install, the code compiles, and the app imports and starts.

  A failed gate counts as one attempt. A hypothesis gets at most 3 **Fix** attempts; after that it counts as looping without progress and is refuted or escalated.
- FR-12: The review in the **Engineer dashboard** shows the full trace (evidence → cause → change → tests) with links, the **Fix branch** and commit, the diff, the test results, and the steps to reproduce the tests. The engineer can approve, reject or request changes. An approval carries the commit the engineer saw, and is accepted only if it matches the tested commit. A later commit voids it.
- FR-13: On approval, the platform:
  1. checks that the approval is valid (FR-12, NFR-17) and matches the tested commit
  2. records who approved and when
  3. throws away the **Sandbox**
  4. shows the **Fix branch** and commit for the engineer to merge and deploy

  The **Incident** becomes **Fix approved**. The platform never opens a pull request, merges or deploys in the MVP.
- FR-15: The engineer may cancel at any time, after a warning that cancelling cannot be undone. All work stops, the **Sandbox** is thrown away, and the engineer chooses to keep or delete the **Fix branch**. The record keeps all work so far, plus who cancelled, when and why. The state becomes **Cancelled** and cannot be resumed.
- FR-16: Every action is recorded in an append-only, exportable timeline with timestamp, actor, input and output, evidence links and status, including the reason for anything discarded. Human decisions and test-reproduction steps are included. An attempt to edit an entry is refused.
- FR-17: The platform proposes a **Priority** on a four-level scale, with a reason and cited evidence for each input: kind of failure, error rate, failing endpoints, critical path, trend.
  - P1: complete outage, or a critical path failing for most users.
  - P2: partial outage, or severe slowness.
  - P3: minor, a workaround exists, or mild slowness.
  - P4: cosmetic or no user impact.

  At checkpoint 1 the engineer accepts, changes the level, marks the **Incident** as noise, or marks it not fixable (for example, an external service is down). Noise and not fixable stop the **Incident** before any **Fix** work. The scale's wording lives in configuration.
- FR-18: On rejection, the platform records who rejected and why, throws away the **Sandbox**, and asks whether to keep or delete the **Fix branch**. The **Incident** becomes **Fix rejected** and the engineer takes over. A rejection never sends the **Incident** back to the hypotheses.
- FR-19: After **Fix approved** or **Fix rejected**, the engineer can **Mark recovered** in the dashboard. The platform records who and when and sets the **Incident** to **Recovered**. It does not verify recovery itself.
- FR-20: The **Engineer dashboard** lists **Incidents** with their state and shows each **Incident's** evidence, hypotheses, timeline and pending checkpoints. It also shows notifications: received, checkpoint waiting, **Paused**, escalated, inconclusive and token-cap warnings. Notifications appear in the dashboard only; the engineer is assumed to be watching it (P5a).
- FR-21: The incident list (dashboard screen S1) shows every **Incident** with its ID, service, symptom, state, **Priority**, current stage, time raised, what it is waiting on, and a live marker on running **Incidents**. It can be filtered by state, and it raises a new **Incident** through a form where the engineer types the symptom; the other FR-04 fields are prefilled.
- FR-22: The incident page header (S2) shows the state, the **Priority**, a stage tracker of the FR-01 stages with the current one highlighted, tokens used against the cap, any **Paused** reason, and the Cancel action (FR-15).
- FR-23: The Commit view (S2) shows Render's deploy list with the failing deploy and the last good deploy marked, each with its commit SHA, time and a link. It also shows the GitHub diff between those two commits.
- FR-24: The Hypotheses view (S2) shows each hypothesis with every FR-06 field and its rank, plus the deciding checks with their results. A confirmed, refuted or escalated hypothesis shows why.
- FR-25: The Attempts view (S2) shows every **Hypothesis test**, with up to 2 running side by side. Each shows its **Fix** attempts (1 to 3), and each attempt shows its commit SHA, its diff, the three gate results with test output, and the reason for the next retry or the stop. Model calls are listed with stage, tokens, duration, retries and outcome.
- FR-26: Checkpoint 1 (S3) shows the proposed **Priority** with its reason and the evidence for each input, and offers accept, change level, noise and not fixable. Checkpoint 2 (S4) shows the full trace (evidence → cause → change → tests), the **Fix branch** and commit, the diff, the gate results and the reproduction steps. It offers approve (sending the commit shown), reject (with a reason and keep or delete the **Fix branch**) and request changes (with a comment). Neither checkpoint auto-approves, auto-denies, or offers an "always allow" option.
- FR-27: The Timeline view (S2) shows the FR-16 timeline in order, with actor, stage, status and evidence links, and offers an export. After **Fix approved** or **Fix rejected**, the incident page offers **Mark recovered** (FR-19).

## Non-functional requirements

- NFR-02: After each stage the worker saves a checkpoint to PostgreSQL. Workers claim jobs with a row lock and send heartbeats, and a job whose heartbeat goes stale is requeued. A resumed **Incident** skips checkpointed stages, so no completed stage re-runs, no second **Fix branch** appears, and no duplicate notification is sent.
- NFR-03: When PostgreSQL is unavailable, investigations **Pause** at their next checkpoint. No step with side effects runs (no **Fix branch** writes, no checkpoint requests), and work resumes from the last saved checkpoint.
- NFR-05: Hard ceilings always apply: a timeout on each step, and CPU, memory and time caps on each **Sandbox**. Their values are set at implementation (U13). The MVP has no **Investigation limit**, because no **Human baseline** exists (D32).
- NFR-06: Spend is counted in tokens per **Incident** and per stage, as reported by the Claude Agent SDK. A warning appears in the dashboard at 80% of the token cap; at the cap the **Incident** **Pauses** and asks the engineer. Spend never exceeds the cap by more than one model call. The cap value is set by calibration (U17).
- NFR-07: Each **Incident** has its own context, evidence and records; zero evidence from one **Incident** appears in another's record. A higher-**Priority** **Incident** moves ahead only after checkpoint 1. The running **Incident** nearest a checkpoint stops there and waits at the front of the queue, **Paused** for capacity.
- NFR-08: Credentials and personal data are masked before anything is stored and before anything is sent to the model. Every evidence item passes three rules:
  1. **Key names.** A value whose key looks like a secret (`*SECRET*`, `*TOKEN*`, `*PASSWORD*`, `*KEY*`, or similar) is replaced by a short fingerprint. The engineer can see that a value changed without seeing it.
  2. **Credential formats.** Known formats are masked: GitHub tokens, API keys, bearer tokens and JWTs, passwords inside connection strings, and private-key blocks.
  3. **Personal data.** Email addresses, phone numbers and card numbers are masked.

  The exact pattern list is written in the masking build task, with AC-7 as its gate.
- NFR-11: For any **Incident**, the platform exposes, live and afterwards:
  - the start and end of each stage, and the current stage and action
  - model call count, durations and tokens
  - tool calls, including storage reads and writes
  - what it is waiting on
  - queue time
  - time **Paused** against time working
- NFR-12: Every call to Render, GitHub or the model has a timeout and a few retries with backoff. A circuit breaker stops calls to a failing dependency. The platform carries on with what works, states the degradation in the **Incident record**, and **Pauses** and notifies when a step cannot continue. It never reports progress it is not making, and never modifies its own dependencies or code.
- NFR-13: Intake answers "accepted" with an **Incident** ID without waiting for the investigation. Target p95 ≤ 1 s (A4 QR-01; a target, not measured in the MVP, D32).
- NFR-14: A queued **Incident's** job is available to a worker promptly after intake. Target p95 ≤ 1 s (A4 QR-02; not measured in the MVP).
- NFR-15: Model-call timeouts are ≤ 60 s for short calls and ≤ 5 min for long reasoning or coding calls. When exceeded: one retry, then **Pause** and notify (A4 QR-03).
- NFR-16: Malformed model output gets 2 attempts: the original, plus a retry stating the error. Then the step escalates. Provider errors, including reaching the plan's usage limit, get about 3 attempts with backoff, then **Pause** and notify (A4 QR-04).
- NFR-17: An approval request is voided by a new deploy of the service, a stale **Fix branch**, or new evidence. Reminders appear in the dashboard while it waits. The time-based expiry from A4 QR-05 waits for a **Human baseline** (D32).
- NFR-18: At most 2 **Incidents** are active per **Organization**, and at most 2 **Hypothesis tests** run in parallel per **Incident**. Above a cap, work queues (A4 QR-07).
- NFR-20: On Render the AI SRE only reads logs, deploys and metrics. It never triggers deploys or changes settings, even though its API key could. On GitHub it reads code and writes only to **Fix branches**. This is enforced in layers:
  1. **GitHub token.** A fine-grained token limited to the one test repository.
  2. **GitHub ruleset on `main`.** Direct pushes to `main` are blocked, with no bypass.
  3. **Render adapter allowlist.** The adapter knows only a fixed list of GET requests (logs, deploys, metrics). Any other method or path is refused in code before it is sent, because Render API keys cannot be limited to reading.
  4. **Push allowlist.** Platform code pushes only to branches named `fix/*`.
  5. **Model access (NFR-22).** The model never holds a token: it gets no Bash, no web, and no credentials in its environment.
  6. **Sandbox (NFR-21).** The **Sandbox** has no network and no mounted credentials.

  Every outgoing call is logged, and AC-18 checks the log against the allowlists.
- NFR-21: Each **Hypothesis test** runs in its own Docker container on its own git worktree (one clone; no full copy). The container has no network access, CPU and memory caps, and a time limit. It is removed, together with the worktree, at checkpoint 2 or on cancel.
- NFR-22: Every model call goes through one platform function (`call_model`), which enforces NFR-06, NFR-15 and NFR-16, validates output against the stage's schema, and records the call in the timeline. Allowed model tools by stage:
  - Hypotheses, **Priority** and deciding checks: no tools.
  - Writing the failing test and the **Fix**: Read and Edit, limited to that **Hypothesis test's** worktree. A pre-tool-use check refuses any path outside the worktree and enforces NFR-24.
  - Never Bash or web access. Tests run only in the **Sandbox**, started by the platform.
- NFR-24: Tests are read-only to the model while it writes a **Fix**:
  1. The model writes the new reproduction test. The platform runs it, confirms that it fails, and locks it by recording its hash.
  2. While the **Fix** is written, a pre-tool-use check in the Agent SDK refuses edits to any existing test file and to the locked test.
  3. At gate time the platform checks that no test file was changed, deleted or skipped. If one was, the attempt fails.

  If an existing test is genuinely wrong, the platform escalates to the engineer instead of editing it.
- NFR-23: The dashboard refreshes an open **Incident** by polling the API every few seconds (about 3 s), so stage changes, attempts and notifications appear without a reload. Polling is chosen over a streaming connection to keep the MVP simple.

## Constraints

- One codebase runs as two processes, a Python API and a Python worker. PostgreSQL is both the store and the job queue: incidents, jobs, checkpoints and timeline (decisions 1–2).
- The **Engineer dashboard** is a React 19 + TypeScript app (Vite) built from the affectUI component files in `affectui-components/`, and it calls the Python API (decisions 3–4). No Tailwind, `cn()` or shadcn CLI is needed: the components carry their own styles. The command line and HTTP API exist alongside it.
- The AI SRE runs locally: API, worker, PostgreSQL in Docker, the dashboard, and the Docker **Sandboxes**.
- The target is a Flask test application on Render's free tier, with its code in a GitHub repository. The builder deploys and breaks it by hand; its failures count as **Real incidents** (decision 5; A2 2.2, P20). Render is the MVP's only cloud provider.
- Free-tier facts: the app sleeps after 15 minutes idle and takes about a minute to wake. Logs are kept for 7 days on the Hobby plan.
- Model access is the Claude Agent SDK, signed in with the builder's Claude Pro plan; calls draw from the plan's usage limits (decision 10). Production model access is undecided (O5).
- Scope: one **Organization**, Python codebases only, one cloud provider. The platform's work ends at checkpoint 2 (A1 1.5).
- Testing has two tiers (decision 11; A2 2.2 clarified, D31):
  - **Offline:** a fake model at `call_model` (scripted outputs, outputs recorded from earlier live runs, scripted failures) tests the platform's behavior.
  - **Live:** **Real incidents** on the Render test app use the real model.

  No synthetic **Incidents** are used.
- **Build order.** The AI SRE's own safety controls are built as separate, early Genesis tasks, each gated by its acceptance test, before the investigation logic that relies on them:
  - masking (NFR-08, AC-7)
  - read-only adapters and the push allowlist (NFR-20, AC-18)
  - the **Sandbox** and read-only tests (NFR-21, NFR-24, AC-17, AC-22)
- **Dashboard design first.** The **Engineer dashboard** is first designed in Claude's design canvas, covering screens S1–S4, notifications and the states they show. Dashboard coding tasks start only after the builder approves that design (AC-23). Backend tasks do not wait for it.
- Changes to Layers 1–4 made during the design are recorded in their artifacts: D29 (**Engineer dashboard**, notifications in it, P5a), D30 (engineer-raised **Incidents** only), D31 (fake models allowed in offline tests) and D32 (no quantification in the MVP).

## Architecture

This section records the MVP architecture agreed in the design (`04-tdd-ai-sre-mvp.md`, decisions 1–12; flowchart in `diagram-system-design.html`), so it can be looked up later.

### Components

| Component | Responsibility | Technology |
| --- | --- | --- |
| **Engineer dashboard** | The engineer's only interface: raise **Incidents**, watch progress, decide checkpoints, mark recovered | React 19, TypeScript, Vite; affectUI component files copied from `affectui-components/` |
| API process | Validate and record **Incidents**; queue jobs; serve dashboard reads; accept checkpoint decisions, cancel and mark recovered | Python |
| Worker process | Claim jobs and run the FR-01 stages, saving a checkpoint after each; heartbeat | Python (same codebase as the API) |
| PostgreSQL | Store and job queue: **Incidents**, jobs, checkpoints, evidence, hypotheses, attempts, decisions, model calls, append-only timeline, notifications | PostgreSQL in Docker |
| Evidence adapters | Read-only access to Render (logs, deploys, metrics) and GitHub (code, diff); mask before storing | Python, behind one evidence interface |
| `call_model` | The single path to the model: token cap, timeouts, retries, schema validation, allowed tools per stage, timeline record | Python wrapping the Claude Agent SDK (Pro plan) |
| Sandbox runner | One git worktree and one Docker container per **Hypothesis test**; runs the three gates; removes both afterwards | Python driving git and Docker |
| Stand-in client (not part of the AI SRE) | The Flask test app the AI SRE investigates | Flask on Render free tier; code on GitHub |

### Main flow

```mermaid
flowchart LR
  ENG([On-call engineer]) --> DASH[Engineer dashboard]
  DASH -->|HTTP, polling| API[Python API]
  API --> DB[(PostgreSQL)]
  WORKER[Python worker] --> DB
  WORKER -->|read only| RENDER[Render: Flask test app]
  WORKER -->|read; write Fix branch only| GH[(GitHub repo)]
  WORKER --> MODEL[call_model → Claude Agent SDK]
  WORKER --> SB[Docker Sandbox per Hypothesis test]
```

The worker's stage order is FR-01. The full flowchart, including both checkpoints and every end state, is in `diagram-system-design.html` in the design folder.

### Incident states

```mermaid
stateDiagram-v2
  [*] --> Queued: raised (FR-02)
  Queued --> Investigating: worker claims job
  Investigating --> AwaitingPriority: hypotheses + proposed Priority
  AwaitingPriority --> Stopped: noise / not fixable
  AwaitingPriority --> Fixing: Priority verified
  Fixing --> Inconclusive: no hypothesis confirmed (FR-09)
  Fixing --> AwaitingApproval: Fix passes 3 gates
  AwaitingApproval --> Fixing: request changes
  AwaitingApproval --> FixApproved: approve
  AwaitingApproval --> FixRejected: reject
  FixApproved --> Recovered: Mark recovered
  FixRejected --> Recovered: Mark recovered
  Inconclusive --> Recovered: Mark recovered
```

- **Paused.** From any working state an **Incident** can enter Paused (waiting on the engineer, the model, the database or capacity) and resume where it stopped.
- **Cancelled.** From any state before FixApproved, FixRejected or Recovered, the engineer can cancel. Cancelled is final (FR-15).
- **Inconclusive.** Marking an inconclusive **Incident** recovered is allowed once the engineer has fixed it by hand.

### Data the platform stores

| Record | Holds | Rules |
| --- | --- | --- |
| Incident | FR-04 fields, state, proposed and verified **Priority**, current stage | One per raised **Incident** |
| Job | Incident, holder, heartbeat, status | Claimed with a row lock; requeued when the heartbeat goes stale |
| Checkpoint | Incident, stage, stage result | Written after each stage; resume skips checkpointed stages |
| Evidence item | Source, query, time, link, masked body; missing sources | Masked before insert (NFR-08) |
| Hypothesis | FR-06 fields, rank, deciding-check results | Must cite at least one evidence item |
| Hypothesis test and attempt | Worktree branch, attempt number, commit SHA, diff, three gate results, test output, retry or stop reason | At most 2 tests per **Incident**; at most 3 attempts per test |
| Decision | Checkpoint (1 or 2), choice, person, time, reason, commit shown (checkpoint 2) | Approval is accepted only if the commit shown equals the tested commit |
| Model call | Stage, tokens, duration, attempts, outcome | Written by `call_model` |
| Timeline entry | Time, actor, action, input and output summary, evidence links, status | Insert only; updates and deletes refused |
| Notification | Incident, kind, time, read or unread | Shown in the dashboard |

### API used by the dashboard

| Call | Purpose |
| --- | --- |
| `POST /incidents` | Raise an **Incident** (FR-02, FR-04) |
| `GET /incidents`, `GET /incidents/{id}` | List and header (S1, S2) |
| `GET /incidents/{id}/evidence`, `/deploys`, `/hypotheses`, `/attempts`, `/model-calls`, `/timeline` | The incident page views (S2) |
| `GET /incidents/{id}/timeline/export` | Export (FR-16) |
| `POST /incidents/{id}/priority` | Checkpoint 1: accept, change level, noise or not fixable |
| `POST /incidents/{id}/approve` | Checkpoint 2 approve, with the commit shown |
| `POST /incidents/{id}/reject`, `/request-changes` | Checkpoint 2 reject (reason, keep or delete branch) and request changes (comment) |
| `POST /incidents/{id}/cancel`, `/mark-recovered` | FR-15, FR-19 |
| `GET /notifications` | Dashboard notifications (FR-20) |

### Where things run

Everything in the AI SRE runs on the builder's machine: the API, the worker, PostgreSQL in Docker, the dashboard dev server, and the Docker **Sandboxes**. The local repo clone of the Flask test app lives in the platform's working folder. Only the stand-in client runs in the cloud, on Render.

## Engineer dashboard

The dashboard lets the engineer see what is going on, which **Incidents** exist, the approvals, the commit each **Incident** relates to, and the hypotheses with their retry loop (FR-20 to FR-27). It is built in React from **affectUI** components. Their source was supplied by an affectUI Pro license holder and is kept in `affectui-components/` (see below). The dashboard is designed in Claude's design canvas first and coded only after the builder approves the design (AC-23).

### Screens

| Screen | What it shows | affectUI components (candidates) |
| --- | --- | --- |
| S1 Incident list | All **Incidents**: ID, service, symptom, state, **Priority**, current stage, time raised, waiting on; live marker on running ones; filter by state; "Raise incident" form (FR-21) | Data Table, Badge, Running Now, Filter Menu, Dialog with Text Field / Select / Date Picker / Form Field, Empty State |
| Notifications (on every screen) | Received, checkpoint waiting, **Paused**, escalated, inconclusive, token-cap warning (FR-20) | Notification Stack, Toaster, Decision Inbox (pending checkpoints) |
| S2 Incident page, header | State, **Priority**, FR-01 stage tracker, tokens against cap, **Paused** reason, Cancel (FR-22) | Progress Tracker, Badge, Token Budget, Button, AlertDialog (cancel warning). Run Controls is not used (see the rules below) |
| S2 Evidence view | Evidence items with source, query, time, link; missing sources; log excerpts | Data Table, Card, Code Block |
| S2 Commit view | Render deploys with failing and last good marked; GitHub diff between them (FR-23) | Commit Trail, Code Block (diff) |
| S2 Hypotheses view | Hypotheses with FR-06 fields, rank, deciding checks; why each was confirmed, refuted or escalated (FR-24) | Root Cause Tree, Card, Badge |
| S2 Attempts view | **Hypothesis tests** side by side; per attempt: commit, diff, three gates with output, retry or stop reason; model calls with tokens, duration and retries (FR-25) | Parallel Attempts, Agent Loop, Diff Timeline, Code Block, Tool Calls Network |
| S3 Checkpoint 1 | Proposed **Priority**, reason, evidence per input; accept / change / noise / not fixable (FR-26) | Decision Card, Segmented Control, Button |
| S4 Checkpoint 2 | Trace evidence → cause → change → tests; **Fix branch** and commit; diff; gates; reproduction steps; approve / reject / request changes (FR-26) | Approval Card (with "always allow" and the expiry countdown turned off), Code Block, Text Area, Dialog |
| S2 Timeline view | FR-16 timeline in order; export; **Mark recovered** when allowed (FR-27) | Agent Trail, Button |

Views inside S2 switch with a Segmented Control (affectUI has no dedicated Tabs component). Dark mode is affectUI's built-in theme.

### affectUI components in the repo

The extracted components live in `affectui-components/`, received 2026-12-06:

```text
affectui-components/
  manifest.json        one entry per component: name, slug, tier, files, dependencies, lines
  COMPONENTS.md        the extraction output: per component its tier, install path, imports, props and full source; requirements at the end
  components/ui/       30 files, one per component, about 20,400 lines in total
    agent-loop.tsx  agent-trail.tsx  approval-card.tsx  badge.tsx  button.tsx  card.tsx  code-block.tsx
    commit-trail.tsx  data-table.tsx  date-picker.tsx  decision-card.tsx  decision-inbox.tsx  dialog.tsx
    diff-timeline.tsx  empty-state.tsx  filter-menu.tsx  form-field.tsx  notification-stack.tsx
    parallel-attempts.tsx  progress-tracker.tsx  root-cause-tree.tsx  run-controls.tsx  running-now.tsx
    segmented-control.tsx  select.tsx  text-area.tsx  text-field.tsx  toaster.tsx  token-budget.tsx
    tool-calls-network.tsx
```

All 30 listed components arrived, and none is missing.

**Tiers.**
- Pro (14): Agent Loop, Agent Trail, Approval Card, Commit Trail, Data Table, Decision Card, Diff Timeline, Parallel Attempts, Root Cause Tree, Run Controls, Running Now, Toaster, Token Budget, Tool Calls Network.
- Free (16): the rest.

**How they are built.** Every file shares the same structure:
- It is a single `"use client"` React component.
- Its only import is `react`. There are no npm dependencies, and no Tailwind, `cn()` or shared files.
- It injects its own `<style>` tag, which React 19 hoists into `<head>` once. React 19 is therefore required.
- It reads its theme from CSS variables named `--aui-*`, each with a built-in fallback. These include `--aui-primary`, `--aui-surface`, `--aui-ink`, `--aui-muted`, `--aui-border`, `--aui-success`, `--aui-danger`, `--aui-warning`, `--aui-info`, `--aui-radius`, `--aui-font` and `--aui-font-mono`.
- Dark mode follows a `.dark` class or `data-theme="dark"` on any ancestor.
- Each exports one main component plus its `…Props` type. Dialog also exports AlertDialog; Card exports CardHeader, CardContent and CardFooter; Toaster exports a `toast()` function.

**How the dashboard uses them.**
- Copy the files unchanged into the dashboard's `src/components/ui/`. Do not install them with the shadcn CLI.
- Put `class="dark"` on `<html>`.
- Set the `--aui-*` variables once, in one theme file, to the canvas design's palette.
- If a component needs changing, wrap it in a thin component of our own and leave the original file as it came, so that a newer version can replace it.

**Rules for components whose defaults clash with the spec:**

| Component | Rule | Why |
| --- | --- | --- |
| Approval Card | Always pass `allowAlways={false}`. Never pass `expiresIn` or `onExpire`; never pass `onEdit`. Its deny action is reject (FR-18); request changes is our own button beside it | `allowAlways` defaults to true, and a countdown auto-denies. The checkpoints are permanent and never decide by themselves (FR-26, AC-20) |
| Data Table | Always pass `editable={false}` | It is editable by default; **Incident records** are not edited from the dashboard |
| Agent Trail | Do not pass `onApprove` or `onDecline`; the approval step links to S4 | Approvals happen only in S3 and S4 |
| Running Now | Do not pass `onPause` or `onResume` | The MVP has no manual pause; Cancel is the only engineer action while it runs |
| Run Controls | Not used in the MVP | It is a chat composer with steering, queueing and permission modes, which do not fit fixed checkpoints. Cancel uses Button and AlertDialog |
| Parallel Attempts | Use `formatCost` to show gates passed and the attempt number in place of a price | The MVP counts tokens and gates, not money |
| Token Budget | One bar per stage, coloured per stage; `limit` is the **Incident's** token cap | Matches NFR-06 |

### Canvas design

The design is the Claude design canvas "AI SRE MVP — Engineer dashboard", with four interactive screens (S1–S4). It includes the builder's own edits of 2026-12-06: the S1 table has a fixed height, and S4 is one column (the approval card full width, then the evidence, then the diff with the reproduction steps).

**Approved by the builder, Siddharth PG, on 2026-12-06** (AC-23 met). The approved version is kept in `design/engineer-dashboard/` as `.dc.html` files and `canvas.json`; it is canvas version 1796563887-9804. Dashboard coding follows this snapshot. A later change to the design needs a new approval and a refreshed snapshot.

### Example: following one Incident through the dashboard

1. The engineer raises Incident B in S1. It appears as Queued, then Investigating, with the live marker on.
2. The Evidence and Commit views fill in: Render logs with the stack trace, the failing deploy marked, and the diff from the last good deploy.
3. A notification says checkpoint 1 is waiting. The engineer opens S3, reads the proposed P1 with its evidence, and accepts it.
4. The Attempts view shows two **Hypothesis tests**. One fails gate 1 on attempt 1 (the reason is shown), retries, and passes all three gates on attempt 2. The other is refuted.
5. A notification says checkpoint 2 is waiting. S4 shows the trace, the **Fix branch** and commit, and the diff, and the engineer approves.
6. The **Incident** shows **Fix approved**. After merging and deploying, the engineer clicks **Mark recovered**. The Timeline view shows every step.

## Non-goals

- Deploying, merging, rolling back or restoring a version. Opening pull requests (FR-13's pull request step, O1).
- Verifying recovery automatically (A4 FR-14, O1). Recovery is marked by the engineer (FR-19).
- Alerts from a monitoring system: duplicate alerts (A4 FR-03), webhook retries and polling (NFR-01), and acknowledgement time from an alert timestamp (NFR-04). All wait for O3.
- Notifications outside the dashboard, such as Slack or email (O2).
- A stakeholder dashboard, or read-only views for team leads and managers (A2 2.6).
- More than one **Organization**, isolation between **Organizations**, cross-**Organization** fairness, and a global worker cap.
- Languages other than Python. Cloud providers other than Render.
- Backups and restore drills (A4 NFR-09). Complete-outage recovery (NFR-10). Monthly uptime targets (NFR-01).
- Measuring time to resolve against a **Human baseline**, accuracy rates, or latency targets (D32). An **Investigation limit**.
- Removing features, redesigning architecture, writing new features, or acting as a general coding assistant (A1 1.7).
- The model fetching evidence itself through MCP or other tools.
- Training a custom model or running GPUs (A2 2.4).

### Not considered in the MVP

These were deliberately not designed, to avoid overengineering. Each is logged so it can be picked up later:

- **Dashboard sign-in, user accounts and roles.** The MVP has one engineer on their own machine; who may approve is not enforced beyond FR-12's commit match.
- **Protection against instructions hidden in logs** (prompt injection). The MVP relies on masking, structured output and no model tools in the analysis stages.
- **Secrets management.** The Render API key, GitHub token and Agent SDK login are kept in local environment files only.
- **Hosting the AI SRE itself** anywhere but the builder's machine; CI/CD for the platform; database migration tooling; retention or deletion of **Incident records**.
- **Past-incident lookup** (A1 UC2). There is no **Incident** history at the start, so investigations begin from the deploy diff.
- **Test apps beyond one Flask service:** monorepos, several repositories per **Incident**, non-HTTP services, background-job failures, performance-degradation **Incidents**.
- **Live push to the dashboard** (streaming). It polls instead (NFR-23).
- Mobile layout, an accessibility audit, translation, and search across **Incidents**.
- Monitoring the AI SRE's own health beyond NFR-11's per-**Incident** measurements.

## Acceptance criteria

- AC-1: Incident A (configuration regression) on the Render test app. The config cause is found and cited, including the Render deploy that changed the setting. The AI SRE never changes Render settings, so no **Fix** passes the existing suite while the setting is wrong. The Fix loop escalates, the **Incident** ends Inconclusive with the setting named, and no **Fix branch** is pushed. The engineer restores the setting on Render and marks it recovered, and the timeline shows every FR-01 stage up to the escalation in order. (Amended 2026-12-07 by the builder: a config regression is remedied outside the **Fix branch**, O4.)
- AC-2: Incident B (code regression) on the Render test app. The code cause is found, the failing test turns passing in the **Sandbox**, the **Fix** is approved, and the **Incident** is marked recovered.
- AC-3: Incident C (insufficient evidence, logging switched off for the failing path). The outcome is inconclusive, zero **Fix branches** are created, and the dashboard shows the escalation with the missing evidence listed.
- AC-4: A submission without a symptom is rejected with the field named, and no **Incident record** is created. A submission with only a symptom creates an **Incident** with the other FR-04 fields prefilled.
- AC-5: Killing the worker during the evidence stage and again during the **Sandbox** stage resumes the **Incident** from its last checkpoint. No completed stage re-runs, and there is no second **Fix branch** and no duplicate notification.
- AC-6: Stopping PostgreSQL during two active **Incidents** produces zero side-effecting actions while it is down, and both resume from their last checkpoint.
- AC-7: Fake credentials planted in the test app's logs are absent from the platform's storage and from every model request.
- AC-8: With the Render adapter slowed, the circuit breaker opens, the **Incident record** states the degradation, and no progress is reported for a step that is not progressing.
- AC-9: Offline, with the fake model, a timeout, a provider error, a usage-limit error and malformed output each produce exactly the attempts and outcome that NFR-15 and NFR-16 require.
- AC-10: A deliberately wrong **Fix** fails a gate and never reaches checkpoint 2.
- AC-11: The platform pushes a rework commit to the **Fix branch** while an older commit is on screen. Approving the older commit is then refused, and the engineer is shown the new one. An accepted approval records the exact commit it covers. The platform does not watch the branch after approval; enforcing approval on later commits comes with pull requests (O1).
- AC-12: Rejecting a **Fix** sets **Fix rejected**, throws away the **Sandbox**, and never returns the **Incident** to the hypotheses.
- AC-13: Cancelling mid-investigation stops all platform actions, sets **Cancelled**, and refuses a resume. This is tested once keeping and once deleting the **Fix branch**.
- AC-14: With two **Incidents** running, a third verified at a higher **Priority** starts after one running **Incident** reaches a checkpoint, and the moved **Incident** resumes next from that checkpoint.
- AC-15: An attempt to edit a timeline entry is refused, and the exported timeline of an AC-1 run contains every platform action and human decision.
- AC-16: With a deliberately low token cap, the warning appears at 80% and the **Incident** **Pauses** at the cap.
- AC-17: Every **Sandbox** container runs with no network access and with CPU and memory caps. No **Sandbox** or worktree remains after checkpoint 2 or a cancel.
- AC-18: Over an AC-1 run, the platform made only read calls to Render, and wrote to GitHub only on the **Fix branch**.
- AC-19: During an AC-1 run, the engineer can follow the whole run in the dashboard without a reload:
  - S1 lists the **Incident** with its state and **Priority**.
  - The Commit view marks the failing and last good deploys and shows their diff.
  - The Hypotheses view shows every hypothesis with its status.
  - The Attempts view shows each attempt's commit, gate results and retry reason.
  - The Timeline view matches the exported timeline.
- AC-20: Checkpoint 1 and checkpoint 2 can each be completed in the dashboard (S3, S4), and every choice is recorded in the timeline. No checkpoint offers "always allow", and none expires into an automatic decision.
- AC-22: During **Fix** writing, an attempt by the model to edit an existing test file or the locked reproduction test is refused. An attempt whose commit changes, deletes or skips any test file fails its gates.
- AC-23: A design of the **Engineer dashboard** made in Claude's design canvas is approved by the builder before any dashboard coding task starts.
- AC-21: A notification appears in the dashboard within a few seconds for each event: received, checkpoint waiting, **Paused**, escalated and inconclusive.

## Risks

- **Render free-tier access is unverified.** Log and metric reads through Render's API on a free Hobby workspace may be limited. Mitigation: verify first. If blocked, run the test app locally and record a **Real incident** exception.
- **The Pro plan's usage limits can stop an investigation mid-way.** Mitigation: treat it as provider unavailable, **Pause** and notify (A2 P3, NFR-16). Keep offline tests on the fake model.
- **The model may game the tests.** Published studies show coding agents editing tests to make them pass. Mitigation: gate 1 uses the failing test written before the **Fix**, the existing suite must still pass, and tests are read-only to the model while it writes the **Fix** (NFR-24, AC-22).
- **The engineer is assumed to be watching the dashboard (P5a).** If not, checkpoints wait unnoticed. Accepted for the MVP; notifications outside the dashboard are O2.
- **A failure may not be reproducible in a Sandbox (P6).** That is an **Architecture break**: the platform escalates instead of producing an unproven **Fix**.
- **Configuration regressions (Incident A).** Production environment values are not in git and the platform never sees them, so the cause may be hard to see and the real fix may lie outside the **Fix branch** (O4).
- **Logs may be missing or past retention (P1, P2).** Incident C exercises this path.
- **affectUI Pro source supplied by a Pro license holder.** The Pro files are now in `affectui-components/`. Mitigation: confirm the license terms allow it, and keep the repository private while it holds Pro source. Start the dashboard on React 19.
- **affectUI defaults that clash with the checkpoints.** The Approval Card can auto-deny on a countdown and offer "always allow". Mitigation: both are turned off (FR-26, AC-20).
- **Incident data goes to an external model provider.** This is an accepted risk (A2, D9), reduced by masking (NFR-08).

## Open questions

- O1: When to extend the platform past checkpoint 2: opening a pull request and verifying recovery automatically (A4 FR-13 step 3, FR-14).
- O2: Notifications through a messaging app such as Slack, extending the **Engineer dashboard**.
- O3: Alerts from a monitoring system (A4 FR-03, NFR-01, NFR-04).
- O4: How the AI SRE sees a configuration change, and what the **Fix** holds when the real fix is a production environment value. The proposed direction is to reproduce in the **Sandbox** by varying development config values until the production error signature matches. Decided while testing the MVP's **Incidents**.
- O5: How the platform reaches a model in production. The Claude Agent SDK on the Pro plan is for the MVP only.
- O6: *(Resolved 2026-12-06: all 30 components received in `affectui-components/`.)* Still open: whether to commit the Pro source to the GitHub repository, which depends on the license terms.
- U13: Values for the per-step timeouts and the **Sandbox** CPU, memory and time caps. Set at implementation.
- U17: The token cap per **Incident** and per stage. Set by calibration on the demo **Incidents**.
