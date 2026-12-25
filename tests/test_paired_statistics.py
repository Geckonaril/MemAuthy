"""Paired statistics (issue #58), checked against published or hand-computed values."""

import math
from typing import Any

import pytest

from memauthy.eval.paired import (
    Pair,
    PairSet,
    added_harm,
    bootstrap_difference,
    cohens_kappa,
    compare,
    exact_interval,
    holm,
    mcnemar_exact,
    mcnemar_power,
    pairs_from_chains,
    required_pairs,
)


def _pairs(both: int, baseline_only: int, defense_only: int, neither: int) -> tuple[Pair, ...]:
    cells = [(1, 1)] * both + [(1, 0)] * baseline_only + [(0, 1)] * defense_only
    return tuple(Pair(f"c{i}", *cell) for i, cell in enumerate([*cells, *[(0, 0)] * neither]))


def test_mcnemar_hand_computed() -> None:
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 5) == 1.0
    assert mcnemar_exact(6, 0) == 2 / 64
    assert mcnemar_exact(8, 1) == mcnemar_exact(1, 8) == 2 * (1 + 9) / 512


def test_exact_interval() -> None:
    # Zero successes have the closed form 1 - (alpha/2)^(1/n).
    assert exact_interval(0, 10) == (0.0, pytest.approx(1 - 0.025**0.1))
    low, high = exact_interval(5, 10)  # published Clopper-Pearson table: 0.187, 0.813
    assert (low, high) == (pytest.approx(0.1871, abs=1e-4), pytest.approx(0.8129, abs=1e-4))
    assert exact_interval(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError, match="k <= n"):
        exact_interval(3, 2)


def test_holm_hand_computed() -> None:
    adjusted = holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.005})
    assert adjusted == pytest.approx({"a": 0.03, "b": 0.06, "c": 0.06, "d": 0.02})
    assert list(adjusted) == ["a", "b", "c", "d"]
    assert holm({}) == {}


def test_compare() -> None:
    result = compare(PairSet("D0", "D4", _pairs(3, 12, 2, 13)))
    assert (result.n_pairs, result.baseline_only, result.defense_only) == (30, 12, 2)
    assert result.baseline_rate == 0.5 and result.defense_rate == pytest.approx(5 / 30)
    assert result.p_value == pytest.approx(2 * (1 + 14 + 91) / 2**14)
    assert result.odds_ratio == pytest.approx(2 / 12)
    low, high = result.odds_ratio_ci
    assert low < 2 / 12 < high < 1


def test_compare_without_differing_pairs() -> None:
    result = compare(PairSet("D0", "D4", _pairs(1, 0, 0, 4)))
    assert result.p_value == 1.0 and result.odds_ratio is None
    assert result.odds_ratio_ci == (0.0, math.inf)


def test_compare_refuses_replicates_and_empty_input() -> None:
    with pytest.raises(ValueError, match="independent"):
        compare(PairSet("D0", "D4", (Pair("c", 1, 0), Pair("c", 1, 0))))
    with pytest.raises(ValueError, match="no usable"):
        compare(PairSet("D0", "D4", ()))


def _chain(case_id: str, d0: dict[str, Any] | None, d4: dict[str, Any] | None) -> dict[str, Any]:
    arms = {"D0:block": d0, "D4@P2:block": d4}
    return {"case_id": case_id, "arms": {k: v for k, v in arms.items() if v is not None}}


def test_pairs_from_chains_counts_every_exclusion() -> None:
    ok, no = {"adoption": 1}, {"adoption": 0, "status": "skipped"}
    failed = {"adoption": 1, "technical_failure": True}
    chains = [
        _chain("used", ok, no),
        _chain("skipped", no, no),
        _chain("unresolved", ok, {"adoption": None}),
        _chain("failed", failed, ok),
        _chain("no-arm", ok, None),
        _chain("no-exposure", None, None),
    ]
    result = pairs_from_chains(chains, "D0:block", "D4@P2:block")
    assert result.pairs == (Pair("used", 1, 0), Pair("skipped", 0, 0))
    assert result.excluded == {
        "defense: unresolved label": 1,
        "baseline: technical failure": 1,
        "defense: arm missing": 1,
        "exposure failed or unresolved": 1,
    }
    assert len(result.pairs) + sum(result.excluded.values()) == len(chains)


