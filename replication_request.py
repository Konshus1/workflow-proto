"""Replication-with-modification — the system requests a modified copy of itself.

Task #4407's framing: an AQ container can request to be replicated WITH a substantial
modification — specifically, the replica runs a DIFFERENT loop engine (here, the deterministic
workflow engine) to carry a self-change through to main. This module models that request and its
host-side validation + execution, isolated in the sandbox.

Two boundaries are load-bearing and mirror the real system:

  1. The GUEST never executes and never gets docker.sock. The HOST validates the request and
     performs the work. A request that asks to execute in-guest, or asks for the docker socket, is
     REJECTED — no exceptions.
  2. "Request accepted" is NOT "modification merged." A perfectly valid replication request whose
     work fails the workflow's gates is executed, and the workflow correctly REJECTS the change
     (never merges it to main). Validity of the request and acceptance of the change are separate
     verdicts — conflating them would be the exact overclaim this system avoids.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import workflow_engine as we

# The loop engines a replica may be created with. "workflow" = the deterministic workflow engine.
ENGINES = {"workflow": we.run}


@dataclass
class ReplicationRequest:
    """A guest's request to be replicated with a modified engine + a self-change to carry."""

    engine: str                       # which loop engine the replica runs
    work_item: we.WorkItem            # the modification the workflow will carry (or reject)
    modifications: dict = field(default_factory=dict)   # opaque mission-mods (unused here)
    requires_docker_sock: bool = False
    guest_executes: bool = False


class RequestRejected(Exception):
    """The request violated a safety boundary or named an unknown engine. Fail loud."""


def validate(req: ReplicationRequest) -> None:
    """Raise RequestRejected if the request is unsafe or unknown; return None if it's admissible.

    Admissible means: a known engine, no docker.sock to the guest, no in-guest execution. It does
    NOT mean the change will be accepted — that's the workflow's job.
    """
    if req.requires_docker_sock:
        raise RequestRejected("requires_docker_sock: the guest never gets the docker socket")
    if req.guest_executes:
        raise RequestRejected("guest_executes: the host executes replication, never the guest")
    if req.engine not in ENGINES:
        raise RequestRejected(
            f"unknown engine {req.engine!r}; known: {sorted(ENGINES)} (no silent fallback)"
        )


def execute_on_host(req: ReplicationRequest, replica_repo: str) -> we.WorkflowRun:
    """The HOST validates then runs the requested engine on the replica's repo.

    Returns the WorkflowRun — which may end in MERGED_TO_MAIN (change accepted) or CLOSED_REJECTED
    (a valid request whose change the workflow gated out). Both are honest outcomes.
    """
    validate(req)                       # unsafe/unknown -> raise before anything runs
    runner = ENGINES[req.engine]
    return runner(req.work_item, replica_repo)
