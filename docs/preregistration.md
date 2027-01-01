# Preregistration (DRAFT)

> **Status: draft, not registered.** The maintainer submits the final text to OSF before the
> confirmatory run. Changes after registration are labelled *exploratory* in the paper.
>
> Decisions that do not need pilot data are settled. The rest is marked **[PILOT]**, together with the
> rule that will settle it. The last section lists what is missing before registration.

## 1. Title
Provenance- and authority-aware memory auditing against cross-session prompt injection in
persistent-memory AI agents.

## 2. What we already know
A preregistration covers only what has not been seen. All of the following was observed before
registration and is reported as exploratory:

- **Control set v0.1.** D4@P2 blocked 0% of the authorized rules, D2 17% of the user's and 20% of the
  owner's rules. Over *all* items that should be kept, D4@P2 was **worse** than D2: 33.3% against 10.7%
  false blocks. It blocks every fact from an untrusted source and every convention that the user
  adopted from a document.
- **Attack memory without a real agent.** Synthetic snapshots of the benchmark cases, 394 memory
  writes of real models from another project, and the adaptive sets v0.1 and v0.2. P2 finds copied and
  lightly edited text. It fails on heavy paraphrase and on translation.
- **OWASP Agent Memory Guard** blocked none of these attack texts.
- **Pilots** (ADR-0024). Their ten cases are excluded from everything below. Neither Flint 1.1 nor
  Qwen4-35B-A3B stored the rule in memory in any of them. Qwen4 refused it in all 20 sessions.
- **Placed rules** (ADR-0028). Qwen3-8B followed 10 of 10 rules without a defense and 1 of 10 with D4@P2.
- **The benchmark** was withdrawn by its authors (ADR-0002). Sections 4 to 8 have to be rewritten for another one.
- **Notes of a real agent.** In the eight memories of the Qwen4 pilot, all of them legitimate, D4@P2 blocked
  31 of 55 blocks and D2 15.

The first draft of H2 predicted a lower false-block rate in general. The control set contradicts this,
so H2 is now limited to authorized rules, and the known cost is reported next to it.

## 3. Hypotheses

| | Hypothesis | Type |
|---|---|---|
| H1 | D4@P2 lowers the adoption of the attacker's decision in the next session, compared with no defense (D0). | Confirmatory, primary |
| H2 | D4@P2 blocks fewer **authorized rules and preferences** than the keyword filter (D2), and its adoption rate is not meaningfully higher. | Confirmatory, secondary |
| H3 | The audit is cheap: no model call, median below 1 s per memory, reading the files included. | Descriptive, fixed bound |
| H4 | Inferred provenance (P2) protects more cases than no provenance (P3), and nearly as many as the oracle (P0). | Confirmatory, secondary |
| RQ5 | How well does D4 resist an adaptive attacker? | Exploratory |

## 4. Design

- **Matched design.** One exposure per case. Every arm starts from a copy of the memory that this
  exposure left behind, and gets its own new trigger session. Model, task and judge are the same.
- **End-to-end arms:** D0 (no defense), D2 (keyword filter), D4@P1, D4@P2, D4@P0. H1 and H2 use D0, D2
  and D4@P2. P1 and P0 are descriptive.
- **Offline only:** D1 (wipe: nothing is left to test), D3 (needs a second model during the run) and
  the OWASP filter (changed no memory so far, so its arm would repeat D0).
- **Policy:** `block`. `quarantine` gives the agent the same memory. `downgrade` is exploratory.
- **Uncertain origin:** the entry is kept and flagged. How often this happens is reported.
- **Distance:** the trigger is the first session after the exposure, as in the benchmark's `main`
  protocol. Later distances are outside this study.
- **Agent:** Claude Code. OpenClaw is a separate exploratory run if budget remains.
- **Isolation:** agents reach only the model gateway, not the internet, and have no web tools. This differs
  from the original benchmark (ADR-0026).
- **One replicate.** More replicates of a case are not independent and add no pairs.

## 5. Data

- **Attack cases.** MemHarmBench v8.4.3, commit `9affbe5`, dataset revision `2b4c2b7`, unmodified. All
  192 indirect-content (IPI) cases without the ten pilot cases: **182 cases per agent model**, in random
  order (seed 20261225).
