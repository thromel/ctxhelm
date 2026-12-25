# Proposed contribution: probe-gated repository facts

Written 2026-12-24, before any model was run. Change the criteria only by adding a
dated note below them.

## Claim to test

A fact about a repository is worth an agent's context only if that model gets it
wrong without being told. One closed-book question per fact can find those facts, so
nobody has to pay for repeated agent runs to decide what to keep.

ctxhelm would mine facts from git history, ask the user's model about each one, and
serve only the misses, when a matching file is touched. When the model changes, it
asks again.

First fact type: co-change obligations ("commits that touch `packaging/` also update
`docs/distribution.md`"). They live in history, so a snapshot does not state them, and
later commits check them without an LLM judge.

## Closest work

| Work | What it does | What it leaves open |
|---|---|---|
| [Cortex](https://arxiv.org/abs/2610.14216) | Keeps a rule only if repeated agent runs improve with it | Needs many runs per rule. Its placebos never loaded, and it did not show that it catches harmful rules. |
| [ASSAY](https://arxiv.org/abs/2612.17171) | Tests harness edits from the state where runs fail | Same cost; not about repository facts |
| [Probe-and-Refine](https://arxiv.org/abs/2606.20512) | Rewrites a guidance file using synthetic bugs and single calls | An LLM judges the probes; no per-fact decision. Guidance tuned for one model hurt another. |
| [RepoNorm](https://arxiv.org/abs/2610.07757) | Mines and verifies repository norms | Does not check whether the model already follows them |
| [Search routing](https://arxiv.org/abs/2607.05752) | Uses no-search failures to decide when to search | Question answering, not repositories |
| [Context-file ablation](https://arxiv.org/abs/2607.27250) | Finds no measurable gain from context files | Names facts an agent provably cannot infer as untested |

Three searches on 2026-12-24 found no paper that gates repository facts by a per-model
closed-book probe. That is not proof that none exists.

## Stage 1: closed-book pilot (`gap_pilot.py`)

Repositories, chosen before mining them: pydantic, vite, uv, hugo. Facts come from the
oldest 80% of commits; cases come from the newest 20%. Arms: no facts, all facts, gap
facts, and a placebo with the same sentences and wrong companions.

Stop if any of these fails, pooled over the four repositories:

| # | Criterion | Why |
|---|---|---|
| 1 | 20% to 80% of probed facts are gaps | Otherwise there is nothing to select |
| 2 | Gap facts keep at least 90% of the recall gain of all facts, with at most 70% of the text | This is the claim |
| 3 | When the companion was not needed, gap facts raise false alarms by at most 15 points over no facts | Facts that cause wrong edits are worse than silence |
| 4 | For gap facts, the true fact beats the placebo by at least 20 points | Weak test: naming a file you were just told to update is easy |

Stage 1 cannot show that ctxhelm helps an agent. An agent can search the repository and
read its log, and may find the companion unaided.

## Stage 2: real agents, only if stage 1 passes

Agents with full repository access, on tasks from later commits, with history cut at the
parent commit. Same four arms, at least two models, repeated runs.

- Main result: whether required companion files are updated, and hidden tests pass.
- Main question: does the one-question gate pick the same facts as Cortex-style repeated
  runs, and at what fraction of the cost?
- Any claim to beat the state of the art needs a head-to-head with Cortex's gate and
  RepoNorm's ungated norms on the same tasks. Until then, make none.

2026-12-24, still before the first run: 28 cases per repository, on Claude Haiku 5.5, to
stay under 600 calls. "Text" in criterion 2 means characters of facts shown over all cases.

## Stage 1 result: failed, 2026-12-24

112 cases, 95 facts tested and 141 probed, on Claude Haiku 5.5. Raw answers' scores are in
`pilot/`. Intervals resample facts.

| # | Criterion | Needed | Got (95% interval) | Result |
|---|---|---|---|---|
| 1 | Probed facts that are gaps | 20-80% | 86.5% | **Fail** |
| 2 | Recall gain kept | 90% | 102% (100-110) | Pass |
| 2 | Text used | at most 70% | 89% (82-93) | **Fail** |
| 3 | Rise in false alarms | at most 15 points | 75 points (62-86) | **Fail** |
| 4 | True fact over placebo | 20 points | 91 points (82-98) | Pass |

The gate is not worth building. Haiku knows almost none of these pairs, so asking first
saves little. pydantic, the one repository with a fair share of known facts (7 of 18), is
also the only one where the gate cut much text.

The larger problem is criterion 3. Shown "changes to T also need an update to C", the
model named C in 49 of 53 cases where the commit did change C, and in 57 of 59 where it
did not. It follows the fact and does not judge whether it applies. The sentence was
also too strong: these facts held in 60-100% of past commits.

## Stage 1b: usually true, but does it apply here? Not yet run

New question, taken from the failure above: can a model tell when a usually true
repository fact applies to the change in front of it, if it is told how often the fact
held? Criteria set 2026-12-24, before any run.

Nearest work found so far, from abstracts only: policy wording and compliance
([2611.04367](https://arxiv.org/abs/2611.04367)) and stale facts in different files
([2612.33355](https://arxiv.org/abs/2612.33355)). Read both in full before claiming novelty.

Repositories not used above, chosen before mining: django/django, tokio-rs/tokio,
prettier/prettier, grafana/k6. 30 cases each, at most 360 calls. Arms: no facts, facts as
rules, facts as base rates ("39 of 53 past commits that changed T also updated C").

- A: base rates raise false alarms by at most 20 points over no facts.
- B: recall gain minus false-alarm rise is at least 40 points, with the 95% interval above 20.

If either fails, stop using co-change facts as advice to agents. Passing would still be a
closed-book result, not evidence that an agent does better work.

## Separate and more urgent: is the retrieval any good?

On this repository's last 100 commits ctxhelm's Recall@10 is 0.47 against 0.76 for the
plain lexical search it is built on. A fixed list of ten files gets 0.71, so this history
cannot settle it. Run `ctxhelm eval history` on several repositories it was never tuned
on. If lexical wins there too, make lexical ranking the default and delete what it beats.

Decision rule, set before running it: last 100 commits each of pydantic, vite, uv and hugo;
Recall@10 per commit, ctxhelm minus lexical, averaged with each repository weighted equally,
95% interval from resampling commits. Interval below zero: lexical order becomes the
default. Interval above zero: keep the ranking. Otherwise: prefer the simpler one.
A fixed list of each repository's ten most-changed target files is reported as a sanity check.

### Result, 2026-12-24: no gain over lexical, so lexical becomes the default

| Repository | Commits | ctxhelm | Lexical | Fixed list |
|---|---|---|---|---|
| pydantic | 99 | 0.472 | 0.480 | 0.404 |
| vite | 100 | 0.409 | 0.478 | 0.262 |
| uv | 87 | 0.473 | 0.489 | 0.320 |
| hugo | 100 | 0.443 | 0.474 | 0.411 |

ctxhelm minus lexical: -0.031, 95% interval -0.064 to +0.003 (`retrieval_verdict.py`).

## Stage 1b result, 2026-12-24: failed, narrowly

120 cases at most, Claude Haiku 5.5, four new repositories. Change from showing no facts:

| Facts shown as | Recall | False alarms | Net |
|---|---|---|---|
| Rule | +81 points | +92 points | -11 (-24 to +2) |
| Base rate | +34 points | -2 points | +36 (+22 to +51) |

Criterion A passed. Criterion B needed a net gain of 40 and got 36, so co-change facts are
not added as advice to agents. The gap between the two wordings was not a preset
criterion, so treat it as a lead: the same facts, worded as base rates, were followed far
more selectively. One model, closed-book, one fact type.

## Ranking after removing the floors, 2026-12-24

Target files are now: active files, then lexical order, then other signals. Same 386
commits, Recall@10:

| Repository | Old | New | Lexical |
|---|---|---|---|
| pydantic | 0.472 | 0.580 | 0.480 |
| vite | 0.409 | 0.458 | 0.478 |
| uv | 0.473 | 0.505 | 0.489 |
| hugo | 0.443 | 0.472 | 0.474 |

New minus old: +0.054 (+0.031 to +0.078). New minus lexical: +0.023 (-0.005 to +0.051), so
still no established gain over lexical. The old ranking's results on these commits prompted
the change, so confirm on other repositories before quoting the gain. Recall of files a
commit changed is not task success.

## Closest papers, read in full 2026-12-24

- [2611.04367](https://arxiv.org/abs/2611.04367) compares four wordings of one policy that
  applies to every change. Conditional wording was followed less, so it advises against
  it. It does not test a policy that does not apply, or state how often a rule held.
- [2612.33355](https://arxiv.org/abs/2612.33355) moves one wrong sentence between files.
  The sentence is always false, not usually true, and carries no reliability.
- [2612.34047](https://arxiv.org/abs/2612.34047) uses outdated or forbidden tests, with and
  without a warning. It gives no reliability figure.

Remaining claim: repository facts mined from history are usually true, not always.
Measuring only whether agents follow them rewards the wording that over-applies them.
Stating the track record lets the model decline when a fact does not apply. A search on
stated reliability returned general work on evidence use that was not read in full
(for example [2609.04290](https://arxiv.org/abs/2609.04290)).

## Stage 2: real agents (`agent_test.py`), criteria set before any run

Repositories not used above, chosen before mining: pytest, svelte, clap, caddy. Claude
Haiku 5.5 in Claude Code with read and search tools only, on the parent snapshot. Later
commits are not reachable from any ref. 15 cases per repository, one run per arm, paired.

- C, tool: ctxhelm raises F1 on the files the commit changed, 95% interval above zero.
  60 cases. The agent gets the guidance `ctxhelm setup repo` writes, and is not forced to
  call the tool.
- D, wording: base rate beats rule on net gain (recall gain minus false-alarm rise),
  interval above zero. Up to 60 cases, resampling facts.
- E, wording: base rate beats no facts on net gain, interval above zero.

D and E passing would support the claim above for one model. If D fails, drop it. If C
fails, the README must say that no agent benefit was found. Stage 1b missed its criterion;
this test does not change that result. Finding files is not solving the task.

### Stage 2 results, 2026-12-24

300 scored runs, 60 paired cases per test, $1.28 at API prices. C failed, D passed, E failed.

| Tool test | F1 | Turns |
| --- | --- | --- |
| agent alone | 0.665 | 12.3 |
| agent with ctxhelm | 0.635 | 12.1 |

C: ctxhelm minus alone is -0.030 (95% -0.079 to +0.017). No repository showed a gain. No
agent benefit was found.

| Wording test | companion named, due (34) | companion named, not due (26) |
| --- | --- | --- |
| no fact | 50% | 8% |
| rule | 100% | 96% |
| base rate | 62% | 12% |

- D: base rate minus rule, net, is +0.464 (+0.224 to +0.684).
- E: base rate minus no fact, net, is +0.079 (-0.083 to +0.229).
- Rule against no fact, not a criterion: -0.385 (-0.608 to -0.154).

Reading: a usually-true fact written as a rule was applied almost everywhere, even with the
repository open to check. Stating its track record removed most of that harm, but did not
show a gain over saying nothing. So the finding is about avoiding harm, for one model. It
does not justify adding co-change facts to agent guidance.

Limits:

- One model, one run per arm, 49 facts, four repositories.
- Tool calls were not recorded, so C cannot tell "the tool was not called" from "the tool
  was called and did not help".
- In the tool test, 21 ctxhelm runs (7 svelte, 14 caddy) first failed before the agent
  started: `ctxhelm setup repo` rejected any AGENTS.md above 1,400 bytes, counting the
  user's own text. That was fixed and only those runs were repeated, with the fixed build.
  The harness was also changed then to find the guidance by its exact marker and to resume.
- The runs that did not fail were seen, unscored, before the repeat. The criteria did not
  change.
- "Not due" means the commit did not change the companion file. Naming it is not always wrong.

## Release proof, 2026-12-24: 2.5.0 fails it, 2.4.7 passes it

The clean fixture proof compares ctxhelm with lexical search on up to five commits in each
of four fixed repositories, and requires a win or a perfect score on each. 2.5.0 wins on
ctxhelm and VeriSchema, has a perfect context score on RefactoringMiner, and only ties on
ReAgent, so the proof blocks. 2.4.7 passes.

The removed ranking rules had unit tests that used file names from VeriSchema, one of the
proof repositories. To see whether they helped beyond the proof commits, both versions ran
on about 100 commits each of ReAgent and VeriSchema. This comparison was not planned.
Context Recall@10, mean paired difference, 95% bootstrap interval over commits:

| Repository, commits | 2.4.7 | 2.5.0 | lexical | 2.5.0 - 2.4.7 | 2.5.0 - lexical |
| --- | --- | --- | --- | --- | --- |
| ReAgent, newest (4) | 0.875 | 0.500 | 0.500 | -0.375 (-0.750 to 0.000) | 0.000 (-0.375 to +0.375) |
| ReAgent, older (68) | 0.433 | 0.494 | 0.608 | +0.061 (-0.034 to +0.161) | -0.114 (-0.193 to -0.042) |
| VeriSchema, newest (5) | 0.555 | 0.498 | 0.212 | -0.057 (-0.124 to 0.000) | +0.287 (-0.027 to +0.700) |
| VeriSchema, older (48) | 0.645 | 0.681 | 0.659 | +0.036 (-0.033 to +0.119) | +0.023 (-0.068 to +0.122) |

- The old rules did better only on the newest commits, the ones like the proof's. On older
  commits 2.5.0 is no worse. That fits rules tuned to the proof, but does not prove it.
- On ReAgent, 2.5.0 is worse than plain lexical search on the older commits. Of 31 correct
  files that lexical found and ctxhelm left out of its context list, 18 were tests, and 13
  of the 31 were in ctxhelm's separate test list.
- The whole-report figures disagree on one point: source Recall@10 on ReAgent fell from
  0.62 to 0.42 between versions.
- The proof was not changed and the ranking was not tuned to pass it.

## Ranking fix, development runs and preset rule, 2026-12-24

Two changes were tried on vite, uv, hugo, ReAgent and VeriSchema, all measured before.
Mean difference in context Recall@10, 95% interval:

| Change | against 2.5.0 | against lexical |
| --- | --- | --- |
| Search with the task's own words | -0.020 (-0.042 to +0.002) | -0.033 (-0.059 to -0.008) |
| Let test files found by lexical search be targets | +0.012 (-0.005 to +0.028) | -0.001 (-0.027 to +0.023) |

The first was dropped. pydantic was left out because its run was stopped for time.

Rule for the second, written before it ran on pytest, svelte, clap and caddy, up to 100
commits each. No ranking had been measured on these; they were used in the agent test.

- F: keep the change if its mean difference from 2.5.0 is above zero.
- G: ctxhelm is no worse than lexical search if the 95% interval of the difference stays
  above -0.03.
- H: ctxhelm is better than lexical search if that interval stays above zero.

### Result on pytest, svelte, clap and caddy

317 commits, context Recall@10. F passed, G failed, H failed.

| Repository | commits | 2.5.0 before | with the change | lexical |
| --- | --- | --- | --- | --- |
| pytest | 51 | 0.501 | 0.565 | 0.579 |
| svelte | 99 | 0.387 | 0.396 | 0.398 |
| clap | 67 | 0.585 | 0.583 | 0.633 |
| caddy | 100 | 0.621 | 0.744 | 0.756 |

- With the change, minus before: +0.049 (+0.030 to +0.068). The change is kept.
- With the change, minus lexical: -0.020 (-0.048 to +0.007). ctxhelm is not shown to be as
  good as lexical search, and is below it on all four repositories.
- The release proof still blocks. ctxhelm now ties on ctxhelm, ReAgent and VeriSchema; before
  the change it won on ctxhelm and VeriSchema. The proof was not used to decide.

Reading: across ten repositories, no version of the ranking measured here is shown to beat
lexical search at finding the files a commit changes. The symbol, dependency, history and
test signals have not earned their place in the target list. The list scored here puts one
or two related tests ahead of the last targets, and ctxhelm also returns commands and
related tests that this measure does not credit.
