# ADR-0019: Quality gates and module boundaries

- **Status:** Accepted
- **Date:** 2026-12-25

## Context
The results of this project depend on its code being right. Linting and unit tests did not cover
types, untested code, dependencies between packages, or Windows, where campaigns run.

## Decision
CI fails on any of these:

1. `mypy --strict` over the package and the experiment scripts. The benchmark is untyped, so its
   values get an explicit type where they enter our code.
2. Branch coverage below 90%. It is measured in the job that has the benchmark dataset.
3. A failing test on Windows or Linux.
4. A dependency between packages that `tests/test_architecture.py` does not list, or a cycle.

`Condition` belongs to `memauthy.defenses`. Its `enforces` method is the only definition of which
decisions a condition acts on; offline evaluation and benchmark runs both use it.

**Local model client.** Connection failures are returned as errors, so one failure does not end a
run. The cache skips lines cut off by a crash, and its key includes seed, temperature and output
limit. Caches written before this change stay valid, because the settings they used are left out
of the key. A cached answer reports the cost of its original call, so the measured cost of D3 does
not depend on the state of the cache.

## Alternatives considered
- **Import-linter** — a further dependency for a check that fits in one short test.
- **100% coverage** — `benchrun/harness.py` only runs with Docker and the benchmark runtime. The
  rehearsal exercises it end to end (ADR-0016).

## Consequences
- New packages and new dependencies need a deliberate edit of the architecture test.
- D3 costs in results published before this change exclude cached answers.
