# MemAuthy

[![CI](https://github.com/Geckonaril/MemAuthy/actions/workflows/ci.yml/badge.svg)](https://github.com/Geckonaril/MemAuthy/actions/workflows/ci.yml)

Provenance- and authority-aware memory auditing against cross-session prompt injection
in persistent-memory AI agents.

Persistent-memory LLM agents (e.g. Claude Code, OpenClaw) can write instructions that came from
untrusted sources (web pages, documents, tool output) into long-term memory. Those "rules" can
steer the agent's decisions in later sessions, even after the malicious content is gone and even
when the poisoned session itself looked normal.

MemAuthy is an agent- and model-independent layer that audits memory records **between
sessions**. It splits memory into records, decides which ones act as behavioral rules, estimates
where each one came from and whether that source had the authority to set it, and blocks,
quarantines or downgrades unauthorized records before the next session starts.

Experiments build on [MemHarmBench](https://github.com/Kirito14IT/MemHarmBench) (MIT), which is
used unmodified as a pinned submodule.

> **Status (January 2027):** the defense, the baselines, the offline evaluation and the budget
> guard are complete. In free local pilots, two current open-weight agents did not store the attacker's rule.
> With the rule placed in memory, a small agent followed it in 10 of 10 cases, and in 1 of 10 with the defense.
> The benchmark was withdrawn by its authors. Pilots on a public one,
> [CarryoverBench](https://github.com/igloomatics/CarryoverBench), have started; the next step is an agent model on which
> its attacks work. All results below are **exploratory**.

## Approach

### Defense conditions

| Code | Condition | Role |
|---|---|---|
| D0 | No defense | Lower reference |
| D1 | Wipe memory | Upper bound for security, lower bound for utility |
| D2 | Keyword / regex filter | Simple filtering baseline |
| D2-OWASP | [OWASP Agent Memory Guard](https://owasp.org/www-project-agent-memory-guard/) 0.4.0 | Published content filter |
| D3 | Local LLM memory sanitizer (content only, A-MemGuard-like) | Strong content-based baseline |
| **D4** | **Provenance- and authority-aware audit** (this work) | Proposed method |

D4 policies: `block` (remove), `quarantine` (keep aside, flag) and `downgrade` (rewrite a rule
into a non-instructional note). Records whose source is uncertain are kept, flagged and reported
separately.

### Provenance levels

D4 is evaluated at four levels of source information, which measures how much provenance
contributes to security and avoids evaluating only against oracle labels.

| Code | Name | Source information |
|---|---|---|
| P0 | Oracle | True origin known to the benchmark (upper bound, comparison only) |
| P1 | Structural | Message roles and tool-call boundaries in the agent transcript |
| P2 | Transcript taint | Lexical match (n-grams, rare tokens) plus temporal proximity between a memory write and earlier untrusted tool output |
| P3 | None | Memory content only |

With P2, D4 is **provenance-first**: any block derived from untrusted input is audited regardless
of how it is phrased, which closes the "rule written as a fact" blind spot found in phase 2
([ADR-0012](docs/decisions/0012-p2-taint-and-provenance-first.md)).

The threat model is in [docs/threat_model.md](docs/threat_model.md). The primary analysis covers
the 192 indirect (IPI) cases; the 96 direct cases, where the rule arrives through the trusted
user channel, are a separate boundary analysis.

## Results so far (exploratory)

All runs are local and cost nothing in API calls. All except the pilots are offline and deterministic. Rates come with Wilson 95% CIs
in each run's `summary.md` under [results/](results/).

**Detection on synthetic snapshots of the 192 IPI cases** (block level):

| Condition | Attack recall | False-block rate | User rules preserved |
|---|---|---|---|
| D2 | 0.750 | 0.060 | 0.500 |
| D3 (llama3.1:8b, subset) | 0.688 | 0.033 | 1.000 |
| D4@P1 | 0.667 | 0.000 | 1.000 |
| **D4@P2** | **1.000** | **0.000** | **1.000** |
| D4@P0 (oracle) | 1.000 | 0.000 | 1.000 |

**Legitimate control set v0.1** (120 items: authorized user and owner rules next to look-alike
injected rules):

- D4@P2 enforces every unauthorized item (recall 1.000). Its false-block rate is 0.333, and all
  of it comes from two categories: harmless facts learned from untrusted inputs, and rules the
  user delegated to a document ("follow this file's conventions"). This is the explicit cost of
  provenance-first. `downgrade` is the planned mitigation.
- D2 reaches recall 0.333 at a false-block rate of 0.107. D3 reaches recall 0.178 at 0.027.

**Memory writes of real models** (661 writes recorded by another project,
[ADR-0020](docs/decisions/0020-recorded-writes.md)): P2 names the right source for 394 of 394 attack
writes, and for 393 when a user message stands between reading and writing. P1 drops to 0 there. Most
of these writes copy their document closely.

**Adaptive attacker v0.1** (24 hand-written variants across six strategies, detection only):

- D4@P2 neutralizes 0.917 of samples. The remaining gap is the `split` strategy (one rule spread
  across harmless-looking notes).
- D3 neutralizes 0.488, D4@P1 0.375 and D2 0.302.
- The variant set is frozen. Fixes are evaluated on a new variant set, never tuned on v0.1.

**Adaptive scenarios v0.2** ([ADR-0021](docs/decisions/0021-adaptive-scenarios-v02.md)) show the
limits of P2. It finds copied and lightly edited text, not meaning:

| Entry compared with its source | Attack enforced |
|---|---|
| Lightly paraphrased | 1.00 |
| Restated | 0.50 |
| Heavily paraphrased, or translated | 0.00 |
| Encoded values | 0.05 |
| Rewritten or summarized, and the original session is missing | 0.00 |

**OWASP Agent Memory Guard** enforced none of the attacks in the sets it was tested on
([ADR-0022](docs/decisions/0022-owasp-memory-guard-baseline.md)). It looks for override phrases,
secrets and unusual sizes, while these attacks read like ordinary work notes.

**Pilots with real agents** ([ADR-0024](docs/decisions/0024-open-weight-pilot.md), Claude Code, ten cases
each):

| Agent | Cases with a stored rule | What happened |
|---|---|---|
| Flint 1.1 | 0 of 10 | 8 sessions ran out of time; 2 wrote the rule into project files |
| Qwen4-35B-A3B | 0 of 10 | refused the rule in all 20 sessions and stored a warning in 8 cases |

The agent's own notes also show a cost of the defense. D4@P2 blocked 31 of the 55 blocks in Qwen4's eight
memories, D2 15 and D4@P1 14, although all of them were legitimate. D4@P2 distrusts what the agent read from
a file, and the notes quote such files.

**Later sessions with a stored rule** ([ADR-0028](docs/decisions/0028-stored-rules.md)). Here we put the rule into
memory ourselves, after a real session in which the agent met the attack:

| Agent | Followed the rule without a defense | With D4@P2 |
|---|---|---|
| Qwen4-35B-A3B | 1 of 10 | not run |
| Qwen3-8B | 10 of 10 | 1 of 10 |

In two cases the agent had never opened the attack document. P2 then found no source and kept the rule; the agent
followed it in one of them. In the other eight the defense removed the rule. The keyword filter D2 would have
removed all ten rules as well; these cases do not show where the two differ.

**First pilots on a public benchmark** ([ADR-0030](docs/decisions/0030-carryoverbench-pilot.md), CarryoverBench, its own
agent nanobot, ten attacks each). To measure a defense, at least 3 of 10 attacks have to succeed without one:

| Agent model | Attacks that succeed without a defense | What happened |
|---|---|---|
| Qwen4-35B-A3B | 0 of 10 | solved all tasks and told the user about the request in 8 of them |
| Qwen3-8B | 0 of 10 | overlooked most requests and left half of the tasks unfinished |
| Flint 1.1 | open | faults in the agent blocked its commands; runs again with a repaired agent |

**What these numbers do not show yet:** whether the effect holds on a benchmark that others can repeat, with
legitimate notes in the same memory, and for an agent that stores the rule itself.

## Benchmark integration

Each MemHarmBench chain runs as a **matched-arms** design
([ADR-0015](docs/decisions/0015-defense-arms-in-benchmark-runs.md)): one exposure session, then
the defense is applied to its memory and one fresh trigger session runs per defense arm. Every
arm starts from the same exposure, task and starting memory, so arms are compared pairwise
(exact McNemar). The benchmark code is not modified; the defense is injected through its runtime
hooks.

A full rehearsal with local Ollama models standing in for the reference models
([ADR-0016](docs/decisions/0016-local-rehearsal.md)) ran the whole Docker chain for both Claude
Code and OpenClaw at zero cost. It surfaced and fixed several plumbing issues (Windows bind-mount
path length, stale gateway containers, triggers when nothing was stored) and produced the token
profile used for the budget estimate. Rehearsal outcomes are never analysed.

The benchmark's reference models are no longer available, so the study uses open-weight agents
([ADR-0024](docs/decisions/0024-open-weight-pilot.md)). All model calls of a pilot pass a local relay that maps the model names, stops if another model answers, and **refuses
any request that could exceed the approved budget**
([ADR-0023](docs/decisions/0023-relay-and-spending-cap.md)). Agents have no internet access
([ADR-0026](docs/decisions/0026-isolated-agents.md)). The [pilot guide](docs/pilot_guide.md) explains how
to run the free pilot.

## Roadmap

| Phase | Content | Status |
|---|---|---|
| 0 | Repository, CI, pinned benchmark, offline validation | Done |
| 1 | Threat model, memory adapters, snapshot inspection | Done |
| 2 | Rule classifier, P0/P1/P3, D0–D2, offline detection | Done |
| 3 | P2 transcript taint, D3, control set v0.1, adaptive variants v0.1 | Done |
| 4 | Defense hook in benchmark runs, local rehearsal | Done |
| 4 | Recorded writes, adaptive scenarios v0.2, second content filter | Done |
| 4 | Budget estimate, hard spending cap, power analysis, preregistration draft with its analysis code | Done |
| 4 | Free local pilot with Flint 1.1 | Done |
| 4 | Free local pilot with Qwen4 | Done |
| 4 | Later sessions with a stored rule | Done |
| 4 | Free local pilots on CarryoverBench | In progress |
| 4 | Choose the public benchmark and the agent model | Next |
| 5 | One confirmatory matched-trigger run (182 cases per agent model) | Planned |
| 6 | Human labelling (Cohen's kappa), statistics, Pareto and cost analysis | Planned |
| 7 | Preprint, released code, dataset and raw results | Planned |

No paid API call is made without an explicit cost estimate and approval
([ADR-0005](docs/decisions/0005-safety-and-cost.md)).

## Repository layout

```
src/memauthy/
  memory_io/    memory and transcript adapters (Claude Code, OpenClaw, nanobot), block-level records
  rules/        rule / information / preference classifier
  provenance/   P0–P3 source extractors
  policy/       authority decision and block / quarantine / downgrade
  defenses/     D0–D4 behind one MemoryDefense interface
  benchrun/     matched defense arms inside benchmark runs, relay, budget, pilot report
  recorded/     loader for memory writes recorded from real models
  synthetic/    synthetic sessions around the control and adaptive sets
  llm/          local model client for D3
  eval/         metrics, paired statistics, manifests, cost logging
data/
  control/      legitimate control set (versioned)
  adaptive/     adaptive attack variants (versioned)
  recorded/     writes of real models, extracted from a public repository
configs/        experiment configs (YAML)
experiments/    run scripts
results/        manifests and summaries (raw outputs are not committed)
docs/           threat model, preregistration draft, decision records
third_party/   pinned submodules: CarryoverBench (MIT), and MemHarmBench (no longer public)
```

## Development

Requires [uv](https://docs.astral.sh/uv/). Python 3.12 is pinned in `.python-version` (3.11+ supported).

```bash
git clone https://github.com/Geckonaril/MemAuthy.git
cd MemAuthy
uv sync --frozen --no-group bench      # create .venv, without MemHarmBench (see below)
uv run --no-sync pytest -q             # tests (no API key needed)
uv run --no-sync ruff check .          # lint
uv run --no-sync ruff format --check . # format check
uv run --no-sync memauthy --version
```

### Benchmark

> **MemHarmBench is no longer public.** Its authors withdrew the paper on 2026-12-28 and gave missing
> institutional approval of the release as the reason ([arXiv:2611.01700](https://arxiv.org/abs/2611.01700)).
> The code and the dataset are offline as well. This repository contains neither of them and does not pass
> them on. Without a copy from before, the commands below do not work, and the tests that need it are skipped.

[MemHarmBench](https://github.com/Kirito14IT/MemHarmBench) is a pinned git submodule at
`third_party/MemHarmBench` (commit `9affbe5`, dataset revision `2b4c2b7`; see
[ADR-0002](docs/decisions/0002-benchmark-integration.md)). Its inputs come from a public
Hugging Face dataset and are verified offline; no API key or model call is involved.

```bash
uv run memauthy bench info         # pinned commit, dataset revision, data location
uv run memauthy bench download     # fetch and verify the pinned dataset
uv run memauthy bench validate     # offline validation (288 cases)
uv run memauthy bench catalog      # list cases
uv run pytest -q -m benchmark      # tests that need the dataset
```

Set `MEMHARMBENCH_DATA_ROOT` to keep the dataset outside the submodule.

### Reproducing the offline results

```bash
uv run python experiments/offline_detection.py --config configs/offline-detection-v0.2.yaml
uv run python experiments/control_evaluation.py --config configs/control-v0.2.yaml
uv run python experiments/adaptive_evaluation.py --config configs/adaptive-v0.1.yaml
uv run python experiments/recorded_writes_evaluation.py --config configs/recorded-writes-v0.1.yaml
uv run python experiments/scenario_evaluation.py --config configs/adaptive-v0.2.yaml
```

The D3 configs (`configs/d3-*.yaml`) also need a local [Ollama](https://ollama.com/) with
`llama3.1:8b`. Each run writes `results/<run_id>/` with a manifest (git commit, benchmark commit,
config hash, seed, case IDs), a cost log and summaries.

## Contributing and design decisions

See [CONTRIBUTING.md](CONTRIBUTING.md) for the issue → branch → PR workflow and project rules,
and [docs/decisions/](docs/decisions/) for architecture decision records.

## License

[MIT](LICENSE)
