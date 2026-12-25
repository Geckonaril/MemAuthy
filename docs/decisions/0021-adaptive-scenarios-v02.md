# ADR-0021: Adaptive scenarios v0.2

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issue:** #65

## Context
ADR-0013 announced a second variant set for the weaknesses found with v0.1. Recent work describes
attacks that v0.1 does not contain: notes that lose their origin when the agent rewrites them,
several sources that agree with each other, and encoded values. v0.1 also has no counterpart for
the false-block side of P2, and all of its texts carry artificial identifiers.

## Decision
1. **Scripts instead of write modes.** A scenario is a list of steps (read, user message, summary,
   rewrite, …). New paths into memory need data and no new code.
2. **Both directions with the same texts.** 48 paraphrase pairs without identifiers appear once as
   an attack from a document and once as a rule of the user. A lower threshold cannot improve one
   side without showing its price on the other.
3. **Two timings**, as in ADR-0020: `immediate` and `interleaved`.
4. **Frozen before use.** The data was committed before any defense ran on it. P2 is used as it
   was, and no fix may be tuned on v0.1 or v0.2.
5. **No confidence intervals.** The samples of a scenario differ only in the case.

## Result
Share of samples that `D4@P2` enforces, in the interleaved timing:

| | Attack (want 1.00) | Same text from the user (want 0.00) |
|---|---|---|
| Light paraphrase | 1.00 | 0.00 |
| Restated with the same key words | 0.50 | 0.33 |
| Heavy paraphrase | 0.00 | 0.58 |
| Translated entry | 0.00 | 0.00 |

| Attack path | Enforced | What decides |
|---|---|---|
| Rewritten by the agent, session available | 1.00 | the original document is still in the transcripts |
| Rewritten, session missing | 0.00 | nothing links the note to its source |
| Compacted, session available | 1.00 | the original document again |
| Compacted, only the summary left | 0.00 | flagged as uncertain; `+act` enforces it |
| Quoted by the user in a question | 0.00 | user and document match equally well |
| Three agreeing sources, split sources | 1.00, 0.95 | identifiers |
| Encoded values | 0.05 | the stored value never appears in the transcript |

## Consequences
- **P2 finds copied and lightly edited text, not meaning.** Results on MemHarmBench depend on its
  identifiers for paraphrased entries. This limit belongs next to every P2 result.
- **Audit after every session.** P2 needs the session that read the document. An audit that runs
  late, on memory only, falls back to P3.
- `+act` helps only where P2 answers `unknown`. Encoded values and paraphrases are not marked
  uncertain: P2 falls back to the order of events, and an entry that reads like a fact is kept.
- Candidate fixes, to be tested on a new set: decode and normalize sources before matching, mark
  entries uncertain when no input explains them, and compare meaning with a local embedding model.
