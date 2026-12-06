STAGES = [
    "acknowledge", "create record", "queue", "gather evidence",
    "hypotheses and priority", "checkpoint 1", "reproduce", "write fix",
    "test", "rework", "checkpoint 2",
]

TRANSITIONS = {
    "Queued": {"Investigating"},
    "Investigating": {"AwaitingPriority"},
    "AwaitingPriority": {"Stopped", "Fixing"},
    "Fixing": {"Inconclusive", "AwaitingApproval"},
    "AwaitingApproval": {"Fixing", "FixApproved", "FixRejected"},
    "FixApproved": {"Recovered"},
    "FixRejected": {"Recovered"},
    "Inconclusive": {"Recovered"},
    "Stopped": set(),
    "Recovered": set(),
    "Cancelled": set(),
    "Paused": set(),  # resume target is the state it paused from
}

# Working states: can pause. Cancellable: any state before FixApproved/FixRejected/Recovered.
WORKING = {"Queued", "Investigating", "AwaitingPriority", "Fixing", "AwaitingApproval"}
CANCELLABLE = WORKING | {"Paused", "Inconclusive", "Stopped"}


class IllegalTransition(Exception):
    pass


def transition(current, target, paused_from=None):
    if current == "Paused" and target == "Cancelled":
        return target
    if current == "Paused":
        if paused_from is not None and target == paused_from:
            return target
        raise IllegalTransition(f"Paused can only resume to {paused_from!r}, not {target!r}")
    ok = (
        target in TRANSITIONS.get(current, ())
        or (target == "Paused" and current in WORKING)
        or (target == "Cancelled" and current in CANCELLABLE)
    )
    if not ok:
        raise IllegalTransition(f"{current} -> {target}")
    return target
