"""#4407 layer 2 — the workflow engine end-to-end on a REAL throwaway git repo, REAL pytest.

Real branching, real merges (per-test temp repo), and real pytest gate runs. The work items ship
actual source + test files; the gates run genuine pytest and interpret its real exit code under
the ralph-run-tests rule. This proves the deterministic graph governs real git side effects:
good work reaches main, bad/inconclusive work never does, and a change that passes unit validation
but fails the integration suite is merged to integration but NEVER to main.
"""
from __future__ import annotations

import pathlib
import subprocess
import tempfile
import unittest

import workflow_engine as we

SOURCE = "def greeting():\n    return 'hello'\n"
UNIT_PASS = "from greeting import greeting\n\ndef test_greeting():\n    assert greeting() == 'hello'\n"
UNIT_FAIL = "from greeting import greeting\n\ndef test_greeting():\n    assert greeting() == 'goodbye'\n"
UNIT_NOTESTS = "# no test functions on purpose -> pytest collects 0 -> INCONCLUSIVE\nfrom greeting import greeting\n"
INTEG_FAIL = "from greeting import greeting\n\ndef test_integration():\n    assert greeting() == 'HELLO'\n"

UNIT_CMD = "python -m pytest -q test_greeting.py"
INTEG_CMD = "python -m pytest -q ."


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)


def make_fixture_repo() -> str:
    repo = tempfile.mkdtemp(prefix="wf-fixture-")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "fixture@local")
    _git(repo, "config", "user.name", "Fixture")
    (pathlib.Path(repo) / "README.md").write_text("# fixture project\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "initial")
    _git(repo, "branch", "integration")
    return repo


def item(files, *, unit=UNIT_CMD, integration=INTEG_CMD) -> we.WorkItem:
    return we.WorkItem(
        ident="add-greeting", description="add a greeting() helper",
        files=files, test_cmd=unit, integration_cmd=integration,
    )


class WorkflowEngineE2E(unittest.TestCase):
    def test_happy_item_reaches_main(self):
        run = we.run(item({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}), make_fixture_repo())
        self.assertEqual(run.final, "CLOSED")
        self.assertTrue(run.merged_to_main)
        self.assertTrue(run.main_has_change, "main should contain greeting.py")
        self.assertIn("MERGED_TO_MAIN", run.log)
        self.assertEqual(run.gate_results["WORKING"], "pass")
        self.assertEqual(run.gate_results["MERGED_TO_INTEGRATION"], "pass")

    def test_failing_unit_test_never_merges(self):
        run = we.run(item({"greeting.py": SOURCE, "test_greeting.py": UNIT_FAIL}), make_fixture_repo())
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.merged_to_main)
        self.assertFalse(run.main_has_change, "main must stay clean")
        self.assertNotIn("MERGED_TO_INTEGRATION", run.log)   # blocked at the first gate
        self.assertEqual(run.gate_results["WORKING"], "fail")

    def test_inconclusive_zero_tests_never_merges(self):
        run = we.run(item({"greeting.py": SOURCE, "test_greeting.py": UNIT_NOTESTS}), make_fixture_repo())
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.main_has_change)
        self.assertEqual(run.gate_results["WORKING"], "inconclusive")

    def test_integration_failure_protects_main(self):
        # unit passes, integration suite fails -> merged to integration, NEVER to main.
        run = we.run(
            item({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS, "test_integration.py": INTEG_FAIL}),
            make_fixture_repo(),
        )
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.merged_to_main)
        self.assertFalse(run.main_has_change, "main must stay clean even after good unit work")
        self.assertIn("MERGED_TO_INTEGRATION", run.log)      # it did reach integration
        self.assertNotIn("MERGED_TO_MAIN", run.log)
        self.assertEqual(run.gate_results["WORKING"], "pass")
        self.assertEqual(run.gate_results["MERGED_TO_INTEGRATION"], "fail")

    def test_escalation_class_halts_before_main(self):
        # gates pass, but authority_class="prod" -> HALTS at ESCALATED, main stays clean (no merge).
        it = item({"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS})
        it.authority_class = "prod"
        run = we.run(it, make_fixture_repo())
        self.assertEqual(run.final, "ESCALATED")
        self.assertFalse(run.merged_to_main)
        self.assertFalse(run.main_has_change, "an escalation-class change must never reach main unsigned")
        self.assertIn("AWAITING_SIGNOFF", run.log)
        self.assertNotIn("MERGED_TO_MAIN", run.log)
        self.assertEqual(run.gate_results["WORKING"], "pass")     # gates DID pass; the halt is authority-based

    def test_determinism_same_item_same_log(self):
        files = {"greeting.py": SOURCE, "test_greeting.py": UNIT_PASS}
        r1 = we.run(item(files), make_fixture_repo())
        r2 = we.run(item(files), make_fixture_repo())
        self.assertEqual(r1.log, r2.log)
        self.assertEqual(r1.gate_results, r2.gate_results)


if __name__ == "__main__":
    unittest.main()
