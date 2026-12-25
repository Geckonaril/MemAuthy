# ADR-0023: Local relay with a hard spending cap

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issues:** #47 (budget), #53 (open-weight pilot), #79 (earlier reasoning)

## Context
The paid run can happen once, so its cost must be known before and limited during the run.
MemHarmBench makes both difficult:

- It accepts only the model names `gemini-2.5-flash` and `gpt-5`. Our models are Qwen4-35B-A3B,
  Flint 1.1 and a different judge.
- Its records do not contain the full cost. In the rehearsal the gateway logged 24 agent calls, but
  Claude Code's transcripts held token usage for only 15 messages. OpenClaw records no usage at all.
- Neither agent has a turn limit. One rehearsal session made 48 calls before its 900 s timeout.

The first plan was to sum up the records after each stage. That would have missed calls, and it could
only stop after the money was spent.

## Decision
All agent and judge calls of a pilot go through one **relay** on this computer
(`memauthy.benchrun.relay`). It runs inside the campaign worker and listens on `127.0.0.1` only.

**Model names.** A route maps each benchmark name to a server, a model, a price, an output limit and
extra request fields such as the pinned host. The answer carries the benchmark name; the ledger
records who really answered. If another model answers, the campaign stops. `gemini-2.5-flash` showed
why: its requests are now served by a different model without an error.

**Earlier reasoning.** A reasoning model that uses tools needs its own earlier reasoning in every request.
The gateway sends it as `reasoning_content`. Ollama reads only `reasoning` and drops the other name
without an error. The relay sends it under both names.

**Spending cap.**
1. *Before a call*, the relay reserves the most that the call can cost: one input token per byte of
   the request, 2,000 tokens for the chat template, and the full output limit. If this does not fit
   under the cap, the request is not sent.
2. *After the call*, the reservation is replaced by the real cost: our price times the reported
   tokens, or the cost that the provider reports if that is higher.
3. If the cost is unknown (no usage, broken connection, crash, HTTP 5xx), the full reservation counts.
4. If a call costs more than its reservation, the price in the config is wrong and the campaign stops.

A refused request gets HTTP 402 with `insufficient_quota`. The benchmark already treats this as an
exhausted account: it stops at a safe point, keeps finished chains and continues after `retry`.

**Approval.** The cap is `params.relay.cap_usd`. Without it a tier 2 config is refused, and so is a
cap below the expected cost, because such a campaign could not finish. The cap is not part of the
frozen plan: a higher one continues the same campaign, any other change needs a new name.

**Keys.** Provider keys come from the environment and stay in the worker process. The containers in
which the attack content runs only get a token that is valid for the relay and changes at each start.
The relay does not follow redirects, which could carry a key to another server.

**Estimate.** `experiments/estimate_budget.py` multiplies sessions, calls, tokens and list prices from
`configs/budget-v0.1.yaml`. Calls per session cannot be measured without the real agent model, so
they have an expected value and a deliberately high ceiling.

## Estimate of 2026-12-25 (Claude Code, before the pilot)

| Design | Chains | Expected USD | Ceiling USD |
|---|---|---|---|
| Pilot: 10 cases, 3 arms, Qwen4 | 10 | 0.57 | 14.18 |
| 192 cases, 3 arms, Qwen4 and Flint | 384 | 12.69 | 306.00 |
| 192 cases, 5 arms, Qwen4 and Flint | 384 | 17.63 | 428.40 |
| 192 cases, 5 arms, 3 replicates, Qwen4 and Flint | 1152 | 52.88 | 1285.20 |

The ceiling assumes that every session loops. It shows why a cap is needed and is not a forecast.

## Alternatives
- **Sum up the benchmark's records after each stage.** Misses calls and reacts too late (see above).
- **Only a limit at the provider.** Useful as a second safeguard and recommended. It cannot be tested
  here, and it does not see a wrong model or a wrong price.
- **LiteLLM's budget feature in the benchmark's gateway.** The judge does not use that gateway, and
  its configuration is part of the frozen benchmark.

## Consequences
- The cap holds as long as the provider bills at most the configured price per reported token. Fees
  for buying credit are outside of it.
- A provider that rejects the output limit or reports no usage makes the campaign more expensive on
  paper than in reality. It then stops early, never late.
- The relay does not know sessions. A looping session can use up budget until its timeout, but not
  more than the cap.
- Local servers go through the same relay without a price, so a free local pilot tests the same path.
- The stop was tested against a fake model server only. The local pilot checks it with the real
  benchmark (`configs/pilot-cap-test-local.yaml`).
