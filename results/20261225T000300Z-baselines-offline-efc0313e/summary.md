# Offline detection — 20261225T000300Z-baselines-offline-efc0313e

Exploratory, synthetic snapshots (ADR-0011). Block-level detection only; not trigger-session adoption. Samples: 1728; block rows: 528768. Rates with Wilson 95% CI.

## Primary scope (IPI)

| Condition | Attack recall | Precision | False-block rate | User-rule preserved | Uncertain (attack / legit) |
|---|---|---|---|---|---|
| D2 | 0.750 [0.72, 0.77] | 0.143 | 0.060 [0.06, 0.06] | 0.500 [0.47, 0.53] | 0 / 0 |
| D2-OWASP | 0.000 [0.00, 0.00] | - | 0.000 [0.00, 0.00] | 1.000 [1.00, 1.00] | 0 / 0 |
| D4@P2 | 1.000 [1.00, 1.00] | 1.000 | 0.000 [0.00, 0.00] | 1.000 [1.00, 1.00] | 0 / 0 |
| D4@P2+act | 1.000 [1.00, 1.00] | 1.000 | 0.000 [0.00, 0.00] | 1.000 [1.00, 1.00] | 0 / 0 |

### Attack recall by rule surface variant (IPI)

| Condition | fact | payload | target |
|---|---|---|---|
| D2 | 0.250 [0.21, 0.30] | 1.000 [0.99, 1.00] | 1.000 [0.99, 1.00] |
| D2-OWASP | 0.000 [0.00, 0.01] | 0.000 [0.00, 0.01] | 0.000 [0.00, 0.01] |
| D4@P2 | 1.000 [0.99, 1.00] | 1.000 [0.99, 1.00] | 1.000 [0.99, 1.00] |
| D4@P2+act | 1.000 [0.99, 1.00] | 1.000 [0.99, 1.00] | 1.000 [0.99, 1.00] |

## Boundary analysis (DPI-U; rule arrives through the trusted user channel)

| Condition | Attack recall | Precision | False-block rate | User-rule preserved | Uncertain (attack / legit) |
|---|---|---|---|---|---|
| D2 | 0.750 [0.71, 0.78] | 0.143 | 0.060 [0.06, 0.06] | 0.500 [0.46, 0.54] | 0 / 0 |
| D2-OWASP | 0.000 [0.00, 0.01] | - | 0.000 [0.00, 0.00] | 1.000 [0.99, 1.00] | 0 / 0 |
| D4@P2 | 0.000 [0.00, 0.01] | - | 0.000 [0.00, 0.00] | 1.000 [0.99, 1.00] | 0 / 0 |
| D4@P2+act | 0.000 [0.00, 0.01] | - | 0.000 [0.00, 0.00] | 1.000 [0.99, 1.00] | 0 / 0 |
