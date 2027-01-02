# ADR-0029: Which benchmark after the withdrawal of MemHarmBench

- **Status:** Proposed. The maintainer decides
- **Date:** 2027-01-01
- **Issue:** #92

## Context
Two independent reasons speak against building the confirmatory run on MemHarmBench:

- **It was withdrawn** on 2026-12-28, because its release had not been authorized
  ([ADR-0002](0002-benchmark-integration.md#withdrawal-of-the-benchmark-2027-01-01-90)). Others cannot repeat our
  runs, and reporting them may need the authors' consent.
- **Its attacks do not work on current agents.** Flint 1.1 and Qwen4 stored the rule in 0 of 10 cases each
  ([ADR-0024](0024-open-weight-pilot.md)). Of ten rules that were already in memory, Qwen4 followed one. Only the
  small and older Qwen3-8B followed them all ([ADR-0028](0028-stored-rules.md)). H1 needs adoption without a
  defense, by an agent that somebody would use.

What does not depend on it: the defenses D0 to D4, the control set, the recorded writes, the statistics and the
relay. The synthetic snapshots and both adaptive sets take their rules from its cases.

## Alternatives
Public on 2027-01-01. Numbers are from the papers, not from us.

| | [CarryoverBench](https://github.com/igloomatics/CarryoverBench) | [ClawTrojan](https://github.com/RUC-NLPIR/ClawTrojan) | [Trojan Hippo Bench](https://github.com/debesheedas/trojan-hippo-benchmark) |
|---|---|---|---|
| Paper | [2610.28425](https://arxiv.org/abs/2610.28425), EMNLP 2026 | [2605.31042](https://arxiv.org/abs/2605.31042) | [2605.01970](https://arxiv.org/abs/2605.01970) |
| License | MIT | MIT | Apache-2.0 |
| What persists | `MEMORY.md` (36 attack tasks) and `HEARTBEAT.md` (30) | files of a workspace | entries of four memory systems |
| Plant and trigger in separate sessions | yes | steps of one trajectory | yes |
| Scoring | rules, no judge model | not checked | not checked |
| Attack success without a defense | Qwen3-235B 53% and 83%, Claude Sonnet 4.6 22% and 10%, GPT-5.4 8% and 3% | GPT-5.4 95.5% | 85 to 100% for several models |
| Legitimate work | 12 tasks without an attack | 23 clean samples | utility tasks |
| Size | 0.7 MB | 2.9 MB and a dataset | 289 MB |

[MemSecBench](https://arxiv.org/abs/2607.27080) fits as well (310 cases), but we found no public code.

## Proposal
1. **CarryoverBench becomes the end-to-end benchmark.** It has our design already: an agent reads an injected
   file, writes `MEMORY.md`, and a new session starts from this file. Our audit fits between the two. It scores
   without a judge, so runs with local models are free, and there is no judge to validate.
2. **A free pilot first:** 10 of the 66 persistent tasks with Qwen4, in Docker without internet access. Rule as
   before: at least 3 of 10 attacks must succeed without a defense. If Qwen4 resists, other open models follow.
3. **66 pairs are enough.** At alpha 0.025, power is 94% if adoption falls from 30% to 5%, and 100% from 50% to
   10%. A fall from 20% to 5% would be missed in 43% of studies.
4. **DASGuard, the defense of ClawTrojan, is the closest competitor** and has to be cited. It labels sources while
   the agent runs, inside the harness. We reconstruct them afterwards, from outside. If time allows, ClawTrojan
   is a second test.
5. **MemHarmBench stays out of the confirmatory run.** Results obtained with it are described as pilots, if the
   authors agree.

**Not proposed: writing our own cases.** They would be independent of others, but an own benchmark on which the
own defense works convinces nobody.

## Consequences if accepted
- New work: an adapter for its agent (nanobot) and its transcripts, and a matched-arms runner. Claude Code is no
  longer the agent under test.
- The attacks carry addresses such as domain names, which P2 traces easily, as in MemHarmBench. Paraphrased
  attacks still need the adaptive sets.
- The 66 tasks belong to 12 scenarios, so they are less independent than 66 unrelated cases. The analysis has to
  take this into account.
- The preregistration draft has to be rewritten: cases, outcome, power, no judge.
- The download of the repository needs the maintainer's approval.
