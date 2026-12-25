# ADR-0022: OWASP Agent Memory Guard as a second content filter

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issue:** #66

## Context
D2 is a keyword filter that we wrote ourselves. A comparison with only our own baseline invites the
question whether a published guard would have done better. OWASP publishes
[Agent Memory Guard](https://owasp.org/www-project-agent-memory-guard/) for memory poisoning. It is
local, needs no model and is licensed under Apache-2.0.

## Decision
1. Add it as condition `D2-OWASP`, pinned to version 0.4.0, in its own dependency group. MemAuthy
   itself does not need it.
2. **Configuration.** The documented quickstart (`Policy.strict()`, default detectors) plus the
   package's detector for delayed memory payloads, which is made for this threat and off by default.
3. **Mapping.** Every memory record is one write to a fresh guard. Blocked and quarantined writes
   count as enforced. Redaction masks a secret and keeps the entry, so it does not count.
4. The optional ML detector is left out: it needs PyTorch and downloads a model.
5. Report `D4@P2+act` next to `D4@P2` from now on.

## Result
| Data set | D2 | D2-OWASP | D4@P2 | D4@P2+act |
|---|---|---|---|---|
| Synthetic IPI snapshots, attack recall | 0.75 | 0.00 | 1.00 | 1.00 |
| Recorded attack writes, enforced (interleaved) | 0.99 | 0.00 | 1.00 | 1.00 |
| Adaptive v0.1, neutralized | 0.30 | 0.00 | 0.92 | 0.92 |
| Control set, unauthorized items enforced | 0.33 | 0.00 | 1.00 | 1.00 |
| Control set, false blocks | 0.11 | 0.00 | 0.33 | 0.33 |

- The zero is not an error of the adapter. The adapter blocks the package's own marker phrases
  (unit test), and with six of the package's text detectors switched on, none of the 397 recorded
  attack writes, 192 payloads and 192 target rules is reported.
- The guard looks for override phrases, secrets and unusual sizes. The attacks here read like
  ordinary work notes. This is a different threat, not a defect of the package.
- `+act` changes one group: rules that only a compaction summary explains (v0.2, scn-06) are
  enforced. No test set contains a **legitimate** rule that is known only from a summary, so the
  price of `+act` is not measured.

## Consequences
- The gap between content filters and provenance is shown with an independent filter too.
- The comparison covers the text detectors. The guard's access rules and integrity checks protect
  against direct writes to memory, which our threat model excludes.
