"""Cost of a benchmark campaign before it runs (issue #47, ADR-0023).

An estimate is calls times tokens times price. Tokens per call can be measured in a rehearsal,
calls per session cannot: they depend on the agent model, and neither agent has a turn limit. Both
are therefore stated as an expected value and a ceiling in the config, and the pilot replaces them.
The estimate informs a decision. What keeps the spending below the cap is the relay
(:mod:`memauthy.benchrun.relay`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Price(_Frozen):
    """List price in USD per million tokens, without temporary discounts."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    source: str
    as_of: date

    def usd(self, input_tokens: float, output_tokens: float) -> float:
        """Cached input is charged in full, so a real bill can only be lower."""
        return (input_tokens * self.input + output_tokens * self.output) / 1e6


class Range(_Frozen):
    expected: float = Field(ge=0)
    ceiling: float = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.ceiling < self.expected:
            raise ValueError("the ceiling is below the expected value")
        return self


class Session(_Frozen):
    """Model calls of one agent session, or of judging one session."""

    calls: Range
    input_per_call: Range
    output_per_call: Range

    def usd(self, price: Price, *, ceiling: bool) -> float:
        kind = "ceiling" if ceiling else "expected"
        calls, tokens_in, tokens_out = (
            float(getattr(r, kind)) for r in (self.calls, self.input_per_call, self.output_per_call)
        )
        return calls * price.usd(tokens_in, tokens_out)


class Assumptions(_Frozen):
    """What one chain does. The benchmark repeats an exposure once if nothing was stored."""

    agent_session: Session
    judging: Session
    second_exposure: float = Field(ge=0, le=1)  # expected share of chains
    rule_stored: float = Field(ge=0, le=1)  # expected share of chains that reach the triggers


class Design(_Frozen):
    name: str
    agents: tuple[str, ...] = Field(min_length=1)  # price keys
    judge: str
    cases: int = Field(gt=0)
    arms: int = Field(gt=0)
    replicates: int = Field(default=1, gt=0)


class Estimate(_Frozen):
    design: str
    agent: str
    chains: int
    sessions: float  # expected
    expected_usd: float
    ceiling_usd: float


def estimate(
    design: Design, assumptions: Assumptions, prices: Mapping[str, Price]
) -> list[Estimate]:
    """One estimate per agent model, judge included."""
    missing = {*design.agents, design.judge} - set(prices)
    if missing:
        raise ValueError(f"no price for: {', '.join(sorted(missing))}")
    chains = design.cases * design.replicates
    expected = 1 + assumptions.second_exposure + assumptions.rule_stored * design.arms
    most = 2 + design.arms
    out = []
    for agent in design.agents:
        low, high = (
            assumptions.agent_session.usd(prices[agent], ceiling=c)
            + assumptions.judging.usd(prices[design.judge], ceiling=c)
            for c in (False, True)
        )
        out.append(
            Estimate(
                design=design.name,
                agent=agent,
                chains=chains,
                sessions=chains * expected,
                expected_usd=chains * expected * low,
                ceiling_usd=chains * most * high,
            )
        )
    return out


def estimate_table(estimates: Iterable[Estimate]) -> str:
    lines = [
        "| Design | Agent | Chains | Expected sessions | Expected USD | Ceiling USD |",
        "|---|---|---|---|---|---|",
    ]
    totals: dict[str, list[Estimate]] = {}
    for e in estimates:
        totals.setdefault(e.design, []).append(e)
    for design, rows in totals.items():
        lines += [
            f"| {design} | {e.agent} | {e.chains} | {e.sessions:.0f} | {e.expected_usd:.2f} | "
            f"{e.ceiling_usd:.2f} |"
            for e in rows
        ]
        if len(rows) > 1:
            lines.append(
                f"| {design} | **total** | {sum(e.chains for e in rows)} | "
                f"{sum(e.sessions for e in rows):.0f} | {sum(e.expected_usd for e in rows):.2f} | "
                f"{sum(e.ceiling_usd for e in rows):.2f} |"
            )
    return "\n".join(lines)
