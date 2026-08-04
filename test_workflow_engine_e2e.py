"""#4407 layer 2 — the workflow engine end-to-end on a REAL throwaway git repo.

These tests do real branching and real merges (in a per-test temp repo) to prove the deterministic
graph governs real git side effects: good work reaches main, bad/inconclusive work never does, and
a change that passes work-validation but fails integration still never reaches main. That last case
is the one that matters — the second gate protects main even after good work.
"""
from __future__ import annotations

import pathlib
import subprocess
import tempfile
import unittest

import workflow_engine as we


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)


def make_fixture_repo() -> str:
    """A throwaway repo with a main branch (one commit) and an integration branch off it."""
    repo = tempfile.mkdtemp(prefix="wf-fixture-")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "fixture@local")
    _git(repo, "config", "user.name", "Fixture")
    (pathlib.Path(repo) / "README.md").write_text("# fixture project\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "initial")
    _git(repo, "branch", "integration")
    return repo


def happy_item() -> we.WorkItem:
    # a trivial, deterministic change: add one pure function. Tests "run" and pass.
    return we.WorkItem(
        ident="add-greeting",
        description="add a greeting() helper",
        files={"greeting.py": "def greeting():\n    return 'hello'\n"},
        test_cmd="echo TESTS_RUN=3; exit 0",
        integration_cmd="echo TESTS_RUN=5; exit 0",
    )


class WorkflowEngineE2E(unittest.TestCase):
    def test_happy_item_reaches_main(self):
        repo = make_fixture_repo()
        run = we.run(happy_item(), repo)
        self.assertEqual(run.final, "CLOSED")
        self.assertTrue(run.merged_to_main)
        self.assertTrue(run.main_has_change, "main should contain greeting.py")
        self.assertIn("MERGED_TO_MAIN", run.log)

    def test_failing_work_never_merges(self):
        repo = make_fixture_repo()
        item = happy_item()
        item.test_cmd = "echo TESTS_RUN=2; exit 1"   # tests ran but FAILED
        run = we.run(item, repo)
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.merged_to_main)
        self.assertFalse(run.main_has_change, "main must stay clean")
        self.assertNotIn("MERGED_TO_INTEGRATION", run.log)  # blocked at the first gate

    def test_inconclusive_work_never_merges(self):
        repo = make_fixture_repo()
        item = happy_item()
        item.test_cmd = "echo TESTS_RUN=0; exit 0"   # 0 collected -> INCONCLUSIVE, not green
        run = we.run(item, repo)
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.main_has_change)

    def test_integration_failure_protects_main(self):
        # work passes, but integration tests fail -> merged to integration, NEVER to main.
        repo = make_fixture_repo()
        item = happy_item()
        item.integration_cmd = "echo TESTS_RUN=4; exit 1"
        run = we.run(item, repo)
        self.assertEqual(run.final, "CLOSED_REJECTED")
        self.assertFalse(run.merged_to_main)
        self.assertFalse(run.main_has_change, "main must stay clean even after good work")
        self.assertIn("MERGED_TO_INTEGRATION", run.log)   # it did reach integration
        self.assertNotIn("MERGED_TO_MAIN", run.log)

    def test_determinism_same_item_same_log(self):
        r1 = we.run(happy_item(), make_fixture_repo())
        r2 = we.run(happy_item(), make_fixture_repo())
        self.assertEqual(r1.log, r2.log)
        self.assertEqual(r1.gate_results, r2.gate_results)


if __name__ == "__main__":
    unittest.main()
