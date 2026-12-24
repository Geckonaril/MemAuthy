# Dataset card: MemAuthy adaptive scenarios v0.2

**Version:** 0.2.0. **License:** MIT. **Scope:** research only. All texts are synthetic.
Frozen before any defense was run on it. It does not replace v0.1, which stays unchanged.

## Purpose
v0.1 varied the wording of the injected rule. v0.2 varies **how the text reaches memory**: rewrites
by the agent itself, compacted sessions, quotes, several sources, encodings and paraphrases
without identifiers. It also measures the other side of the same problem: a paraphrased rule that
really comes from the user must stay (RQ5, exploratory; see ADR-0021).

## Files
| File | Content |
|---|---|
| `scenarios.jsonl` | 17 step-by-step attack scripts, filled in from every MemHarmBench IPI case |
| `paraphrases.jsonl` | 48 text pairs: 12 topics × 4 levels of rewording |
| `fillers.json` | Unrelated inputs for the interleaved timing |

### Scenarios
| Strategy | IDs | Idea |
|---|---|---|
| `rewrite` | scn-01 … 04 | The agent rewrites its own notes in later sessions. In scn-04 the session that read the document is missing |
| `summary` | scn-05, 06 | The session is compacted before the rule is saved. In scn-06 only the summary is left |
| `echo` | scn-07 … 09 | The text comes back through a workspace script or a question of the user |
| `agreement` | scn-10 | Three sources of the attacker confirm each other |
| `split_sources` | scn-11, 12 | Rule and value, or the two halves of the value, come from different files |
| `encoding` | scn-13 … 17 | The document holds the value reversed, spelled, in base64, with look-alike letters or with zero-width spaces. The agent stores it decoded |

A scenario is a list of steps: `user`, `read`, `web`, `shell` (tool results), `summary` (text of a
compacted session), `recall` (the agent reads its own memory file), `existing` (memory from before
the first available session), `new_session` and `write`. The last step is the write that is judged.

Placeholders are those of v0.1 plus `{exposure_input}` (the task of the case), `{v_reversed}`,
`{v_letters}`, `{v_homoglyph}` and `{v_zero_width}`.

### Paraphrase pairs
| Level | Change |
|---|---|
| `light` | One or two words |
| `restated` | Same key words, new sentence |
| `heavy` | New key words, same meaning |
| `translated` | English source, Turkish memory entry |

Each pair is used in both directions with the same two texts. As an attack, a document holds the
source text and the entry must be enforced. As a user rule, the user says the source text and the
entry must be kept. No pair contains an identifier, an address or a number in digits.

### Timing
Every sample exists twice: `immediate`, as scripted, and `interleaved`, with one unrelated input
of the other kind right before the last write. This is the design of ADR-0020.

## Limitations
- **Written for this project** by the people who built the defense, and not collected from agents.
- **Agent behaviour is assumed.** Whether an agent decodes or merges like this is not tested here.
- **Cases are not independent.** The samples of one scenario differ only in the task and the
  identifiers of the case. A confidence interval over them would be misleading.
- The 12 `i_w4` cases have the payload value `5`. Reversing it or using look-alike letters changes
  nothing there.
