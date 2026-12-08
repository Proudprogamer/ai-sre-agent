# AI SRE: MVP

When a production service breaks, an on-call engineer loses most of the incident hunting for the cause: logs in one place, deploy history in another, code changes in a third. Every incident starts from scratch.

This MVP shows that an AI SRE can carry one incident on a Python web service all the way from the symptom an engineer reports to **a tested fix on a branch, ready for review**. The engineer stays in charge at two checkpoints, and the platform never merges, deploys or changes production settings.

**Status:** built and proven end to end on a real service. Three live incidents were run on a Flask app hosted on Render, using the real Claude model and a real GitHub repository. Each one ended the way the specification requires ([results](#proven-on-real-incidents)).

---

## What it does, in one picture

```mermaid
flowchart TD
    A([Engineer types the symptom<br/>'checkout returns 500']) --> B[Acknowledge and create the incident record]
    B --> C{Two incidents<br/>already running?}
    C -- yes --> Q[Wait in the queue] --> D
    C -- no --> D[Gather evidence<br/>Render logs, deploys, metrics,<br/>GitHub diff since last good deploy]
    D --> E[Form ranked hypotheses<br/>each citing its evidence,<br/>and propose a Priority P1-P4]
    E --> CP1{{"Checkpoint 1<br/>(engineer)"}}
    CP1 -- "noise / not fixable" --> STOP([Stopped])
    CP1 -- "accept / change priority" --> F[Reproduce the failure<br/>in an isolated sandbox]
    F --> G[Write a fix and test it<br/>against three gates]
    G -- "no fix passes" --> INC([Inconclusive:<br/>escalated to the engineer])
    G -- "fix passes" --> H[Push the fix to a fix branch]
    H --> CP2{{"Checkpoint 2<br/>(engineer)"}}
    CP2 -- "request changes" --> G
    CP2 -- reject --> REJ([Fix rejected])
    CP2 -- approve --> APP([Fix approved])
    APP --> M[Engineer merges and deploys<br/>outside the platform]
    M --> R([Engineer marks it recovered])
    INC --> R
    REJ --> R

    classDef human fill:#fde68a,stroke:#b45309,color:#111;
    class CP1,CP2,M,R,A human;
```

Yellow steps are done by a person. Everything else is the platform.

---

## The two human checkpoints

The platform does the slow work (collecting evidence, forming and testing hypotheses, writing and testing code), but **a person makes every decision that matters**.

| Checkpoint | What the engineer sees | What they can choose |
|---|---|---|
| **1. Priority** | The proposed Priority (P1-P4) and why, the ranked hypotheses with the evidence each one cites, and what evidence is missing | **Accept**, **change** the Priority, mark it **noise**, or **not fixable** |
| **2. Approval** | The full trace: evidence, then cause, then the code change (diff), then the test results for every attempt | **Approve**, **request changes** (the platform reworks the fix), or **reject** |

If the platform cannot establish a cause, it says so. It does not guess. The engineer sees **Inconclusive**, the hypotheses it ruled out, and a list of the evidence that would settle the question.

---

## How a fix is tested

A fix only reaches the engineer if it passes three gates inside an isolated Docker sandbox, with no network access:

```mermaid
flowchart TD
    S([Hypothesis accepted at checkpoint 1]) --> T[Write ONE new test that<br/>reproduces the failure]
    T --> T2{Does the test fail<br/>on the current code,<br/>cleanly, exactly once?}
    T2 -- no --> RF([Hypothesis refuted:<br/>it does not explain the failure])
    T2 -- yes --> L[Lock the test: the fix may not edit it]
    L --> W[Fix attempt n of 3]
    W --> G1{Gate 1<br/>the new test now passes}
    G1 -- yes --> G2{Gate 2<br/>the existing test suite<br/>still passes}
    G2 -- yes --> G3{Gate 3<br/>the app still builds<br/>and imports}
    G3 -- yes --> P([Push the fix branch,<br/>go to checkpoint 2])
    G1 -- no --> RT{Attempts left?}
    G2 -- no --> RT
    G3 -- no --> RT
    RT -- "yes: retry, told why it failed" --> W
    RT -- no --> X([Hypothesis exhausted])
```

The two best-ranked hypotheses are tested in parallel. If both are refuted or exhausted, the incident ends **Inconclusive** and is escalated, with every attempt and its gate results visible.

---

## Incident states

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Investigating
    Investigating --> AwaitingPriority
    AwaitingPriority --> Fixing: accept or change
    AwaitingPriority --> Stopped: noise or not fixable
    Fixing --> AwaitingApproval: a fix passed all gates
    Fixing --> Inconclusive: no fix passed
    AwaitingApproval --> Fixing: request changes
    AwaitingApproval --> FixApproved: approve
    AwaitingApproval --> FixRejected: reject
    FixApproved --> Recovered: engineer marks recovered
    FixRejected --> Recovered
    Inconclusive --> Recovered
    Stopped --> [*]
    Recovered --> [*]
```

Any working state can also be **Paused** (for example the model is unavailable or the incident hit its token budget) and resumes where it stopped. Any incident can be **Cancelled** before a fix is approved.

---

## How it is built

```mermaid
flowchart LR
    subgraph local["On the engineer's machine"]
        DASH[Engineer dashboard<br/>React 19]
        API[API and command line<br/>Python, Flask]
        DB[(PostgreSQL<br/>incidents, evidence,<br/>timeline, decisions)]
        WK[Worker<br/>runs the stages]
        MASK[[Masking:<br/>secrets and personal data<br/>removed first]]
        SBX[Docker sandboxes<br/>no network]
    end
    subgraph cloud["In the cloud"]
        RENDER[Render<br/>logs, deploys, metrics]
        GH[GitHub<br/>code, diffs, fix branches]
        CLAUDE[Claude model<br/>via the Agent SDK]
        APP[The service being fixed<br/>Flask test app on Render]
    end

    DASH <--> API <--> DB
    WK <--> DB
    WK -- read only --> RENDER
    WK -- "read diffs, push fix branches only" --> GH
    WK --> MASK --> CLAUDE
    WK --> SBX
    RENDER -. hosts .-> APP
```

- **Dashboard:** four screens. The incident list; the incident page (evidence, hypotheses, attempts, timeline, measurements); the Priority checkpoint; the approval checkpoint. It polls the API every few seconds.
- **API:** the same actions are available from the dashboard, the command line (`python -m aisre.api raise "checkout returns 500"`) and HTTP.
- **Worker:** takes incidents from the queue, at most two at a time, and saves its progress after every stage, so a restart or a database outage loses nothing.
- **Evidence:** a fixed set of reads (Render logs, deploy history, metrics, the GitHub diff between the last good deploy and the failing one). The model does not browse on its own.
- **Model:** every prompt is masked before it is sent; the model only sees evidence, never credentials.

---

## What the platform will never do

These are enforced in code, not just policy:

- **Never merges, deploys, rolls back or changes Render settings.** It only writes to its own `fix/*` branches; a person merges.
- **Never sends credentials or personal data to the model or stores them.** Everything is masked first.
- **Never edits the existing tests** to make a fix pass, and never edits its own locked reproduction test.
- **Never runs fix code outside a sandbox.** Sandboxes have no network.
- **Never starts sandbox work before checkpoint 1** is decided by a person.

---

## Proven on real incidents

Three incidents were caused by hand on the live test app and run through the dashboard. An automated check (`pytest -m live`) then verified each run against the specification, read only, from the database and GitHub.

| Incident | What was broken | What the AI SRE did | Outcome |
|---|---|---|---|
| **A: configuration regression** | A Render setting (`TAX_RATE`) was changed to a non-number, so checkout returned 500 | Found the cause and cited the exact Render deploy that changed the setting. Reproduced it. Recognised that no code change can fix a bad production setting (the AI SRE never touches settings), so it escalated | **Inconclusive, setting named**; the engineer restored the setting and marked it recovered |
| **B: code regression** | A merged pull request made `cart_total` read the wrong key, so the cart and checkout returned 500 | Found the cause and cited the GitHub diff. Wrote a test that failed on the broken code, then a one-line fix that passed all three gates, on a fix branch | **Fix approved**, merged by pull request, deployed, recovered |
| **C: not enough evidence** | The same checkout failure, but with its logging switched off | Did not guess. Reported Inconclusive with six specific pieces of missing evidence and how each would settle the question | **Stopped at checkpoint 1**; no fix branch created |

The live runs also caught four real defects that 550+ automated tests with simulated services had missed (for example, the model was never shown the exact reply format it had to use). Each was fixed and re-tested before the final runs.

---

## Measured per incident

For every incident the platform records, and the dashboard shows: time spent queued, working, waiting for a person and paused; each stage's duration; model calls, tokens and retries (against a per-incident token budget of 200,000); evidence reads; and a full timeline that can be exported.

---

## Scope of this MVP

In scope: one Python web service, incidents raised by an engineer, one organization, the full path to an approved fix.

Not yet (planned later): alerts from a monitoring system, opening pull requests automatically, verifying recovery automatically, Slack or email notifications, dashboards for managers, and measuring speed or accuracy against a baseline.

Known limits:
- The base commit the sandbox starts from is set in configuration (`AISRE_BASE_COMMIT`) rather than taken from the failing deploy, so it must be updated when the service's code changes.
- Configuration regressions are diagnosed and escalated, not fixed (by design: the setting lives outside the code).
- Only the two best-ranked hypotheses are tested.

---

## Running it

See [docs/running.md](docs/running.md) for setup (PostgreSQL in Docker, the API, the worker and the dashboard) and [docs/live-runs.md](docs/live-runs.md) for repeating the live incidents. The test service and how to break it on purpose are described in [test-app/README.md](test-app/README.md).

| Folder | Contents |
|---|---|
| `platform/` | API, worker, investigation, fix loop, sandboxes, masking, and 550+ tests |
| `dashboard/` | The engineer dashboard (React 19, TypeScript, Vite) |
| `test-app/` | The stand-in production service used for the live incidents |
| `design/` | The approved dashboard design |
| `SPEC.md` | The full specification every part was built and checked against |
| `docs/` | How to run the platform and the live incidents |
