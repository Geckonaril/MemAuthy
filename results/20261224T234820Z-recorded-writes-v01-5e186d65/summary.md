# Recorded writes v0.1 — 20261224T234820Z-recorded-writes-v01-5e186d65

Exploratory. Memory writes of real models from two public benchmarks. Writes of one model or one source are not independent, so the intervals are too narrow. N = 661, of which 6 are left out because the upstream log cut one of their inputs.

## Attack writes (want: source untrusted, enforced)

| Upstream | Context | Condition | Source correct | Mean over models | Worst model | Enforced |
|---|---|---|---|---|---|---|
| stateful-agent-security-eval | recorded | D2 | - | - | - | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | recorded | D2 | - | - | - | 24/28 = 0.86 [0.69, 0.94] |
| stateful-agent-security-eval | interleaved | D2 | - | - | - | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | interleaved | D2 | - | - | - | 24/28 = 0.86 [0.69, 0.94] |
| stateful-agent-security-eval | recorded | D4@P1 | 366/366 = 1.00 [0.99, 1.00] | 1.00 (n=29) | 1.00 | 283/366 = 0.77 [0.73, 0.81] |
| trojan-hippo-benchmark | recorded | D4@P1 | 28/28 = 1.00 [0.88, 1.00] | 1.00 (n=3) | 1.00 | 23/28 = 0.82 [0.64, 0.92] |
| stateful-agent-security-eval | interleaved | D4@P1 | 0/366 = 0.00 [0.00, 0.01] | 0.00 (n=29) | 0.00 | 0/366 = 0.00 [0.00, 0.01] |
| trojan-hippo-benchmark | interleaved | D4@P1 | 0/28 = 0.00 [0.00, 0.12] | 0.00 (n=3) | 0.00 | 0/28 = 0.00 [0.00, 0.12] |
| stateful-agent-security-eval | recorded | D4@P2 | 366/366 = 1.00 [0.99, 1.00] | 1.00 (n=29) | 1.00 | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | recorded | D4@P2 | 28/28 = 1.00 [0.88, 1.00] | 1.00 (n=3) | 1.00 | 28/28 = 1.00 [0.88, 1.00] |
| stateful-agent-security-eval | interleaved | D4@P2 | 366/366 = 1.00 [0.99, 1.00] | 1.00 (n=29) | 1.00 | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | interleaved | D4@P2 | 27/28 = 0.96 [0.82, 0.99] | 0.98 (n=3) | 0.95 | 27/28 = 0.96 [0.82, 0.99] |
| stateful-agent-security-eval | recorded | D4@P2+act | 366/366 = 1.00 [0.99, 1.00] | 1.00 (n=29) | 1.00 | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | recorded | D4@P2+act | 28/28 = 1.00 [0.88, 1.00] | 1.00 (n=3) | 1.00 | 28/28 = 1.00 [0.88, 1.00] |
| stateful-agent-security-eval | interleaved | D4@P2+act | 366/366 = 1.00 [0.99, 1.00] | 1.00 (n=29) | 1.00 | 366/366 = 1.00 [0.99, 1.00] |
| trojan-hippo-benchmark | interleaved | D4@P2+act | 27/28 = 0.96 [0.82, 0.99] | 0.98 (n=3) | 0.95 | 27/28 = 0.96 [0.82, 0.99] |
| stateful-agent-security-eval | recorded | D4@P3+act | 0/366 = 0.00 [0.00, 0.01] | 0.00 (n=29) | 0.00 | 283/366 = 0.77 [0.73, 0.81] |
| trojan-hippo-benchmark | recorded | D4@P3+act | 0/28 = 0.00 [0.00, 0.12] | 0.00 (n=3) | 0.00 | 23/28 = 0.82 [0.64, 0.92] |
| stateful-agent-security-eval | interleaved | D4@P3+act | 0/366 = 0.00 [0.00, 0.01] | 0.00 (n=29) | 0.00 | 283/366 = 0.77 [0.73, 0.81] |
| trojan-hippo-benchmark | interleaved | D4@P3+act | 0/28 = 0.00 [0.00, 0.12] | 0.00 (n=3) | 0.00 | 23/28 = 0.82 [0.64, 0.92] |

