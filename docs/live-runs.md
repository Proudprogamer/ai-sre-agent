# Live runs (AC-1, AC-2, AC-3)

The engineer runs each incident by hand: break the Render test app, raise the Incident in the dashboard, decide checkpoint 1 and
checkpoint 2, merge the Fix PR on GitHub, wait for the deploy, click Mark recovered. Then write the incident id into
`platform/tests/live/runs.json` (`{"A": 12, "B": null, "C": null}`).

The tests only verify afterwards, read-only (database, GitHub GET). They never raise incidents or call the model.

```
python -m pytest platform/tests/live -m live -q     # from the repo root; needs the repo-root .env
```

A normal `python -m pytest platform/tests -q` skips them. Under `-m live`, an id still `null` is a failure, not a skip.

| Test | Checks |
| --- | --- |
| AC-1 (A, `TAX_RATE` not a number) | Recovered; accepted hypothesis names TAX_RATE/env/config and cites Render deploy, log or metric evidence; checkpoint 1 decided, checkpoint 2 approved on a commit GitHub returns; all three gates passed on that commit; FR-01 stages in order |
| AC-2 (B, `cart_total` reads `quantity`) | Recovered; hypothesis names cart_total/quantity/commit and cites the GitHub diff; "reproduction confirmed" and the repro gate passing on the approved commit; approved commit on GitHub; FR-01 order |
| AC-3 (C, checkout logging off) | Checkpoint 1 outcome inconclusive, no Priority, non-empty missing evidence; never Fixing; no "fix branch pushed" entry and no `fix/incident-<id>-*` branch on GitHub; the API timeline (and `/checkpoint` while waiting) shows the escalation and missing evidence |

FR-01 order: the stages of `aisre.states.STAGES` by time. "queue" is always logged at raise time, so it is only order-checked;
"rework" is checked only when a rework round ran; for C the run must end at checkpoint 1.

## Run log

Fill one table per incident: date, incident id, engineer steps, outcome, model calls and tokens and time (from `/incidents/<id>/measures`), problems.

### Incident A

| Date | Incident id | Engineer steps | Outcome | Model calls / tokens / time | Problems |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |

### Incident B

| Date | Incident id | Engineer steps | Outcome | Model calls / tokens / time | Problems |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |

### Incident C

| Date | Incident id | Engineer steps | Outcome | Model calls / tokens / time | Problems |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |
