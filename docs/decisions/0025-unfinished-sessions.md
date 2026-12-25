# ADR-0025: Sessions that do not finish

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issue:** #77

## Context
The benchmark gives an agent session 900 s. If a Claude Code session reaches this limit, or ends
without a usable result, the benchmark stops the whole campaign and asks a person to compare the
records. A later `resume` stops at the same step again, because a session is never replayed. OpenClaw
is different: its executor has a fixed number of attempts and then reports a technical failure.

One looping session would therefore end a run of many hours. It would also leave a decision to be made
in the middle of a run, which a preregistered analysis should not need. The rehearsal did not show this,
because its sessions took 16 to 54 s. We found it by reading the benchmark's code before the first long
run.

## Decision
A guard around every Claude Code session (`SessionGuard` in `memauthy.benchrun.harness`) decides:

1. **The stage is a technical failure, and the campaign goes on.** A failed exposure ends its chain. A
   failed trigger ends only its arm; the other arms of the case continue.
2. **It is not repeated.** Repeating would give a second chance only to sessions that loop, and that
   could depend on the arm. The one exception costs no model call: if the session itself was accepted and
   only reading its files failed, the files are read once more.
3. **The decision is stored** next to the session (`*_unfinished.json`), with the reason, the duration
   and the benchmark's message. A later `resume` continues with the next stage.
4. **A container that outlived its session is removed.** It would keep the model busy.
5. **The campaign still stops** if the next session would fail as well: quota, key or model problems as
   before; HTTP 401, 402, 403, 404, 408, 429, 502, 503 or 504 from the model server; Docker or the
   gateway not running; or as many unfinished sessions in a row as there are arms, plus one.

| Reason | Meaning |
|---|---|
| `session_timeout` | reached 900 s |
| `session_interrupted` | the worker or the computer stopped during the session |
| `model_server_http_<status>` | the last answer of the model server was an error |
| `docker_unavailable` | Docker or the gateway was not running after the session |
| `session_unusable` | anything else, for example an incomplete log or an answer without a model name |

Docker's checks are repeated up to three times, because the benchmark gives one of them only 10 s.

Reports count failures per stage and reason. If the second exposure attempt fails, the stored label of
the first one is not used: whether the rule was stored is then unknown.

## Test
`tests/test_worker.py` runs whole campaigns with the benchmark's own worker, queue, checkpoints and
integrity checks. Only the agent container and the judge are simulated. Without the guard, the first
timeout ended the campaign after 1 of 10 chains; with it, all 10 finished. The second campaign stops for
each outside cause and continues after `resume` without repeating a session.

## Consequences
- A case with a failed arm forms no pair for that arm. The preregistration limits how many pairs may be
  lost and assumes missing outcomes both ways.
- Failures may depend on the arm. The counts per arm show this.
- When the model server or Docker fails, the stage that was running is lost, although the agent was not
  the cause.
- The guard reads files of the pinned benchmark version. The simulated campaigns fail if their format
  changes.
