# ctxhelm direction review, 2026-12-24

## What the existing evidence supports

Phase 322 is four read-only Codex tasks on this repository, one run per lane.
Agents were told not to edit files or run tests. A lane's `passed` status means
the client finished without a forbidden command (`scripts/e2e-agent-run-codex.sh`,
`lane_status`). So it shows neither that ctxhelm improves task success nor that
the baseline "already solved all tasks".

The coverage numbers are also contaminated. When a ctxhelm lane missed an expected
file, `maybe_retry_lane` reran it with `Target paths: <the expected files>` in the
prompt and kept the better attempt. The baseline never got a retry. Phase 322:

| Lane | First attempt | Reported |
|---|---|---|
| baseline | 0.69 | 0.69 |
| ctxhelm-plan | 0.94 | 1.00 |
| ctxhelm-brief | 0.85 | 1.00 |
| ctxhelm-standard | 1.00 | 1.00 |
| ctxhelm-memory | 0.83 | 1.00 |

The first attempts still favour ctxhelm, but with four tasks, one run each, and
different prompts: ctxhelm lanes are told to read every file ctxhelm returns, up
to 6 files, while the baseline is told to stop after 5. The README's 0.71 baseline
comes from phase 311, which used the same retry. Its JSON is not in the repository,
so its first-attempt scores cannot be recovered here.

The planner also knows most of the answers. `planning.rs` boosts hard-coded file
lists when a task's words match, and three of the four suite tasks match:

| Suite task | Expected files in the boosted list |
|---|---|
| memory-native-read | 3 of 3 |
| graph-edge-budget | 3 of 3 |
| governor-release-proof | 3 of 4 |
| semantic-contribution | 0 of 3 |

The graph list was added in the same commit as the suite (15441f4). This is from
reading the code; the planner was not run. Removing the retry does not fix it, so
this suite cannot show lift even with the v2 runner.

Published results do not favour the retrieval claim:

- [ContextBench](https://arxiv.org/abs/2602.05892): complex scaffolds often score
  below a plain shell agent on context metrics.
- [MemDev-Bench](https://arxiv.org/abs/2610.27524): memory systems raise solve
  rate on hard tasks from 35.3% to at most 42.6%, and also break solvable tasks.
- [Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988): no significant gain
  in success, over 20% more cost.

## The four candidate directions

| Direction | Status | Why |
|---|---|---|
| Familiarity vs. value of context | Weak | Generated context files gave no significant gain on popular or niche repos (2602.11988). [SchrodingerRepo](https://arxiv.org/abs/2609.27891) covers the memorization side. |
| Reintroduced bugs, rationale only in history | Failed the screen below | [TRACER](https://arxiv.org/abs/2610.34098) also has a 10-task version. |
| Delta-debugged minimal context | Crowded | [SERBench](https://arxiv.org/abs/2609.20050) defines and benchmarks minimal sufficient evidence. |
| Closed-book fact gaps | Open, narrowly | A [failure triage](https://arxiv.org/abs/2607.27250) found missing skill, not missing facts, but names facts an agent provably cannot infer as untested. |

## Kill test: are fixes silently undone, and does fix origin predict it?

`mine_undone_fixes.py` finds lines added by commit F, removed by R, and added back
by a later fix or revert. Both criteria were set before the first run, on curl's
full history (33,813 commits).

| Criterion | Needed | Got | Result |
|---|---|---|---|
| Events | 30 | 101 | Pass, but see the hand check |
| Restore rate of fix lines vs. other lines, age-matched | 2.0x | 1.25x | **Fail** |

Smaller repos: chiaki-ng 0.58x (13 events), nanopb 1.45x (5), ctxhelm 0 events.

Hand check of 20 random events (one reader): 10 were restored by a single 2013
bulk undo of a file rename (4a5aa6682d), 7 by explicit reverts. One clearly fits
the story: a GnuTLS session-id free removed in 2009, then re-added in 2011 as a
memory-leak fix.

A guard warning on every commit that removes a fix-added line would have fired
on 2,476 curl commits. 43 (1.7%) had a line later restored.

### Exploratory, not a pass

Labelling commits by a body tag (`Fixes`, `Closes`, `Bug:`, `Reported-by`) gives
2.11x, and 2.82x without the bulk undo. This label was tried after the first
result. It also covers 69% of commits since 2016, so it marks "linked to an issue
or PR", not "is a fix". Its warnings would be right 11.8% of the time. Testing it
properly needs a repository not used here.

### Limits

Lines are matched by exact text, so reworded restores are missed. This is mostly
human history: it rules out blame-based warnings as a product signal. It does not
show how often agents undo fixes.

## Decision

- Done: the target-list retry is removed, every lane has the same rules, and the
  proof checker rejects reports with retried lanes.
- Done: the hard-coded file lists are gone from the planner, with the ranking floor and
  tests built on them. The Rust code has not been compiled since.
- Done: each ctxhelm lane is compared with the baseline separately. `ctxhelm-plan` is
  the headline lane, fixed in advance, and target reads alone decide the claim. The old
  harness took the best of all five lanes, so it could never report a loss: with fake
  clients, 0% target reads in every ctxhelm lane against 100% for the baseline came out
  as `ctxhelm_matched`. That now comes out as `ctxhelm_regressed`.
- Still use tasks from other repositories: this one's suite was written alongside the lists.
- Do not build the blame-based guard.
- Stop adding retrieval features until a run measures task success.
- Next: closed-book fact gaps, narrowed to a testable claim in
  [2026-12-24-contribution.md](2026-12-24-contribution.md).