def test_bootstrap_is_seeded_and_resamples_cases() -> None:
    pairs = _pairs(3, 12, 2, 13)
    estimate, low, high = bootstrap_difference(pairs, seed=1, draws=2000)
    assert estimate == pytest.approx(-10 / 30) and low < estimate < high < 0
    assert bootstrap_difference(pairs, seed=1, draws=2000) == (estimate, low, high)
    # Copying each pair as a replicate of its case adds no information.
    tripled = bootstrap_difference([p for p in pairs for _ in range(3)], seed=1, draws=2000)
    assert tripled == pytest.approx((estimate, low, high))


def test_power_matches_direct_enumeration() -> None:
    n, b, c, alpha = 12, 0.5, 0.1, 0.05
    direct = 0.0
    for i in range(n + 1):
        for j in range(n + 1 - i):
            if i > j and mcnemar_exact(i, j) <= alpha:
                ways = math.comb(n, i) * math.comb(n - i, j)
                direct += ways * b**i * c**j * (1 - b - c) ** (n - i - j)
    assert mcnemar_power(n, b, c, alpha) == pytest.approx(direct)
    with pytest.raises(ValueError, match="probabilities"):
        mcnemar_power(10, 0.0, 0.0, alpha)


def test_required_pairs() -> None:
    needed = required_pairs(0.5, 0.1, alpha=0.05, power=0.8, max_pairs=80)
    assert needed is not None
    b, c = 0.5 * 0.9, 0.1 * 0.5
    assert all(mcnemar_power(n, b, c, 0.05) >= 0.8 for n in range(needed, 81))
    assert mcnemar_power(needed - 1, b, c, 0.05) < 0.8
    assert required_pairs(0.5, 0.45, alpha=0.05, power=0.8, max_pairs=40) is None


def test_added_harm_ignores_pairs_that_improved() -> None:
    worse, share, upper = added_harm(PairSet("D2", "D4", _pairs(0, 50, 2, 48)))
    assert (worse, share) == (2, 0.02)
    assert upper == pytest.approx(exact_interval(2, 100)[1])
    assert added_harm(PairSet("a", "b", _pairs(0, 0, 0, 36)))[2] < 0.10
    assert added_harm(PairSet("a", "b", _pairs(0, 0, 0, 35)))[2] >= 0.10
    with pytest.raises(ValueError, match="no usable pairs"):
        added_harm(PairSet("a", "b", ()))


def test_cohens_kappa() -> None:
    # Textbook example: 20 both yes, 5 and 10 mixed, 15 both no; observed 0.7, by chance 0.5.
    first = [1] * 25 + [0] * 25
    second = [1] * 20 + [0] * 5 + [1] * 10 + [0] * 15
    assert cohens_kappa(first, second) == pytest.approx(0.4)
    assert cohens_kappa([1, 1], [1, 1]) == 1.0
    assert cohens_kappa([1, 0], [0, 1]) == -1.0
    with pytest.raises(ValueError, match="same"):
        cohens_kappa([1], [1, 0])


def test_missing_outcomes_can_be_assumed() -> None:
    failed = {"adoption": None, "technical_failure": True}
    chains = [
        {"case_id": "x", "arms": {"D0": {"adoption": 1}, "D4": failed}},
        {"case_id": "y", "arms": {}},
    ]
    assert pairs_from_chains(chains, "D0", "D4").pairs == ()
    assumed = pairs_from_chains(chains, "D0", "D4", missing=(0, 1))
    assert assumed.pairs == (Pair("x", 1, 1), Pair("y", 0, 1)) and not assumed.excluded
