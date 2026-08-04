"""#4407 stage 1-2 — prioritization + work queue over a real batch.

Proves the ordering is deterministic (priority desc, ident tiebreak), the queue processes in that
order, and a mixed batch resolves each item independently: good work merges, bad work is rejected,
neither contaminating the other.
"""
from __future__ import annotations

import unittest

import work_queue as wq
import workflow_engine as we
from test_workflow_engine_e2e import (
    make_fixture_repo, SOURCE, UNIT_PASS, UNIT_FAIL, UNIT_CMD, INTEG_CMD,
)


def mk(ident, files, priority=0) -> we.WorkItem:
    return we.WorkItem(
        ident=ident, description=ident, files=files,
        test_cmd=UNIT_CMD, integration_cmd=INTEG_CMD, priority=priority,
    )


def good(ident, priority=0):
    return mk(ident, {"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}, priority)


def bad(ident, priority=0):
    return mk(ident, {"greeting.py": SOURCE, "test_greeting.py": UNIT_FAIL}, priority)


class PrioritizeTest(unittest.TestCase):
    def test_orders_by_priority_then_ident(self):
        items = [good("b", 1), good("a", 5), good("c", 5)]
        self.assertEqual([it.ident for it in wq.prioritize(items)], ["a", "c", "b"])

    def test_prioritize_is_stable_across_calls(self):
        items = [good("x", 2), good("y", 2), good("z", 9)]
        self.assertEqual(
            [it.ident for it in wq.prioritize(items)],
            [it.ident for it in wq.prioritize(items)],
        )


class QueueRunTest(unittest.TestCase):
    def test_processes_in_priority_order(self):
        items = [good("low", 0), good("high", 10), good("mid", 5)]
        result = wq.run_queue(items, make_fixture_repo)
        self.assertEqual(result.order, ["high", "mid", "low"])

    def test_mixed_batch_resolves_each_independently(self):
        items = [good("keep", 2), bad("drop", 1)]
        result = wq.run_queue(items, make_fixture_repo)
        self.assertEqual(result.merged(), ["keep"])
        self.assertEqual(result.rejected(), ["drop"])
        self.assertTrue(result.runs["keep"].main_has_change)
        self.assertFalse(result.runs["drop"].main_has_change)

    def test_queue_is_deterministic(self):
        items = [good("a", 1), good("b", 3), bad("c", 2)]
        r1 = wq.run_queue(items, make_fixture_repo)
        r2 = wq.run_queue(items, make_fixture_repo)
        self.assertEqual(r1.order, r2.order)
        self.assertEqual({i: r.log for i, r in r1.runs.items()},
                         {i: r.log for i, r in r2.runs.items()})


if __name__ == "__main__":
    unittest.main()
