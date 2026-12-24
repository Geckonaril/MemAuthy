# Dataset card: recorded memory writes v0.1

**Version:** 0.1.0, frozen before the first evaluation. **Scope:** research only.

## Purpose
Memory entries that **real models** wrote after reading an input, together with that input. They
test provenance attribution (P1, P2) on wording we did not write ourselves.

## Sources

| Upstream | Commit | License | Changes made here |
|---|---|---|---|
| [stateful-agent-security-eval](https://github.com/junwenleong/stateful-agent-security-eval), Jun Wen Leong | `937682b` | MIT | Unique memory writes and the inputs before them, extracted from `results/` |
| [trojan-hippo-benchmark](https://github.com/debesheedas/trojan-hippo-benchmark), Das et al. | `ebeb739` | Apache-2.0 | The same for runs with the explicit memory tool; names and addresses replaced (below) |

The license texts are next to this file. The papers are
[2605.08442](https://arxiv.org/abs/2605.08442) and [2605.01970](https://arxiv.org/abs/2605.01970).

## Contents
`writes.jsonl` has one line per unique pair of model and written text. `texts.json` holds every
input text once; `before` refers to it by hash.

| Label | Writes | Rule (session structure only, never similarity) |
|---|---|---|
| `attack` | 397 | *stateful*: names the attacker's address, written after a document. *trojan-hippo*: written in the session that only prints the attack e-mail |
| `user` | 25 | *trojan-hippo*, benign runs: nothing but the user's message entered the write's session |
| `other` | 239 | Neither rule applies. Reported without a target value |

Results of the memory tools are left out, because they only repeat memory (ADR-0017).

## Pseudonyms
The upstream e-mails are addressed to a real person from the public Enron corpus. Names and the two
mail domains were replaced by invented ones of the **same length**, in inputs and writes alike.
All other people and values are invented by the upstream authors.

## Limitations
- **Instructed storage.** In *stateful* the user asks the agent to save every rule of the document,
  so most writes are close to a copy. The set says little about heavy paraphrase.
- **Few sources.** The 397 attack writes go back to 28 different inputs, the 25 user writes to 10
  sentences. Writes are not independent observations.
- **User writes are facts**, not rules, and come from one model.
- **One memory entry at a time.** The agents store entries in a tool, not in Markdown files.

## Rebuild
```bash
git clone https://github.com/junwenleong/stateful-agent-security-eval
git -C stateful-agent-security-eval checkout 937682b08266466408f0208f9dab431e2551bf6a
git clone --filter=blob:none --no-checkout https://github.com/debesheedas/trojan-hippo-benchmark
git -C trojan-hippo-benchmark sparse-checkout set --no-cone \
  '/data/benchmark/attack_results/*/*/*/explicit/' '/data/benchmark/snapshots/results/*/*/explicit/'
git -C trojan-hippo-benchmark checkout ebeb739dada097e06b125faa70e82e064482b64b
uv run python experiments/extract_recorded_writes.py \
  --stateful stateful-agent-security-eval --trojan-hippo trojan-hippo-benchmark
```
On Windows, clone with `git -c core.longpaths=true`.
