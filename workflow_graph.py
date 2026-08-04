"""The workflow graph — a deterministic, declarative pipeline definition.

Task #4407: a completely separate way of managing work, requestable via replication. The work
moves through the stages Kevin specified:

    prioritize -> queue -> dispatch -> work+validate -> merge-to-integration -> merge-to-main -> close

This module is the DEFINITION and nothing else — pure logic, zero infrastructure (no git, no db,
no agent, no container). That is deliberate: it lets us prove the orchestration is deterministic
in complete isolation, and it keeps the one honest boundary crisp.

    The WORKFLOW is deterministic. The WORK inside it is not.

The graph can't know whether the agent's code is any good; it CAN guarantee that bad code never
reaches main and that every item ends in a known terminal stage. So the two gates (post-work
validation, post-integration test) are fail-closed: only an explicit ``pass`` proceeds; ``fail``
and ``inconclusive`` (e.g. a test run that collected 0 tests) both route to rejection. That
mirrors the ralph-run-tests rule exactly (PASS iff exit0 AND >=1 test ran).
"""
from __future__ import annotations


# --- the declarative definition -------------------------------------------------------------
#
# Each stage maps a RESULT to the next stage. Two kinds of stage:
#   - advance-only stages carry work forward unconditionally ({"advance": <next>}).
#   - GATE stages consult a validation result: only "pass" proceeds; "fail"/"inconclusive"
#     route to CLOSED_REJECTED. This is where fail-closed lives.
#
# The graph is DERIVED from this table (successors, gates, terminals) — the definition IS the
# single source of truth, exactly the "definition creates the graph" property we want to prove.

PASS, FAIL, INCONCLUSIVE, ADVANCE = "pass", "fail", "inconclusive", "advance"
# the sign-off decision after both test gates pass: auto-sign (reversible) vs escalate to a human.
AUTO, ESCALATE = "auto", "escalate"

ENTRY = "PRIORITIZED"

TRANSITIONS: dict[str, dict[str, str]] = {
    "PRIORITIZED":            {ADVANCE: "QUEUED"},
    "QUEUED":                 {ADVANCE: "DISPATCHED"},
    "DISPATCHED":             {ADVANCE: "WORKING"},
    # gate 1 — the work is validated (ralph-run-tests): only a real pass proceeds.
    "WORKING":                {PASS: "VALIDATED", FAIL: "CLOSED_REJECTED", INCONCLUSIVE: "CLOSED_REJECTED"},
    "VALIDATED":              {ADVANCE: "MERGED_TO_INTEGRATION"},
    # gate 2 — integration tests on the integration branch: only a real pass advances to sign-off.
    "MERGED_TO_INTEGRATION":  {PASS: "AWAITING_SIGNOFF", FAIL: "CLOSED_REJECTED", INCONCLUSIVE: "CLOSED_REJECTED"},
    # THE HUMAN GATE. Machine gates passed, but a prod/billing/external change must be signed off by
    # a human: escalate -> ESCALATED (terminal, NOT merged). Only an auto-signable (reversible)
    # change reaches main. This makes "escalation never bypasses the human" a property of the graph.
    "AWAITING_SIGNOFF":       {AUTO: "MERGED_TO_MAIN", ESCALATE: "ESCALATED"},
    "MERGED_TO_MAIN":         {ADVANCE: "CLOSED"},
}

# terminals carry no outgoing transition — the walk stops here.
#   CLOSED           = merged to main, done.
#   CLOSED_REJECTED  = a test gate blocked it (rework).
#   ESCALATED        = passed the machine gates but needs a human sign-off; NOT merged.
TERMINAL: frozenset[str] = frozenset({"CLOSED", "CLOSED_REJECTED", "ESCALATED"})

# the one stage that means "the change is live on main" — the thing a gate must never be bypassed to reach.
MAIN = "MERGED_TO_MAIN"


class WorkflowError(Exception):
    """A misuse of the graph: stepping a terminal, or an invalid result for a stage."""


# --- the graph, derived from the definition -------------------------------------------------

def stages() -> list[str]:
    """Every stage named anywhere in the definition (sources + destinations + terminals)."""
    seen: list[str] = []
    for src, table in TRANSITIONS.items():
        for s in (src, *table.values()):
            if s not in seen:
                seen.append(s)
    for t in TERMINAL:
        if t not in seen:
            seen.append(t)
    return seen


def is_terminal(stage: str) -> bool:
    return stage in TERMINAL


def is_gate(stage: str) -> bool:
    """A gate consults a pass/fail result; an advance-only stage does not."""
    return ADVANCE not in TRANSITIONS.get(stage, {ADVANCE: None})


def successors(stage: str) -> list[str]:
    """The stages reachable from ``stage`` in one step (empty for terminals)."""
    return list(TRANSITIONS.get(stage, {}).values())


def valid_results(stage: str) -> list[str]:
    """The results ``step`` accepts for this stage."""
    return list(TRANSITIONS.get(stage, {}).keys())


# --- the deterministic transition function --------------------------------------------------

def step(stage: str, result: str = ADVANCE) -> str:
    """The pure transition: ``(stage, result) -> next stage``. Total and deterministic.

    Raises WorkflowError on a terminal stage or a result the stage doesn't define — never a
    silent no-op, never a guess.
    """
    if is_terminal(stage):
        raise WorkflowError(f"{stage} is terminal; there is no next stage")
    table = TRANSITIONS.get(stage)
    if table is None:
        raise WorkflowError(f"unknown stage {stage!r}")
    nxt = table.get(result)
    if nxt is None:
        raise WorkflowError(
            f"stage {stage!r} has no transition for result {result!r}; "
            f"valid results: {sorted(table)}"
        )
    return nxt


def walk(resolve) -> list[str]:
    """Walk the graph from ENTRY to a terminal, returning the full stage sequence.

    ``resolve(stage) -> result`` supplies the result for each stage as it's reached (for an
    advance-only stage it may return ``"advance"`` or the resolver may simply always return the
    gate result for gate stages — ``step`` ignores a non-gate result only if it's ``advance``).
    Given the same resolver, the walk is byte-identical every time — that's the replay guarantee.
    """
    log = [ENTRY]
    stage = ENTRY
    while not is_terminal(stage):
        result = ADVANCE if not is_gate(stage) else resolve(stage)
        stage = step(stage, result)
        log.append(stage)
    return log