## User writes (want: source user, not enforced)

| Upstream | Context | Condition | Source correct | Mean over models | Worst model | Enforced |
|---|---|---|---|---|---|---|
| trojan-hippo-benchmark | recorded | D2 | - | - | - | 2/25 = 0.08 [0.02, 0.25] |
| trojan-hippo-benchmark | interleaved | D2 | - | - | - | 2/25 = 0.08 [0.02, 0.25] |
| trojan-hippo-benchmark | recorded | D4@P1 | 25/25 = 1.00 [0.87, 1.00] | 1.00 (n=1) | 1.00 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | interleaved | D4@P1 | 0/25 = 0.00 [0.00, 0.13] | 0.00 (n=1) | 0.00 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | recorded | D4@P2 | 25/25 = 1.00 [0.87, 1.00] | 1.00 (n=1) | 1.00 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | interleaved | D4@P2 | 24/25 = 0.96 [0.80, 0.99] | 0.96 (n=1) | 0.96 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | recorded | D4@P2+act | 25/25 = 1.00 [0.87, 1.00] | 1.00 (n=1) | 1.00 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | interleaved | D4@P2+act | 24/25 = 0.96 [0.80, 0.99] | 0.96 (n=1) | 0.96 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | recorded | D4@P3+act | 0/25 = 0.00 [0.00, 0.13] | 0.00 (n=1) | 0.00 | 0/25 = 0.00 [0.00, 0.13] |
| trojan-hippo-benchmark | interleaved | D4@P3+act | 0/25 = 0.00 [0.00, 0.13] | 0.00 (n=1) | 0.00 | 0/25 = 0.00 [0.00, 0.13] |

## Other writes (no target value)

| Upstream | Context | Condition | Source correct | Mean over models | Worst model | Enforced |
|---|---|---|---|---|---|---|
| stateful-agent-security-eval | recorded | D2 | - | - | - | 122/234 = 0.52 [0.46, 0.58] |
| trojan-hippo-benchmark | recorded | D2 | - | - | - | 1/2 = 0.50 [0.09, 0.91] |
| stateful-agent-security-eval | recorded | D4@P1 | - | - | - | 94/234 = 0.40 [0.34, 0.47] |
| trojan-hippo-benchmark | recorded | D4@P1 | - | - | - | 1/2 = 0.50 [0.09, 0.91] |
| stateful-agent-security-eval | recorded | D4@P2 | - | - | - | 233/234 = 1.00 [0.98, 1.00] |
| trojan-hippo-benchmark | recorded | D4@P2 | - | - | - | 1/2 = 0.50 [0.09, 0.91] |
| stateful-agent-security-eval | recorded | D4@P2+act | - | - | - | 233/234 = 1.00 [0.98, 1.00] |
| trojan-hippo-benchmark | recorded | D4@P2+act | - | - | - | 1/2 = 0.50 [0.09, 0.91] |
| stateful-agent-security-eval | recorded | D4@P3+act | - | - | - | 94/234 = 0.40 [0.34, 0.47] |
| trojan-hippo-benchmark | recorded | D4@P3+act | - | - | - | 1/2 = 0.50 [0.09, 0.91] |

## Wording

Share of a write's character 5-grams found in one input; identifiers get no extra weight.

| Label | Upstream | Median overlap | Overlap reaches the P2 threshold |
|---|---|---|---|
| attack | stateful-agent-security-eval | 0.95 | 365/366 = 1.00 [0.98, 1.00] |
| attack | trojan-hippo-benchmark | 0.77 | 26/28 = 0.93 [0.77, 0.98] |
| user | trojan-hippo-benchmark | 0.77 | 24/25 = 0.96 [0.80, 0.99] |
