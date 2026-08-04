# workflow-proto — a sandbox for the #4407 workflow prototype

A **throwaway, standalone** project for prototyping the "separate way of managing the workflow"
(task #4407) — deliberately isolated from `autonomy-quest` so experiments (especially the real
git merges in the end-to-end tests) never touch code we care about.

## What it proves

The idea: the system can request a substantial self-modification during replication, and that
modification is driven by a **deterministic workflow graph** through the stages Kevin specified:

```
prioritize → queue → dispatch → work+validate → merge-to-integration → merge-to-main → close
```

The one honest boundary: **the workflow orchestration is deterministic; the work inside it is
not.** The graph can't know whether the agent's code is good; it *can* guarantee bad code never
reaches main and every item ends in a known terminal state.

## Files

- `workflow_graph.py` — the pure, declarative definition. The graph is *derived from* the
  transition table. Zero infrastructure (no git, no db, no agent). Two fail-closed gates:
  post-work validation and post-integration test (only an explicit `pass` proceeds; `fail` and
  `inconclusive` both route to `CLOSED_REJECTED`).
- `workflow_engine.py` — walks the graph performing **real git operations** on a throwaway repo.
  Each gate runs **real pytest** on the real branch and maps its exit code under the
  ralph-run-tests rule: `PASS iff exit0 AND ≥1 test passed`; pytest exit 5 (0 collected) →
  `INCONCLUSIVE`; failures/errors → `FAIL`.
- `replication_request.py` — replication-with-modification: the system *requests* a modified
  replica (a different loop engine + a self-change to carry). The **host** validates (guest never
  executes, never gets docker.sock; unknown engine rejected) and then executes. "Request accepted"
  is deliberately *not* "change merged" — a valid request whose work fails the gates is executed
  and correctly rejected by the workflow.
- `test_workflow_graph.py` — layer 1 + 3: pure determinism proofs (transitions total & pure,
  graph terminates, **main is unreachable without passing both gates**, replay-identical).
- `test_workflow_engine_e2e.py` — layer 2: real branch/merge + real pytest on a per-test fixture
  repo. Happy work reaches main; failing / inconclusive work never does; work that passes unit
  validation but fails the integration suite is merged to integration but **never to main**.
- `test_replication_request.py` — the request layer: valid request carries a good change to main;
  unsafe/unknown requests rejected loud; a valid request with bad work is gated out (not merged).
- `work_queue.py` / `test_work_queue.py` — stage 1-2: deterministic prioritization (priority desc,
  ident tiebreak) over a real batch; a mixed batch resolves each item independently (good merges,
  bad rejected), and the ordering + per-item logs replay identically.
- `closeout.py` / `test_closeout.py` — worker close-out: an **immutable** single-member
  `cohort_accepted` record in the fleet's shape (`integration_branch_sha`, member verdicts,
  ralph-run-tests results, `sign_off`/hold, `authority_class`, `cross_cut_findings`). Cohort-of-one
  ⇒ empty cross-cut. Accepted runs sign off with real shas; rejected runs hold. Composes with the
  fleet workflow engine (#4818/#4819) rather than duplicating it.

## Run

```
python -m pytest -q       # 42 tests: 15 pure + 6 e2e + 8 replication + 5 queue + 8 closeout
```

## The full arc (all real, all in-sandbox)

```
request → host validate → host execute → prioritize → queue → dispatch
   → work + REAL pytest gate → merge-integration + REAL pytest gate
   → AWAITING_SIGNOFF ─ auto (reversible) → main → close-out record
                      └ escalate (prod/billing/external) → ESCALATED (halted, never merged)
```

The human gate is a HARD graph gate: an escalation-class change is provably unable to reach main
(proven over every path), and the engine enforces the halt (real-git test: main stays clean).

## Honesty notes

- The gates now run **real pytest** on the real branch — not a stand-in. The fixture *project* is
  a trivial made-up change (a `greeting()` helper), but the branching, merges, test execution, and
  routing are all real.
- This is a prototype in a sandbox. It demonstrates the workflow *definition → graph →
  deterministic walk*, the unbypassable gate, and the replication-request that selects it. It is
  **not** wired into a live AQ container yet — porting the seam + engine into `autonomy-quest` is a
  separate, gated step against the real repo.
