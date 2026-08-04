"""Stage 1-2 — prioritization and the work queue.

The workflow graph starts at PRIORITIZED, but a single item never exercises the *choice* of what
runs first. This layer takes a BATCH of work items (e.g. several requested self-modifications),
orders them deterministically, and feeds each through the workflow engine independently.

Determinism extends to the ordering: same items -> same order, every time. The tiebreak is the
item ident, so equal-priority items never reorder run-to-run (which would break replay).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import workflow_engine as we


def prioritize(items: list[we.WorkItem]) -> list[we.WorkItem]:
    """Order by priority (higher first), with the item ident as a STABLE tiebreak.

    A deterministic order is part of the determinism guarantee: two equal-priority items must
    always run in the same order, or replay would diverge.
    """
    return sorted(items, key=lambda it: (-it.priority, it.ident))


@dataclass
class QueueRun:
    order: list[str] = field(default_factory=list)      # item idents, in processed order
    runs: dict = field(default_factory=dict)            # ident -> WorkflowRun

    def merged(self) -> list[str]:
        return [i for i, r in self.runs.items() if r.merged_to_main]

    def rejected(self) -> list[str]:
        return [i for i, r in self.runs.items() if not r.merged_to_main]


def run_queue(items: list[we.WorkItem], repo_factory) -> QueueRun:
    """Process a batch in priority order; each item runs the workflow on its own fresh repo.

    ``repo_factory()`` returns a fresh replica repo per item, so items are isolated — one item's
    rejection never contaminates another's run.
    """
    ordered = prioritize(items)
    out = QueueRun(order=[it.ident for it in ordered])
    for it in ordered:
        out.runs[it.ident] = we.run(it, repo_factory())
    return out
