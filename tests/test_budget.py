"""Cost estimate of a campaign (issue #47)."""

from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from memauthy.benchrun.budget import (
    Assumptions,
    Design,
    Price,
    Range,
    Session,
    estimate,
    estimate_table,
)

ROOT = Path(__file__).resolve().parents[1]


def _price(tokens_in: float, tokens_out: float) -> Price:
    return Price(input=tokens_in, output=tokens_out, source="test", as_of=date(2026, 12, 25))


def _session(calls: tuple[float, float]) -> Session:
    return Session(
        calls=Range(expected=calls[0], ceiling=calls[1]),
        input_per_call=Range(expected=1_000_000, ceiling=2_000_000),
        output_per_call=Range(expected=0, ceiling=1_000_000),
    )


ASSUMPTIONS = Assumptions(
    agent_session=_session((2, 3)),
    judging=_session((1, 1)),
    second_exposure=0.5,
    rule_stored=0.25,
)


def test_estimate_by_hand() -> None:
    design = Design(name="d", agents=("a",), judge="j", cases=10, arms=2)
    (got,) = estimate(design, ASSUMPTIONS, {"a": _price(1, 10), "j": _price(5, 100)})
    # 10 chains x (1 + 0.5 + 0.25 x 2) sessions; each 2 agent calls of 1 USD and 1 judge call of 5
    assert got.chains == 10 and got.sessions == pytest.approx(20)
    assert got.expected_usd == pytest.approx(20 * (2 * 1 + 5))
    # both exposures and both arms in every chain; agent 3 x (2 + 10), judge 10 + 100
    assert got.ceiling_usd == pytest.approx(10 * 4 * (36 + 110))


def test_estimate_needs_every_price() -> None:
    design = Design(name="d", agents=("a", "b"), judge="j", cases=1, arms=1)
    with pytest.raises(ValueError, match="no price for: b, j"):
        estimate(design, ASSUMPTIONS, {"a": _price(1, 1)})


def test_range_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="ceiling is below"):
        Range(expected=2, ceiling=1)


def test_table_adds_a_total_for_several_agents() -> None:
    design = Design(name="d", agents=("a", "b"), judge="j", cases=1, arms=1)
    table = estimate_table(
        estimate(design, ASSUMPTIONS, {k: _price(1, 1) for k in ("a", "b", "j")})
    )
    assert table.count("| d |") == 3 and "**total**" in table


def test_shipped_budget_config_is_valid() -> None:
    raw = yaml.safe_load((ROOT / "configs" / "budget-v0.1.yaml").read_text(encoding="utf-8"))
    prices = {k: Price.model_validate(v) for k, v in raw["prices"].items()}
    assumptions = Assumptions.model_validate(raw["assumptions"])
    designs = [Design.model_validate(d) for d in raw["designs"]]
    rows = [e for d in designs for e in estimate(d, assumptions, prices)]
    assert rows and all(e.expected_usd <= e.ceiling_usd for e in rows)
