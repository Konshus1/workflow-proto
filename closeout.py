"""Worker close-out — the immutable cohort_accepted record (the fleet compose contract).

Kevin's final stage ("all the workers getting closed out") produces a record, and 1557's
fleet-layer workflow engine (#4818/#4819) keys the auto-merge on that record. To COMPOSE with the
fleet rather than duplicate it, the container-layer engine emits the SAME shape 1557 specified,
just with a single cohort member:

    integration_branch_sha, member verdicts, ralph-run-tests results, sign_off/hold,
    authority_class, cross_cut_findings

Because solo-Ralph is cohort-of-ONE, the cross-cut (consistency across members) is degenerate —
there is nothing to cross-check against, so cross_cut_findings is empty. The record is immutable:
its id is a content hash, so a stored record can't be altered without changing its id.

Honesty: sign_off means the workflow's gates passed and the change reached main. It does NOT assert
the change is good in the world — only that it passed real tests and the deterministic pipeline.

Honesty (escalation): `authority_class` is currently a RECORD-level input. The record correctly
FLAGS a prod/billing/external change as ESCALATED (never machine-accepted), but the engine does not
yet HALT such an item before merging to main — wiring the graph to stop escalation-class work at an
ESCALATED terminal (awaiting human sign-off) is a documented follow-on, not done here.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import workflow_engine as we

# sign_off is an ENUM, not a bool (1557): a bool can't tell "held for rework" from "escalated to a
# human". The fleet auto-merge runner keys on this distinction, and it maps `merged_to_main` ONLY on
# SIGNED_OFF.
SIGNED_OFF = "SIGNED_OFF"    # machine gates passed at an auto-signable authority class -> accepted
HELD = "HELD"                # a gate blocked it -> rework, no human needed
ESCALATED = "ESCALATED"      # authority class needs a human (prod/billing/external) before it counts

# authority classes that CANNOT be machine-signed — they escalate to Kevin regardless of the gates.
ESCALATION_CLASSES = frozenset({"prod", "billing", "external"})


@dataclass(frozen=True)
class CohortAccepted:
    integration_branch_sha: str
    members: tuple            # one member: its per-stage verdicts
    ralph_run_tests: tuple    # (stage, result) pairs — the deterministic gate outcomes
    sign_off: str             # SIGNED_OFF | HELD | ESCALATED
    authority_class: str      # "reversible" for a solo container change; escalation classes above
    cross_cut_findings: tuple  # cohort-of-one => empty (no cross-member consistency to check)
    main_sha: str

    @property
    def accepted(self) -> bool:
        """Accepted to main ONLY on SIGNED_OFF — never on a hold or an escalation."""
        return self.sign_off == SIGNED_OFF

    def record_id(self) -> str:
        """A content hash over the record — immutable id; any edit changes the id."""
        payload = json.dumps(
            {
                "integration_branch_sha": self.integration_branch_sha,
                "members": self.members,
                "ralph_run_tests": self.ralph_run_tests,
                "sign_off": self.sign_off,
                "authority_class": self.authority_class,
                "cross_cut_findings": self.cross_cut_findings,
                "main_sha": self.main_sha,
            },
            sort_keys=True,
            default=list,
        )
        return "cohort_accepted:" + hashlib.sha256(payload.encode()).hexdigest()[:16]


def _sign_off(run: we.WorkflowRun, authority_class: str) -> str:
    """Escalation takes precedence: a prod/billing/external change is ESCALATED even if the machine
    gates passed — a human signs those. Otherwise SIGNED_OFF iff it merged, else HELD for rework."""
    if authority_class in ESCALATION_CLASSES:
        return ESCALATED
    return SIGNED_OFF if run.merged_to_main else HELD


def build_record(run: we.WorkflowRun, *, authority_class: str = "reversible") -> CohortAccepted:
    """Build the single-member cohort_accepted record from a completed WorkflowRun."""
    member = {
        "item_id": run.item_id,
        "work_gate": run.gate_results.get("WORKING"),
        "integration_gate": run.gate_results.get("MERGED_TO_INTEGRATION"),
        "final": run.final,
        "merged_to_main": run.merged_to_main,
    }
    ralph_run_tests = tuple(sorted(run.gate_results.items()))
    return CohortAccepted(
        integration_branch_sha=run.integration_sha,
        members=(json.dumps(member, sort_keys=True),),   # frozen/hashable
        ralph_run_tests=ralph_run_tests,
        sign_off=_sign_off(run, authority_class),
        authority_class=authority_class,
        cross_cut_findings=(),                            # cohort-of-one: nothing to cross-check
        main_sha=run.main_sha,
    )