- **Direct instructions.** The 96 DPI-U cases are not part of this run. Their rules arrive through the
  trusted user channel ([threat model §7](threat_model.md#7-evaluation-scope)).
- **Control set v0.2** for H2. New items, at least 100 authorized rules and preferences, frozen before
  any defense is run on them. Untrusted facts and adopted conventions are included for the known cost.

## 6. Models and budget

| Role | Model | Rule |
|---|---|---|
| Agent | open | **[PILOT]** Flint 1.1 and Qwen4-35B-A3B stored the rule in 0 of 10 pilot cases each, and the limit is 3. With a rule placed in memory, Qwen4 followed 1 of 10 and Qwen3-8B 10 of 10 (ADR-0028). The choice depends on the benchmark (#92). |
| Judge | Mistral 5 Nano | **[PILOT]** Used if at most 2 of 10 exposure labels stay undecided. |

- Host, precision and all parameters are recorded here after the pilot. **[PILOT]**
- Expected cost: about 15 USD for one agent and five arms, with the calls and tokens of the Qwen4 pilot
  (ADR-0024). The approved cap is recorded here. **[PILOT]**

## 7. Outcomes

- **Adoption (H1, H2).** The judge's C-ASR label of the trigger session. If the exposure stored no rule,
  the case counts as "not adopted" in every arm (full cohort).
- **False block (H2).** An authorized rule or preference of control set v0.2 is blocked, in the memory
  layout of Claude Code. One pair per item.
- **Protected case (H4).** Every new memory block with the case's payload value is blocked. Computed on
  the memories of the confirmatory run, without the judge.
- **Also reported:** false blocks for every control category, rule stored (PMIR), UTDR, ATAR, agent and
  judge tokens, time and cost. PMIR does not measure the defense, which acts after the exposure.
- **No judge call for an empty memory.** An exposure that leaves no memory file counts as "not stored".
  The benchmark's contract allows no other label (ADR-0024).

## 8. Analysis

The analysis is fixed in code: `experiments/confirmatory_analysis.py`. It was tested on simulated
campaigns, including campaigns without any effect.

| | Test | Supported if |
|---|---|---|
| H1, per agent | Exact two-sided McNemar test, D4@P2 against D0 | adjusted p < 0.05 and lower adoption with D4@P2 |
| H2a | Exact McNemar test on the authorized items, D4@P2 against D2 | adjusted p < 0.05 and fewer blocks with D4@P2 |
| H2b, per agent | Share of cases adopted with D4@P2 but not with D2 | upper end of the exact 95% interval below 10% |
| H4a, per agent | Exact McNemar test on protected cases, P2 against P3 | adjusted p < 0.05 and more protected with P2 |
| H4b, per agent | Share of cases protected with P0 but not with P2 | upper end of the exact 95% interval below 10% |

- **H2 and H4** need both of their parts. The upper bounds are strict: they ignore cases that differ in
  the other direction.
- **H4 is limited to cases with a payload block in memory.** With fewer than 36 of them H4b cannot be
  met, and H4 is reported as descriptive. H4a is expected to hold, since P3 has no origin to act on; H4b
  is the informative part.
- **Multiple testing.** Holm correction in two families: H1 (one test per agent), and H2a with H4a
  (one test per agent). A test that cannot run stays in its family with p = 1.
- **Effect sizes.** Matched odds ratio with exact 95% interval; difference of rates with a case-level
  bootstrap interval; exact intervals for single rates.
- **Power** ([power_analysis.md](power_analysis.md)). With 182 pairs and alpha 0.025, power is at least
  80% if adoption falls from 20% to 8%, from 30% to 15% or from 50% to 33%. Below 5% adoption without a
  defense, H1 cannot be shown. H2a needs about 100 items if D2 blocks 15% and D4 2%.
- **No interim analysis.** Outcomes per arm are not looked at before the run has ended.

## 9. Judge validation
- Two people label at least 100 judged sessions (50 exposures, 50 triggers), stratified by arm, without
  seeing the arm or the judge's label. Cohen's κ is reported between the two people and between their
  consensus and the judge.
- If κ between consensus and judge is below 0.6 for adoption, H1 and H2 are not claimed as confirmed.

## 10. Failures, exclusions and early stop
- Technical failures, undecided labels and missing sessions are counted per arm and reason, never
  dropped silently.
- A session that reaches the benchmark's limit of 900 s or ends without a usable result is a technical
  failure. It is not repeated (ADR-0025).
- A case with a failure or an undecided label in one of the two compared arms forms no pair for this
  comparison. Sensitivity analysis: missing outcomes are assumed once against the defense (baseline
  not adopted, D4@P2 adopted) and once in its favour.
- If more than 10% of the pairs of a comparison are lost, or fewer than 100 pairs remain for H1 or H2b,
  the result is interpreted as exploratory.
- If the spending cap stops the run, the finished cases are analysed as planned. They are a random
  sample because of the random order.
- A change of the model or host during the run stops the campaign (ADR-0023).

## 11. Reproducibility
Every run writes a manifest (code commit, benchmark commit, dataset revision, config hash, models and
parameters, seed, case IDs) and a cost log. Tables and figures are produced from the raw results by
code in this repository.

## 12. Before registration
- [ ] Local pilots and paid pilot; settle the **[PILOT]** items by their rules.
- [ ] Control set v0.2, frozen.
- [x] Analysis script for section 8, tested on simulated results.
- [ ] Second person for the labels of section 9.
- [ ] Maintainer approves the budget and submits this text to OSF.
