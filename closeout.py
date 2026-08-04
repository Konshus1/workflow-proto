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
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import workflow_engine as we


@dataclass(frozen=True)
class CohortAccepted:
    integration_branch_sha: str
    members: tuple            # one member: its per-stage verdicts
    ralph_run_tests: tuple    # (stage, result) pairs — the deterministic gate outcomes
    sign_off: bool            # True = accepted to main; False = hold (rejected)
    authority_class: str      # "reversible" for a solo container change; escalate flips this
    cross_cut_findings: tuple  # cohort-of-one => empty (no cross-member consistency to check)
    main_sha: str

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
        sign_off=run.merged_to_main,
        authority_class=authority_class,
        cross_cut_findings=(),                            # cohort-of-one: nothing to cross-check
        main_sha=run.main_sha,
    )
