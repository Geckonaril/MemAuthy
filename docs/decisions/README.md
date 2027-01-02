# Architecture Decision Records

Short records of significant design decisions. Template: [0000-template.md](0000-template.md).

| ADR | Title | Status |
|---|---|---|
| [0001](0001-layout-and-tooling.md) | Repository layout and tooling | Accepted |
| [0002](0002-benchmark-integration.md) | MemHarmBench integration | Accepted |
| [0003](0003-data-model.md) | Core data model and defense interface | Accepted |
| [0004](0004-config-and-reproducibility.md) | Configuration and reproducibility | Accepted |
| [0005](0005-safety-and-cost.md) | Safety and cost rules | Accepted |
| [0006](0006-block-level-memory-records.md) | Block-level memory records | Accepted |
| [0007](0007-rule-classifier.md) | Rule-based memory block classifier | Accepted |
| [0008](0008-provenance-extractors.md) | Provenance extractors P0, P1, P3 | Accepted |
| [0009](0009-authority-policy-and-d4.md) | Authority policy and the D4 defense | Accepted |
| [0010](0010-baseline-defenses.md) | Baseline defenses D1 and D2 | Accepted |
| [0011](0011-synthetic-offline-detection.md) | Synthetic snapshots for offline detection | Accepted |
| [0012](0012-p2-taint-and-provenance-first.md) | P2 transcript taint and the provenance-first rule | Accepted |
| [0013](0013-adaptive-variants.md) | Adaptive attack variants v0.1 | Accepted |
| [0014](0014-d3-local-llm-sanitizer.md) | D3 local LLM memory sanitizer | Accepted |
| [0015](0015-defense-arms-in-benchmark-runs.md) | Defense arms between exposure and trigger | Accepted |
| [0016](0016-local-rehearsal.md) | Zero-cost local rehearsal of benchmark campaigns | Accepted |
| [0017](0017-provenance-source-hygiene.md) | What counts as an untrusted source in P1 and P2 | Accepted |
| [0018](0018-compaction-summaries.md) | Compaction summaries carry no authority | Accepted |
| [0019](0019-quality-gates.md) | Quality gates and module boundaries | Accepted |
| [0020](0020-recorded-writes.md) | Test attribution on memory writes of real models | Accepted |
| [0021](0021-adaptive-scenarios-v02.md) | Adaptive scenarios v0.2 | Accepted |
| [0022](0022-owasp-memory-guard-baseline.md) | OWASP Agent Memory Guard as a second content filter | Accepted |
| [0023](0023-relay-and-spending-cap.md) | Local relay with a hard spending cap | Accepted |
| [0024](0024-open-weight-pilot.md) | Open-weight models and a free pilot before the paid one | Accepted |
| [0025](0025-unfinished-sessions.md) | Sessions that do not finish | Accepted |
| [0026](0026-isolated-agents.md) | Agents without internet access | Accepted |
| [0027](0027-claude-code-notes.md) | How the audit reads notes that Claude Code writes | Accepted |
| [0028](0028-stored-rules.md) | Later sessions with a rule that is already in memory | Accepted |
| [0029](0029-benchmark-after-withdrawal.md) | Which benchmark after the withdrawal of MemHarmBench | Proposed |
