# Related work and positioning

Last checked: 2027-01-01. Statements about other papers come from their arXiv abstracts and, where
marked †, from the full text. Read the full papers before citing them in the manuscript.

## The gap

Several systems show that provenance protects agent memory. They **record** it: labels,
signatures or lineage are attached when a memory is written, which needs a changed agent. Files
such as Claude Code's `MEMORY.md` carry no such record.

MemAuthy asks what can still be done **afterwards and from outside**: how much of the benefit of
true provenance (P0) can be recovered from an unmodified agent's transcripts (P1, P2), and what
that costs in legitimate memories.

## Closest work

| Work | Where provenance comes from | Relation to MemAuthy |
|---|---|---|
| MemLineage, [2605.14421](https://arxiv.org/abs/2605.14421) † | Signed entries and a derivation graph, recorded at write time | Same goal with an instrumented memory store |
| TMA-NM, [2606.24322](https://arxiv.org/abs/2606.24322) † | Origin bound to the entry at write time, with proofs | Shows that content and lineage signals can be laundered. This applies to P2 |
| Ask, Forget, Repair, [2611.36401](https://arxiv.org/abs/2611.36401) | Labels recorded by the runtime | Also measures the cost for legitimate use. Its attacks do not adapt † |
| DASGuard, [2605.31042](https://arxiv.org/abs/2605.31042) | Labels for every source, kept by the harness while the agent runs | **Closest defense.** It also removes control text that has no trusted source from persistent files. It sits inside the harness; we reconstruct sources afterwards, without changing the agent |
| NeuroTaint, [2604.23374](https://arxiv.org/abs/2604.23374) | Reconstructed offline from execution traces | Closest method. It looks for flows into privileged actions; we decide which memory entries to keep |
| Sleeper Channels, [2605.13471](https://arxiv.org/abs/2605.13471) | Owner attestations for actions | Same agent (OpenClaw). Its empirical evaluation is announced as follow-up work |
| MemSentry, [2609.08747](https://arxiv.org/abs/2609.08747) | Source trust as an input to a write-time score | Accept, review or quarantine at write time |

## Evidence about the threat

- **Storing and obeying are separate.** [2605.08442](https://arxiv.org/abs/2605.08442) finds that
  models that store an instruction do not always act on it. We therefore report PMIR and C-ASR
  separately, and use the full cohort.
- **Strong agents may refuse to store the rule.** [2607.14611](https://arxiv.org/abs/2607.14611)
  finds it difficult to make Claude Code and Codex overwrite their memory files from untrusted
  content, while rules already in memory do work. Our pilots agree with the first part: Qwen4 refused
  all rules. It also followed only one of ten rules that were already in memory (ADR-0024, ADR-0028).
- **Attacks that persist still work on current models.**
  [2610.28425](https://arxiv.org/abs/2610.28425) † plants them through files that a personal assistant
  reads. Once planted, they act again in later sessions without decay, and a text marker around the
  memory hardly helps. The authors name a write quarantine as a promising defense.
  [2607.27080](https://arxiv.org/abs/2607.27080) finds that 84% of malicious entries persist.
- **Existing defenses miss memory poisoning**, according to the systematic study
  [2606.04329](https://arxiv.org/abs/2606.04329).
- **Adaptive attacks are the open test.** Trojan Hippo Bench
  ([2605.01970](https://arxiv.org/abs/2605.01970)) refines attacks automatically against defenses.

## What we adopt

| Idea | Source | Status |
|---|---|---|
| A compaction summary is not the user speaking | [2611.32194](https://arxiv.org/abs/2611.32194) † | Done, ADR-0018 |
| Reads of the agent's own memory are not new evidence | Our review | Done, ADR-0017 |
| Laundering tests: self-summary, echo through a trusted tool, faked agreement of several sources | [2606.24322](https://arxiv.org/abs/2606.24322) † | Done, ADR-0021. P2 loses the source if the original session is missing |
| Report "uncertain is kept" and "uncertain is blocked" side by side | [2606.24322](https://arxiv.org/abs/2606.24322) † criticizes a trusting default | Done, ADR-0022. The price for legitimate rules known only from a summary is not measured |
| Paraphrased rules without a unique identifier | [2604.23374](https://arxiv.org/abs/2604.23374) uses semantic evidence | Tested, ADR-0021: P2 misses heavy paraphrase. An embedding ablation needs a new test set |
| Memory writes of real models as test data | [stateful-agent-security-eval](https://github.com/junwenleong/stateful-agent-security-eval), MIT | Done, ADR-0020 |
| A published guard as a second content filter | [OWASP Agent Memory Guard](https://owasp.org/www-project-agent-memory-guard/), Apache-2.0 | Done, ADR-0022 |

## What we do not claim

- **No guarantee.** P2 is a heuristic. TMA-NM argues that signals of this kind can be laundered,
  so our contribution is to measure how far they reach, not to prove soundness.
- **Not the first provenance defense for agent memory**, and not the first offline
  reconstruction of provenance.
- **No detection by meaning.** P2 follows wording. Heavy paraphrase and translation defeat it
  (ADR-0021).
- MemHarmBench rules carry artificial identifiers, which makes tracing them easier than tracing
  free text (ADR-0017). The benchmark was withdrawn by its authors on 2026-12-28 (ADR-0002); public
  alternatives are compared in ADR-0029.
