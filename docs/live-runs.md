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
| AC-1 (A, `TAX_RATE` not a number) | One tested hypothesis names `TAX_RATE` (statement or cited evidence body; this is what names the setting on the Inconclusive incident) and cites a Render deploy item; checkpoint 1 accepted; at least one fix attempt, none passing its gates, and the loop gives up ("every hypothesis refuted or exhausted"); `Fixing -> Inconclusive`; no approved checkpoint 2, no "fix branch pushed" entry, no `fix/incident-<id>-*` branch on GitHub; final state Recovered; FR-01 stages in order up to the escalation (reproduce and write fix required, test optional) |
| AC-2 (B, `cart_total` reads `quantity`) | Recovered; hypothesis names cart_total or quantity and cites a GitHub diff item; "reproduction confirmed" for the winning hypothesis and the repro gate passing on the approved commit; approved commit on GitHub; FR-01 order |
| AC-3 (C, checkout logging off) | Checkpoint 1 outcome inconclusive, no Priority, non-empty missing evidence; the engineer decided checkpoint 1 as `not_fixable` (or `noise`; `accept` is refused for an inconclusive run) and the incident is Stopped; never Fixing; no "fix branch pushed" entry and no `fix/incident-<id>-*` branch on GitHub; the API timeline shows the escalation and missing evidence |

For B, merge the Fix PR on GitHub (not locally) so the approved commit stays reachable. For A, the engineer accepts at checkpoint 1, waits for Inconclusive, restores `TAX_RATE=0.08` on Render, then clicks Mark recovered. A, B and C must be three distinct ids.

FR-01 order: no reproduce / write fix / test checkpoint or model call may predate the checkpoint 1 decision. The stages of `aisre.states.STAGES` by time. "queue" is always logged at raise time, so it is only order-checked;
"rework" is checked only when a rework round ran; for C the run must end at checkpoint 1.
The repo-root `.env` is loaded only under `-m live`.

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
