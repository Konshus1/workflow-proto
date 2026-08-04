"""#4407 — the workflow graph is deterministic and its gates are unbypassable.

These tests are PURE: no git, no db, no agent, no container. They prove the orchestration
properties in isolation — which is exactly the claim ("we prove the workflow deterministic, not
the work"). Layer 2 (a real fixture branch end-to-end) is a separate, infra-touching test.
"""
from __future__ import annotations

import unittest

import workflow_graph as wg


def _all_paths():
    """Enumerate every path ENTRY -> terminal, with the gate results taken along the way.

    The graph is finite and acyclic, so this enumeration terminates. Returns a list of
    ``(stage_sequence, {gate_stage: result})``.
    """
    out = []

    def rec(stage, path, gate_results):
        if wg.is_terminal(stage):
            out.append((path + [stage], gate_results))
            return
        for result in wg.valid_results(stage):
            gr = dict(gate_results)
            if wg.is_gate(stage):
                gr[stage] = result
            rec(wg.step(stage, result), path + [stage], gr)

    rec(wg.ENTRY, [], {})
    return out


class TransitionTest(unittest.TestCase):
    """Layer 1 — each transition is pure, total, and fail-closed."""

    def test_step_is_deterministic(self):
        # Same (stage, result) -> same next stage, every time.
        self.assertEqual(wg.step("WORKING", wg.PASS), wg.step("WORKING", wg.PASS))
        self.assertEqual(wg.step("WORKING", wg.PASS), "VALIDATED")

    def test_gates_are_fail_closed(self):
        # Only pass proceeds; fail and inconclusive both route to rejection at BOTH gates.
        for gate in ("WORKING", "MERGED_TO_INTEGRATION"):
            self.assertTrue(wg.is_gate(gate))
            self.assertNotEqual(wg.step(gate, wg.PASS), "CLOSED_REJECTED")
            self.assertEqual(wg.step(gate, wg.FAIL), "CLOSED_REJECTED")
            self.assertEqual(wg.step(gate, wg.INCONCLUSIVE), "CLOSED_REJECTED")

    def test_advance_stages_are_not_gates(self):
        for stage in ("PRIORITIZED", "QUEUED", "DISPATCHED", "VALIDATED", "MERGED_TO_MAIN"):
            self.assertFalse(wg.is_gate(stage))
            self.assertEqual(wg.step(stage, wg.ADVANCE), wg.step(stage))  # advance is the default

    def test_terminal_has_no_transition(self):
        for term in wg.TERMINAL:
            with self.assertRaises(wg.WorkflowError):
                wg.step(term)

    def test_invalid_result_raises_not_silent(self):
        # A gate stepped with "advance" (no such result) must raise — never a silent no-op.
        with self.assertRaises(wg.WorkflowError):
            wg.step("WORKING", wg.ADVANCE)
        with self.assertRaises(wg.WorkflowError):
            wg.step("QUEUED", wg.PASS)  # advance-only stage has no "pass"


class GraphPropertyTest(unittest.TestCase):
    """Layer 3 — structural guarantees over the whole graph."""

    def test_definition_creates_the_graph(self):
        # The graph is DERIVED from the definition: every destination is a real stage.
        known = set(wg.stages())
        for src, table in wg.TRANSITIONS.items():
            self.assertIn(src, known)
            for dest in table.values():
                self.assertIn(dest, known)

    def test_every_path_terminates(self):
        paths = _all_paths()
        self.assertTrue(paths)
        for seq, _ in paths:
            self.assertIn(seq[-1], wg.TERMINAL, f"path did not end in a terminal: {seq}")
            # acyclic: no stage repeats within a single path.
            self.assertEqual(len(seq), len(set(seq)), f"cycle in path: {seq}")

    def test_gate_unbypassable_to_main(self):
        # Every path that reaches main passed BOTH test gates AND got an auto sign-off; every path
        # that didn't reach main ends in a non-merge terminal.
        for seq, gates in _all_paths():
            if wg.MAIN in seq:
                self.assertEqual(gates.get("WORKING"), wg.PASS, f"reached main without work pass: {seq}")
                self.assertEqual(gates.get("MERGED_TO_INTEGRATION"), wg.PASS,
                                 f"reached main without integration pass: {seq}")
                self.assertEqual(gates.get("AWAITING_SIGNOFF"), wg.AUTO,
                                 f"reached main without an auto sign-off: {seq}")
            else:
                self.assertIn(seq[-1], ("CLOSED_REJECTED", "ESCALATED"), f"blocked path bad terminal: {seq}")

    def test_escalation_never_reaches_main(self):
        # THE HUMAN GATE as a graph property: any path that escalates ends ESCALATED, never main.
        for seq, gates in _all_paths():
            if gates.get("AWAITING_SIGNOFF") == wg.ESCALATE:
                self.assertNotIn(wg.MAIN, seq, f"escalation reached main: {seq}")
                self.assertEqual(seq[-1], "ESCALATED")


class WalkTest(unittest.TestCase):
    """Layer 3 — end-to-end deterministic walks (happy path, gate blocks, replay)."""

    def test_happy_path_reaches_main_and_closes(self):
        # every test gate passes, reversible -> auto sign-off.
        log = wg.walk(lambda s: wg.AUTO if s == "AWAITING_SIGNOFF" else wg.PASS)
        self.assertEqual(log[0], wg.ENTRY)
        self.assertEqual(log[-1], "CLOSED")
        for expected in ("QUEUED", "DISPATCHED", "WORKING", "VALIDATED",
                         "MERGED_TO_INTEGRATION", "AWAITING_SIGNOFF", "MERGED_TO_MAIN"):
            self.assertIn(expected, log)

    def test_escalation_halts_before_main(self):
        # gates pass but the change escalates -> ends ESCALATED, never merged.
        log = wg.walk(lambda s: wg.ESCALATE if s == "AWAITING_SIGNOFF" else wg.PASS)
        self.assertEqual(log[-1], "ESCALATED")
        self.assertNotIn(wg.MAIN, log)
        self.assertIn("AWAITING_SIGNOFF", log)

    def test_work_failure_blocks_merge(self):
        log = wg.walk(lambda stage: wg.FAIL)
        self.assertEqual(log[-1], "CLOSED_REJECTED")
        self.assertNotIn(wg.MAIN, log)

    def test_inconclusive_blocks_merge(self):
        log = wg.walk(lambda stage: wg.INCONCLUSIVE)
        self.assertEqual(log[-1], "CLOSED_REJECTED")
        self.assertNotIn(wg.MAIN, log)

    def test_integration_gate_blocks_after_good_work(self):
        # work passes, integration test fails -> still rejected, main never reached.
        results = {"WORKING": wg.PASS, "MERGED_TO_INTEGRATION": wg.FAIL}
        log = wg.walk(lambda stage: results[stage])
        self.assertEqual(log[-1], "CLOSED_REJECTED")
        self.assertNotIn(wg.MAIN, log)
        self.assertIn("VALIDATED", log)  # it did get validated first

    def test_replay_is_identical(self):
        resolver = lambda s: wg.AUTO if s == "AWAITING_SIGNOFF" else wg.PASS
        self.assertEqual(wg.walk(resolver), wg.walk(resolver))


if __name__ == "__main__":
    unittest.main()
