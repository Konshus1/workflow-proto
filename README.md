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
  Each gate result is computed by *running* the item's test command under the ralph-run-tests
  rule: `PASS iff exit0 AND tests_run > 0`.
- `test_workflow_graph.py` — layer 1 + 3: pure determinism proofs (transitions total & pure,
  graph terminates, **main is unreachable without passing both gates**, replay-identical).
- `test_workflow_engine_e2e.py` — layer 2: real branch/merge on a per-test fixture repo. Happy
  work reaches main; failing / inconclusive work never does; work that passes validation but
  fails integration is merged to integration but **never to main**.

## Run

```
python -m pytest -q       # 18 tests: 13 pure + 5 real-git
```

## Honesty notes

- The gate *test command* is a stand-in for a real suite (it prints `TESTS_RUN=<n>` and sets an
  exit code). The **branching, merges, gate execution, and routing are all real** — only the
  "suite" is a fixture. Wiring a real `ralph-run-tests` invocation is the obvious next step.
- This is a prototype. It demonstrates the workflow *definition → graph → deterministic walk*
  and the unbypassable gate; it is not yet integrated into an AQ container or the replication
  channel. That integration is a separate, gated step against the real repo.
