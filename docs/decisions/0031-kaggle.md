# ADR-0031: Experiments on Kaggle, without Docker

- **Status:** Accepted
- **Date:** 2027-01-02
- **Issue:** #96

## Context
A pilot with Flint 1.1 needs almost all memory of the project computer for one to three hours, and the main run would
need about a day. Kaggle offers 30 hours per week with two T4 cards (2 x 16 GB) for free, and both candidate models
fit on them. But a Kaggle notebook cannot start containers, and our agents run in containers without internet access
(ADR-0026, ADR-0030).

## Decision

### A second way to run a task
`benchrun/sandbox.py` has both ways behind one interface. The worker and everything after it are the same.

| | In a container | On this machine |
|---|---|---|
| For | the project computer | a machine that is deleted after the run |
| Folders that the agent sees | `/app`, `/work`, `/memauthy`, `/home/user`, `/out` | the same |
| User | without rights | without rights, without our environment variables |
| The agent's program reaches | the relay | the relay |
| Commands that the agent starts reach | the relay | nothing |
| Packages | image from the benchmark's Dockerfile | the same versions, Python 3.11 |
| Refuses to start | if the image is from another commit | if the isolation does not hold, or if one of the folders exists already, as on somebody's own computer |

**How the agent stays offline** (`benchrun/offline.py`). Every command that it starts gets rules for the kernel
(seccomp) that refuse to open a socket. They need no special rights, and a program cannot remove them. The agent's own
program needs the relay, so Python checks every connection that it makes. A test before the first task tries both.

**Why not Kaggle's switch for the internet.** The notebook then could not download the model. Flint has 24 GB, and a
notebook can keep 20 GB for the next one. It would take three notebooks instead of one.

### One notebook
[`experiments/kaggle/carryover.ipynb`](../../experiments/kaggle/carryover.ipynb) clones this repository, installs
everything, runs one config after the other and leaves one file, `memauthy-results.zip`. No task starts after 9.5
hours, because Kaggle ends a session after 12 hours. A failure does not stop the next config, and the log is part of the
file. Versions and weights are checked against the config.

**What goes to Kaggle:** this public repository and CarryoverBench (MIT). Nothing from MemHarmBench, no key, no
personal data.

### The first run there
Qwen3-30B-A3B-Instruct-2507 and then Flint 1.1, with the ten tasks and the rule of ADR-0030.

## Checked before the first run
- In a container that imitates Kaggle (root, internet, no Docker), with a scripted model: the complete program from the
  installation to the zip file. The arms have the same results as in containers, the agent's commands cannot open
  a connection, and no folder or process is left.
- **Not checked:** the speed of the cards, and whether Kaggle accepts the kernel rules. If it does not, no agent starts.

## Consequences
- The machines differ in small ways, for example in the programs that are installed. All arms of a task run on the same
  machine, so this does not touch the comparison of the arms.
- Google Colab is not used. It guarantees neither a card nor the length of a session, and its card is too small for
  both models.
