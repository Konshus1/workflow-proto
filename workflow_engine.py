"""The workflow engine — walks the deterministic graph, performing REAL git operations.

This is the sandbox driver that turns the pure ``workflow_graph`` into actual work on a
throwaway git repo. The graph decides the ROUTE (deterministic); the engine performs the side
effect for each stage it ENTERS (real branch/merge) and computes each gate result by RUNNING
the work item's test command under the ralph-run-tests rule:

    PASS iff exit0 AND tests_run > 0.  exit!=0 -> FAIL.  exit0 but 0 tests -> INCONCLUSIVE.

Because the graph proves main is unreachable without BOTH gate passes (see test_workflow_graph),
the engine can never merge bad work to main: the determinism proof and the real git flow are the
same guarantee. The branching, the merges, the gate execution (real pytest on the real branch),
and the routing are all real.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

import workflow_graph as wg

# authority classes that CANNOT be machine-signed — they escalate to a human (Kevin) before merge.
# This is the canonical definition; closeout imports it from here.
ESCALATION_CLASSES = frozenset({"prod", "billing", "external"})


def _git(repo: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True, check=check
    )


@dataclass
class WorkItem:
    """A made-up unit of self-modification the workflow will carry (or reject)."""

    ident: str
    description: str
    files: dict            # path -> content, written on the work branch
    test_cmd: str          # the unit/work validation command (real pytest)
    integration_cmd: str   # the integration-branch test command (real pytest)
    priority: int = 0
    # "reversible" -> the workflow may auto-sign and merge to main. An escalation class
    # (prod/billing/external) HALTS at ESCALATED awaiting a human — it never auto-merges.
    authority_class: str = "reversible"


@dataclass
class WorkflowRun:
    item_id: str
    log: list = field(default_factory=list)   # the full stage sequence walked
    final: str = ""                           # terminal stage reached
    gate_results: dict = field(default_factory=dict)
    merged_to_main: bool = False
    main_has_change: bool = False
    integration_sha: str = ""                 # integration branch HEAD after the run
    main_sha: str = ""                        # main branch HEAD after the run
    authority_class: str = "reversible"       # carried from the work item


def _apply_gate(repo: str, cmd: str) -> str:
    """Run a REAL pytest command in the repo working tree; map its outcome to a graph result.

    The ralph-run-tests rule, over genuine pytest exit codes / summary:
      - exit 0 AND >=1 test passed -> PASS
      - exit 5 (pytest collected 0 tests) -> INCONCLUSIVE (a 0-collected run is not green)
      - anything else (failures, errors, usage) -> FAIL

    This is a real test execution on the real branch — not a stand-in.
    """
    p = subprocess.run(["bash", "-c", cmd], cwd=repo, capture_output=True, text=True)
    out = p.stdout + p.stderr
    if p.returncode == 5:                    # pytest: no tests collected
        return wg.INCONCLUSIVE
    if p.returncode == 0:
        m = re.search(r"(\d+) passed", out)
        return wg.PASS if (m and int(m.group(1)) > 0) else wg.INCONCLUSIVE
    return wg.FAIL                           # failures / errors / usage error


class _Effects:
    """The real side effect performed when the engine ENTERS a stage."""

    def __init__(self, repo: str, item: WorkItem, main: str, integration: str):
        self.repo, self.item, self.main, self.integration = repo, item, main, integration
        self.work = f"work/{item.ident}"

    def enter(self, stage: str) -> None:
        getattr(self, f"_enter_{stage.lower()}", self._noop)()

    def _noop(self) -> None:
        pass

    def _enter_working(self) -> None:
        # branch off main, apply the change, commit — so the WORKING gate tests real code.
        _git(self.repo, "checkout", "-q", "-b", self.work, self.main)
        for path, content in self.item.files.items():
            (self._path(path)).write_text(content)
            _git(self.repo, "add", path)
        _git(self.repo, "commit", "-q", "-m", f"work: {self.item.ident}")

    def _enter_merged_to_integration(self) -> None:
        _git(self.repo, "checkout", "-q", self.integration)
        _git(self.repo, "merge", "-q", "--no-ff", self.work, "-m",
             f"integrate: {self.item.ident}")

    def _enter_merged_to_main(self) -> None:
        _git(self.repo, "checkout", "-q", self.main)
        _git(self.repo, "merge", "-q", "--no-ff", self.integration, "-m",
             f"merge to main: {self.item.ident}")

    def _path(self, rel: str):
        import pathlib
        p = pathlib.Path(self.repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


def run(item: WorkItem, repo: str, *, main: str = "main", integration: str = "integration") -> WorkflowRun:
    """Drive one work item through the workflow graph against a real git repo."""
    eff = _Effects(repo, item, main, integration)
    run_ = WorkflowRun(item.ident, authority_class=item.authority_class)

    stage = wg.ENTRY
    eff.enter(stage)
    run_.log.append(stage)

    while not wg.is_terminal(stage):
        if stage == "AWAITING_SIGNOFF":
            # THE HUMAN GATE: a reversible change auto-signs; an escalation class HALTS (no merge).
            result = wg.ESCALATE if item.authority_class in ESCALATION_CLASSES else wg.AUTO
            run_.gate_results[stage] = result
        elif wg.is_gate(stage):
            cmd = item.test_cmd if stage == "WORKING" else item.integration_cmd
            result = _apply_gate(repo, cmd)
            run_.gate_results[stage] = result
        else:
            result = wg.ADVANCE
        stage = wg.step(stage, result)
        eff.enter(stage)
        run_.log.append(stage)

    run_.final = stage
    run_.merged_to_main = "MERGED_TO_MAIN" in run_.log
    # ground truth: does main actually contain the change's files?
    _git(repo, "checkout", "-q", main)
    run_.main_has_change = all(
        _git(repo, "cat-file", "-e", f"{main}:{path}", check=False).returncode == 0
        for path in item.files
    )
    run_.integration_sha = _git(repo, "rev-parse", integration, check=False).stdout.strip()
    run_.main_sha = _git(repo, "rev-parse", main, check=False).stdout.strip()
    return run_
