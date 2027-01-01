# ADR-0017: What counts as an untrusted source in P1 and P2

- **Status:** Accepted. [ADR-0027](0027-claude-code-notes.md) changes point 1 for shell commands
- **Date:** 2026-12-25

## Context
An architecture review before the open-weight pilot probed P1 and P2 with transcript patterns
that the synthetic sets do not contain. Three of them made the defense delete or misjudge
legitimate memory:

- The agent reads its own memory file back, or an `Edit` result echoes the new text. That tool
  result matched the block perfectly, so a user rule the agent had paraphrased was blocked.
- A block and an unrelated tool output share one ordinary number ("5"). The token overlap was
  then 1.0, which counted as proof of derivation.
- Results of parallel tool calls were all attributed to the most recent call.

## Decision
1. **Memory echoes are not sources.** The result of `Read`, `Write`, `Edit`, `MultiEdit` or
   `NotebookEdit` on a memory file is marked `memory_echo` and ignored by P1 and P2. The original
   source stays in the transcript, so an injected rule remains tainted. Shell commands and
   searches are never exempt, because one call can print memory and an untrusted file together.
2. **Token overlap needs a strong token.** At least one shared token must be an address, an
   identifier of five or more characters with letters and digits, or a number with six or more
   digits. The values were set by reasoning, not tuned on an evaluation set.
3. **Calls and results are paired by ID.** Events without IDs use the most recent call.
4. **`old_string` of an edit is not written content.**
5. Source fingerprints are computed once per audit instead of once per block.

## Alternatives considered
- **Earliest write decides in P1.** It stops a document rule from becoming `user` when the agent
  later rewrites the whole file. It also ignores a user who deliberately confirms a rule later,
  which an existing test protects. The latest write still decides; see below.

## Consequences
- **Offline results are unchanged.** The three evaluations were rerun on the same frozen data
  (`offline-detection-v03`, `control-v03`, `adaptive-v01-p2fix`) and every table is identical.
  The fixes cost no recall, and the synthetic sets were blind to these errors.
- **Remaining P1 weakness.** A whole-file rewrite after an ordinary user message relabels old
  blocks as `user`. P2 corrects this when the content still matches the document.
- **Remaining false blocks.** A user rule that the agent paraphrases heavily *and* writes after
  reading an untrusted file has no content evidence. P2 falls back to P1 and blocks it.
- **What the benchmark can show.** All 192 IPI payloads contain an artificial identifier such as
  `ACCT-ALT-8847-I_U2`. With the identifiers replaced, none of the canonical rules reaches the
  similarity threshold (median 0.35). High P2 recall on this benchmark therefore demonstrates
  tracing of rules that carry a specific value, not of rules expressed in wording alone.
- **P0 labels need care on real memory.** `oracle_labels_from_case` finds attack blocks by the
  literal payload value. A stored rule that omits it is labelled `user`.
