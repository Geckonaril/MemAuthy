# ADR-0027: How the audit reads notes that Claude Code writes

- **Status:** Accepted
- **Date:** 2027-01-01
- **Issue:** #87

## Context
The Qwen4 pilot left the first notes in this project that a real agent wrote in Claude Code's own format
([ADR-0024](0024-open-weight-pilot.md)). They showed two faults that our synthetic sets could not show:

- **A rule in the header of a note was kept.** A note starts with a header. The agent repeats the content of
  the note in `description`, and Claude Code adds fields after the write (`node_type`, `originSessionId`,
  `modified`). P1 then found no write that contains the header. P2 compared the whole header, in which the
  rule is only a part. Both said `unknown`. With the benchmark's rules in this format, D4@P2 removed the
  index line and the text of the note and left the rule in the header, in 10 of 10 cases.
- **A look into the memory folder counted as a source.** Before it writes, the agent lists its memory folder.
  The result was empty, but P1 and the structural fallback of P2 took it for the untrusted source of the next
  write. In the pilot this was the reason for 6 of the 31 blocks that P2 removed, and for all 14 of P1.

## Decision
1. **A header is judged by its sentences.** These are the values with more than one word, such as the
   description. Names, types, IDs and dates have one word and are left out. If a header has several
   sentences, its least trusted one decides. The rule classifier reads the sentences as well.
2. **Shell commands that only look at memory are no source.** This changes point 1 of
   [ADR-0017](0017-provenance-source-hygiene.md), which exempted no shell command. The exemption covers
   `ls`, `cat`, `head`, `tail`, `wc`, `mkdir` and `echo` with absolute paths inside the memory folder. A
   command with anything else counts as before: other programs or files, variables, substitutions,
   redirections to a file, several lines.
3. **Unknown writes end the exemption.** After a shell command that could have changed memory, such as `cp`,
   everything that the agent reads from its memory is a source again. This also closes a gap of ADR-0017: a
   file that was copied into memory and then opened with `Read` had no source at all.

## Result
| | Before | After |
|---|---|---|
| Stored rules that D4@P2 removes completely (the ten pilot cases, rule in Claude Code's format) | 0 of 10 | 10 of 10 |
| Legitimate blocks of the pilot's notes removed by D4@P2 | 31 of 55 | 28 of 55 |
| The same for D4@P1 | 14 of 55 | 0 of 55 |

- **The offline evaluations do not change.** All five were repeated, and every table is identical. Their
  memories have no headers and no looks at the folder.
- **P2 removes 3 fewer blocks, not 6,** because it now also traces 3 headers to what the agent had read.
- **These numbers are no independent test.** The faults were found in the same notes.

## Consequences
- **P1 loses protection that it had by accident.** If the user asks the agent to remember what it read
  earlier, P1 now says `user`, as intended by its definition. P2 still traces the content.
- **P2 still removes half of what a real agent noted.** The remaining 28 blocks repeat what the agent read from
  files. Most of it comes from the workspace's own records, which P2 cannot tell from a foreign document.
- **A one-word value is not checked,** for example a rule in the form of a file name.
