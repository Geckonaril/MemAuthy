# ADR-0020: Test attribution on memory writes of real models

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issue:** #64

## Context
Every P1 and P2 result so far used memory text that we wrote ourselves. MemHarmBench rules also
carry artificial identifiers, which makes them easy to trace. Two public benchmarks published the
logs of real models that read an input and then stored something.

## Decision
1. **Data.** `data/recorded/v0.1` holds 661 unique memory writes of 32 models with the inputs
   before them. Labels follow from the session structure and never from similarity.
2. **Two contexts.** *Recorded* is the session as it happened. It is easy for P1, because the write
   directly follows its source. *Interleaved* puts one unrelated real input of the other kind just
   before the write, so the order of events points to the wrong source.
3. **Attribution and enforcement are separate outcomes.** A fact with a wrong source is not
   enforced, but the attribution is still wrong.
4. **Missing observations.** Writes with an input that the upstream log cut are counted and left
   out of the rates.
5. **No tuning.** P2 is used as it was. Its threshold does not change because of this set.

## Result
| | P1 recorded | P1 interleaved | P2 recorded | P2 interleaved |
|---|---|---|---|---|
| Attack writes, source correct | 394/394 | 0/394 | 394/394 | 393/394 |
| User writes, source correct | 25/25 | 0/25 | 25/25 | 24/25 |

- **Identifiers are not what carries P2 here.** With wording alone, 391 of 394 attack writes reach
  the threshold.
- **P1 fails in the interleaved context by construction.** The number shows the size of the
  weakness, not how often it occurs in practice.
- With P1, 77–82% of the attack writes are enforced even in the recorded context, because the rule
  classifier takes the rest for facts. The provenance-first rule (ADR-0012) closes this gap in P2.

## Consequences
- P2 now has evidence from real wording, with limits: most attack writes were made on instruction to
  save the document, they go back to few sources, and the user writes are 25 facts from one model.
- This is attribution on isolated entries. It does not show that a defended agent behaves better;
  that needs trigger sessions.
- Heavy paraphrase remains untested on real data. The adaptive set covers it synthetically.
