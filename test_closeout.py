"""#4407 close-out — the immutable single-member cohort_accepted record.

Proves an accepted run signs off (with a real integration + main sha), a rejected run holds
(no sign_off), the record is immutable (content-hash id), cohort-of-one has empty cross-cut, and
the record is deterministic for the same run.
"""
from __future__ import annotations

import unittest

import closeout as co
import replication_request as rr
import workflow_engine as we
from test_workflow_engine_e2e import (
    make_fixture_repo, SOURCE, UNIT_PASS, UNIT_FAIL, INTEG_FAIL, UNIT_CMD, INTEG_CMD,
)


def work(files) -> we.WorkItem:
    return we.WorkItem(ident="self-mod", description="d", files=files,
                       test_cmd=UNIT_CMD, integration_cmd=INTEG_CMD)


def accepted_run() -> we.WorkflowRun:
    return we.run(work({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}), make_fixture_repo())


class CloseoutTest(unittest.TestCase):
    def test_accepted_run_signs_off(self):
        rec = co.build_record(accepted_run())
        self.assertEqual(rec.sign_off, co.SIGNED_OFF)
        self.assertTrue(rec.accepted)
        self.assertEqual(len(rec.members), 1)                 # cohort-of-one
        self.assertEqual(rec.cross_cut_findings, ())          # nothing to cross-check
        self.assertTrue(rec.integration_branch_sha)           # real sha captured
        self.assertTrue(rec.main_sha)
        self.assertEqual(dict(rec.ralph_run_tests)["WORKING"], "pass")

    def test_rejected_run_holds(self):
        run = we.run(work({"greeting.py": SOURCE, "test_greeting.py": UNIT_FAIL}), make_fixture_repo())
        rec = co.build_record(run)
        self.assertEqual(rec.sign_off, co.HELD)               # held for rework, not accepted
        self.assertFalse(rec.accepted)

    def test_integration_failure_holds_with_real_shas(self):
        run = we.run(
            work({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS, "test_integration.py": INTEG_FAIL}),
            make_fixture_repo(),
        )
        rec = co.build_record(run)
        self.assertEqual(rec.sign_off, co.HELD)
        self.assertEqual(dict(rec.ralph_run_tests)["MERGED_TO_INTEGRATION"], "fail")

    def test_escalation_class_escalates_even_when_gates_pass(self):
        # a prod/billing/external change is ESCALATED to a human, never machine-signed.
        rec = co.build_record(accepted_run(), authority_class="prod")
        self.assertEqual(rec.sign_off, co.ESCALATED)
        self.assertFalse(rec.accepted)                        # merged-to-main maps ONLY on SIGNED_OFF

    def test_record_is_immutable_content_hash(self):
        rec = co.build_record(accepted_run())
        self.assertTrue(rec.record_id().startswith("cohort_accepted:"))
        with self.assertRaises(Exception):                    # frozen dataclass
            rec.sign_off = co.HELD  # type: ignore[misc]

    def test_record_id_is_deterministic_for_same_content(self):
        run = accepted_run()
        self.assertEqual(co.build_record(run).record_id(), co.build_record(run).record_id())

    def test_authority_class_defaults_reversible(self):
        self.assertEqual(co.build_record(accepted_run()).authority_class, "reversible")

    def test_composes_from_a_replication_request(self):
        # the whole arc: request -> host execute -> closeout record.
        req = rr.ReplicationRequest(
            engine="workflow",
            work_item=work({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}),
        )
        rec = co.build_record(rr.execute_on_host(req, make_fixture_repo()))
        self.assertEqual(rec.sign_off, co.SIGNED_OFF)
        self.assertTrue(rec.accepted)


if __name__ == "__main__":
    unittest.main()
