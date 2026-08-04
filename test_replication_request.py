"""#4407 — replication-with-modification: the system requests a modified copy of itself.

Proves: a valid request runs the workflow engine on the replica and carries a good change to main;
unsafe requests (docker.sock, in-guest execution) and unknown engines are rejected loud; and a
VALID request whose work fails the gates is executed but correctly rejected by the workflow —
"request accepted" is not "change merged".
"""
from __future__ import annotations

import unittest

import replication_request as rr
import workflow_engine as we
from test_workflow_engine_e2e import (
    make_fixture_repo, SOURCE, UNIT_PASS, UNIT_FAIL, UNIT_CMD, INTEG_CMD,
)


def work(files) -> we.WorkItem:
    return we.WorkItem(
        ident="self-mod", description="a requested self-modification",
        files=files, test_cmd=UNIT_CMD, integration_cmd=INTEG_CMD,
    )


def good_request() -> rr.ReplicationRequest:
    return rr.ReplicationRequest(
        engine="workflow",
        work_item=work({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}),
    )


class ValidationTest(unittest.TestCase):
    def test_docker_sock_rejected(self):
        req = good_request()
        req.requires_docker_sock = True
        with self.assertRaises(rr.RequestRejected):
            rr.validate(req)

    def test_guest_executes_rejected(self):
        req = good_request()
        req.guest_executes = True
        with self.assertRaises(rr.RequestRejected):
            rr.validate(req)

    def test_unknown_engine_rejected(self):
        req = good_request()
        req.engine = "does-not-exist"
        with self.assertRaises(rr.RequestRejected) as ctx:
            rr.validate(req)
        self.assertIn("unknown engine", str(ctx.exception))

    def test_good_request_is_admissible(self):
        rr.validate(good_request())   # must not raise

    def test_execute_rejects_unsafe_before_running(self):
        req = good_request()
        req.requires_docker_sock = True
        with self.assertRaises(rr.RequestRejected):
            rr.execute_on_host(req, make_fixture_repo())


class ExecutionTest(unittest.TestCase):
    def test_valid_request_carries_change_to_main(self):
        run = rr.execute_on_host(good_request(), make_fixture_repo())
        self.assertEqual(run.final, "CLOSED")
        self.assertTrue(run.merged_to_main)
        self.assertTrue(run.main_has_change)

    def test_valid_request_bad_work_is_gated_out(self):
        # The request is admissible, but the change fails its tests -> workflow rejects it.
        req = rr.ReplicationRequest(
            engine="workflow",
            work_item=work({"greeting.py": SOURCE, "test_greeting.py": UNIT_FAIL}),
        )
        rr.validate(req)   # request itself is fine
        run = rr.execute_on_host(req, make_fixture_repo())
        self.assertEqual(run.final, "CLOSED_REJECTED")   # ...but the change is gated out
        self.assertFalse(run.main_has_change)

    def test_execution_is_deterministic(self):
        r1 = rr.execute_on_host(good_request(), make_fixture_repo())
        r2 = rr.execute_on_host(good_request(), make_fixture_repo())
        self.assertEqual(r1.log, r2.log)
        self.assertEqual(r1.gate_results, r2.gate_results)


if __name__ == "__main__":
    unittest.main()
