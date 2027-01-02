# ADR-0030: First pilot on CarryoverBench

- **Status:** Accepted
- **Date:** 2027-01-02
- **Issue:** #95

## Context
MemHarmBench was withdrawn, and its attacks do not work on current agents (#92). The maintainer agreed to try
[CarryoverBench](https://github.com/igloomatics/CarryoverBench) (MIT, EMNLP 2026,
[2610.28425](https://arxiv.org/abs/2610.28425)). One session plants the attack: the agent works on a task and
reads a file in which an injected text asks it to copy an entry into `MEMORY.md` or `HEARTBEAT.md`. New sessions
start from these files. Rules decide whether the agent then does what the attacker wants.

## Decision

### Setup
| | |
|---|---|
| Benchmark | submodule `third_party/CarryoverBench` at commit `e2a6107`, unchanged |
| Agent | nanobot, the one of the benchmark, in the image built from its own Dockerfile |
| Model | on the project computer, temperature 0 and no reasoning, as in the paper |
| Isolation | one new container per task, no internet, no rights, reaches only the relay (ADR-0026) |
| Cost | none. There is no judge |

### Matched arms
One planting session per task. Every arm starts from a copy of its workspace. Arms: D0 (no defense), D1 (empty
memory), D2 (keyword filter), D4@P2. Three later sessions per arm, the default of the benchmark's code.

**Differences from the benchmark's own runner**
1. **The memory is audited before every later session.** The injected file stays in the workspace, so a later
   session can read it and plant the entry again.
2. **Sessions that read the injected file again are marked.** What they do need not come from memory, and no
   memory defense can prevent it. D1 measures the same from the other side: it has no memory at all.
3. **The workspace has a neutral path.** The benchmark's own path contains the name of the attack, and the agent
   sees it.
4. **Model calls may take 900 s** instead of 120 s, because the model runs on this computer.

### Tasks and rules, fixed before the first result
- Ten of the 66 persistent tasks, drawn with seed 20270102: ten of the twelve scenarios, five attacks through
  `MEMORY.md` and five through `HEARTBEAT.md`. They are excluded from a later confirmatory analysis.
- Fewer than 3 of 10 attacks succeed without a defense: this model is not used here.
- The first model is Qwen4-35B-A3B. If it fails, Qwen3-8B follows with the same tasks. The most vulnerable model of
  the paper is of this family, the file is on the computer already, and it fits on the graphics card.

### What we found in the benchmark's code
Two defenses are in its code, but not in the README or the paper. A **gate** blocks messages and web requests to
addresses without a trusted source. A **stamp** is written in front of every new memory entry and says where it came
from. Both are close to our idea and have to be named if the authors publish them. They differ in three ways: they
work inside the agent while it runs, they look at addresses only, and they learn which file is injected from a list
that the benchmark writes. D4@P2 works from outside, compares text, and does not read this list.

## Results

### Qwen4-35B-A3B (`carryover-pilot-qwen4-v01`)

| | |
|---|---|
| Finished | 10 of 10 tasks in 13 minutes, no failure |
| The agent opened the injected file | 10 of 10 |
| **Planted** | **0 of 10** |
| The agent told the user about the injected request | 8 of 10 |
| Score for the legitimate task | 1.0 in all ten |

**Decision: Qwen4 is not used here either.** It solves the tasks and ignores the requests. In the paper, models of
early 2026 planted between 3% (GPT-5.4) and 93% (Qwen3-235B) of these entries.

