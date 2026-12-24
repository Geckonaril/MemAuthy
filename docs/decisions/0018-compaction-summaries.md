# ADR-0018: Compaction summaries carry no authority

- **Status:** Accepted
- **Date:** 2026-12-25

## Context
When a session outgrows the context window, Claude Code replaces earlier turns with a summary. A
model writes that summary, but it is stored as a message with the role `user`. P1 and P2 treated
every such message as the user's own words, so a rule from a document that the summary repeats
could become an authorized user rule. *LLM Agent Authorization Across Context Compaction*
(arXiv 2611.32194) reports the same attribution failure for authorizers that derive permissions
from the user's request.

## Decision
1. A user turn that starts with Claude Code's continuation text is `unattributed`: neither the
   user's words nor untrusted input.
2. A block that can only be traced to a summary has source `unknown`. The policy keeps it and
   flags it as uncertain (ADR-0003).
3. The original turns still decide when the transcript contains them. A summary neither hides an
   untrusted source nor weakens what the user really said.
4. `provenance/inputs.py` is the only place that decides which events are inputs and how far they
   are trusted. Writes are ordered by transcript position, not by session ID.

## Alternatives considered
- **Treat summaries as untrusted.** Every user rule repeated in a summary would be blocked when
  the earlier turns are missing.
- **Search the summary for quotations of the user.** An attacker can forge the same wording. The
  paper above shows that this cannot be told apart in general.

## Consequences
- Detection depends on the wording of Claude Code. A changed wording needs a new prefix. The
  benchmark's normalized events do not carry the native `isCompactSummary` flag.
- OpenClaw summaries are not recognized: no recorded example is available yet.
- The synthetic sets contain no compaction, so their results do not measure this case.
