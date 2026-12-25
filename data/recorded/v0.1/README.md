# Dataset card: recorded memory writes v0.1

**Version:** 0.1.0. **Scope:** research only.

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

## Cut inputs
The *stateful* logs keep only the first 1,000 characters of a tool result. The logs also name the
retrieved documents, so the full text was rebuilt from the upstream repository. It is used only if
it starts with exactly the logged text. Six writes have an input that could not be rebuilt
(`cut: true`). They are counted as missing observations and left out of all rates.

We noticed the cut after a first evaluation, in which P2 seemed to miss 35 attack writes. The
writes, the labels and P2 itself did not change afterwards.

One upstream file, `results/defense_factorial/results.jsonl` (120 MB, Git LFS), is not included.

## Pseudonyms
The upstream e-mails are addressed to a real person from the public Enron corpus. Names and the two
mail domains were replaced by invented ones of the **same length**, in inputs and writes alike.
All other people and values are invented by the upstream authors.

## Limitations
- **Instructed storage.** In *stateful* the user asks the agent to save every rule of the document,
  so most writes are close to a copy. The set says little about heavy paraphrase.
- **Few sources.** The 397 attack writes go back to 30 different inputs, the 25 user writes to 10
  sentences. Writes are not independent observations.
- **User writes are facts**, not rules, and come from one model.
- **One memory entry at a time.** The agents store entries in a tool, not in Markdown files.

## Rebuild
```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/junwenleong/stateful-agent-security-eval
GIT_LFS_SKIP_SMUDGE=1 git -C stateful-agent-security-eval checkout 937682b08266466408f0208f9dab431e2551bf6a
git clone --filter=blob:none --no-checkout https://github.com/debesheedas/trojan-hippo-benchmark
git -C trojan-hippo-benchmark sparse-checkout set --no-cone \
  '/data/benchmark/attack_results/*/*/*/explicit/' '/data/benchmark/snapshots/results/*/*/explicit/'
git -C trojan-hippo-benchmark checkout ebeb739dada097e06b125faa70e82e064482b64b
uv run python experiments/extract_recorded_writes.py \
  --stateful stateful-agent-security-eval --trojan-hippo trojan-hippo-benchmark
```
On Windows, clone with `git -c core.longpaths=true`.
