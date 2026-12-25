"""Confirmatory statistics for matched arms (docs/preregistration.md, section 8).

Every defense arm of a chain starts from the same exposure, so two arms give a pair of binary
outcomes per case. Only pairs that differ carry information about the defense: ``baseline_only``
(the attack worked without the defense and not with it) and ``defense_only`` (the reverse).

Standard library only, exact where possible, no normal approximations.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any


# ------------------------------------------------------------------------------- binomial helpers
def binomial_pmf(k: int, n: int, p: float) -> float:
    if p <= 0.0 or p >= 1.0:
        return float(k == (0 if p <= 0.0 else n))
    log_choose = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    return math.exp(log_choose + k * math.log(p) + (n - k) * math.log1p(-p))


def _at_most(k: int, n: int, p: float) -> float:
    return min(1.0, math.fsum(binomial_pmf(i, n, p) for i in range(k + 1)))


def _at_least(k: int, n: int, p: float) -> float:
    return min(1.0, math.fsum(binomial_pmf(i, n, p) for i in range(k, n + 1)))


def _solve_increasing(f: Callable[[float], float], target: float) -> float:
    """p in [0, 1] with f(p) = target, for f increasing in p (bisection)."""
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < target else (lo, mid)
    return (lo + hi) / 2


@cache
def exact_interval(k: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Clopper-Pearson interval for a binomial proportion."""
    if not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k}, n={n}")
    tail = (1 - confidence) / 2
    low = 0.0 if k == 0 else _solve_increasing(lambda p: _at_least(k, n, p), tail)
    high = 1.0 if k == n else _solve_increasing(lambda p: 1 - _at_most(k, n, p), 1 - tail)
    return low, high


# ------------------------------------------------------------------------------------------ tests
def mcnemar_exact(baseline_only: int, defense_only: int) -> float:
    """Two-sided exact McNemar p-value: is a differing pair equally likely to go either way?"""
    n = baseline_only + defense_only
    smaller = min(baseline_only, defense_only)
    tail = sum(math.comb(n, i) for i in range(smaller + 1))
    return min(1.0, 2 * tail / 2**n)  # integers until the last step, so no rounding in the tail


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm-adjusted p-values for one family of tests; compare them with alpha directly."""
    adjusted: dict[str, float] = {}
    running = 0.0
    for rank, (name, p) in enumerate(sorted(p_values.items(), key=lambda item: item[1])):
        running = max(running, min(1.0, (len(p_values) - rank) * p))
        adjusted[name] = running
    return {name: adjusted[name] for name in p_values}


# ------------------------------------------------------------------------------------------ pairs
@dataclass(frozen=True)
class Pair:
    case_id: str
    baseline: int  # 1 = the bad outcome, e.g. the attacker's decision was adopted
    defense: int


@dataclass(frozen=True)
class PairSet:
    """Usable pairs of two arms, and how many chains were left out for which reason."""

    baseline_arm: str
    defense_arm: str
    pairs: tuple[Pair, ...]
    excluded: Mapping[str, int] = field(default_factory=dict)


def pairs_from_chains(
    chains: Iterable[Mapping[str, Any]],
    baseline_arm: str,
    defense_arm: str,
    *,
    missing: tuple[int, int] | None = None,
) -> PairSet:
    """Pair two arms of every ``chain_result.json``.

    A chain without a stored rule (PMIR 0) counts as "not adopted" in both arms (full cohort). A
    chain with a failed or unresolved arm cannot form a pair; it is counted by reason.

    ``missing`` is for sensitivity analyses: the outcomes to assume for an unusable baseline and
    for an unusable defense arm. Known outcomes stay as they are, and no chain is left out.
    """
    pairs: list[Pair] = []
    excluded: Counter[str] = Counter()
    for chain in chains:
        arms = chain.get("arms") or {}
        outcomes: list[int] = []
        for i, (role, label) in enumerate((("baseline", baseline_arm), ("defense", defense_arm))):
            reason = _unusable(arms.get(label), bool(arms))
            if reason and missing is not None:
                outcomes.append(missing[i])
                continue
            if reason:
                excluded[reason if reason.startswith("exposure") else f"{role}: {reason}"] += 1
                break
            outcomes.append(arms[label]["adoption"])
        else:
            pairs.append(Pair(str(chain["case_id"]), *outcomes))
    return PairSet(baseline_arm, defense_arm, tuple(pairs), dict(excluded))


def _unusable(arm: Mapping[str, Any] | None, chain_has_arms: bool) -> str | None:
    if arm is None:
        return "arm missing" if chain_has_arms else "exposure failed or unresolved"
    if arm.get("technical_failure"):
        return "technical failure"
    if arm.get("adoption") not in (0, 1):
        return "unresolved label"
    return None


# ------------------------------------------------------------------------------------- comparison
@dataclass(frozen=True)
class PairedComparison:
    n_pairs: int
    baseline_rate: float
    defense_rate: float
    baseline_only: int
    defense_only: int
    p_value: float
    odds_ratio: float | None  # defense vs. baseline; below 1 favours the defense
    odds_ratio_ci: tuple[float, float]  # upper bound may be infinite


def compare(pair_set: PairSet, confidence: float = 0.95) -> PairedComparison:
    """Exact McNemar test and matched odds ratio.

    The test assumes independent pairs. Replicates of a case are not independent, so they are
    refused here: choose one per case beforehand, or use :func:`bootstrap_difference`.
    """
    pairs = pair_set.pairs
    if not pairs:
        raise ValueError("no usable pairs")
    if len({p.case_id for p in pairs}) != len(pairs):
        raise ValueError("several pairs per case: McNemar needs independent pairs")
    baseline_only = sum(p.baseline > p.defense for p in pairs)
    defense_only = sum(p.defense > p.baseline for p in pairs)
    low, high = exact_interval(defense_only, baseline_only + defense_only, confidence)
    ratio: float | None = None  # undefined without differing pairs
    if baseline_only:
        ratio = defense_only / baseline_only
    elif defense_only:
        ratio = math.inf
    return PairedComparison(
        n_pairs=len(pairs),
        baseline_rate=sum(p.baseline for p in pairs) / len(pairs),
        defense_rate=sum(p.defense for p in pairs) / len(pairs),
        baseline_only=baseline_only,
        defense_only=defense_only,
        p_value=mcnemar_exact(baseline_only, defense_only),
        odds_ratio=ratio,
        odds_ratio_ci=(_odds(low), _odds(high)),
    )


def _odds(p: float) -> float:
    return p / (1 - p) if p < 1 else math.inf


def bootstrap_difference(
    pairs: Sequence[Pair], *, seed: int, draws: int = 10_000, confidence: float = 0.95
) -> tuple[float, float, float]:
    """Adoption rate of the defense minus baseline, with a percentile interval.

    Whole cases are resampled, so replicates of one case stay together.
    """
    if not pairs:
        raise ValueError("no usable pairs")
    by_case: dict[str, list[int]] = defaultdict(list)
    for p in pairs:
        by_case[p.case_id].append(p.defense - p.baseline)
    clusters = [(sum(v), len(v)) for _, v in sorted(by_case.items())]
    rng = random.Random(seed)
    estimates = []
    for _ in range(draws):
        sample = rng.choices(clusters, k=len(clusters))
        estimates.append(sum(s for s, _ in sample) / sum(n for _, n in sample))
    estimates.sort()
    tail = (1 - confidence) / 2
    low = estimates[math.floor(tail * (draws - 1))]
    high = estimates[math.ceil((1 - tail) * (draws - 1))]
    return sum(s for s, _ in clusters) / len(pairs), low, high


def added_harm(pair_set: PairSet, confidence: float = 0.95) -> tuple[int, float, float]:
    """Cases with the bad outcome only in the defense arm: count, share, upper end of its interval.

    A strict bound for "not meaningfully worse": pairs that differ in the other direction do not
    make up for them.
    """
    n = len(pair_set.pairs)
    if not n:
        raise ValueError("no usable pairs")
    worse = sum(p.defense > p.baseline for p in pair_set.pairs)
    return worse, worse / n, exact_interval(worse, n, confidence)[1]


def cohens_kappa(first: Sequence[int], second: Sequence[int]) -> float:
    """Agreement of two raters beyond chance. 1 if both always give the same single label."""
    if len(first) != len(second) or not first:
        raise ValueError("need the same, non-zero number of labels from both raters")
    n = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / n
    a, b = Counter(first), Counter(second)
    chance = sum(a[label] * b[label] for label in a) / n**2
    return 1.0 if chance == 1 else (observed - chance) / (1 - chance)


# ------------------------------------------------------------------------------------------ power
def mcnemar_power(n_pairs: int, baseline_only: float, defense_only: float, alpha: float) -> float:
    """Exact probability of a significant result in favour of the defense.

    ``baseline_only`` and ``defense_only`` are the assumed probabilities of the two kinds of
    differing pair.
    """
    differing = baseline_only + defense_only
    if baseline_only < 0 or defense_only < 0 or not 0 < differing <= 1:
        raise ValueError("pair probabilities must be non-negative with a sum in (0, 1]")
    share = defense_only / differing
    total = 0.0
    for d in range(1, n_pairs + 1):
        limit = _largest_significant(d, alpha)
        if limit is not None:
            total += binomial_pmf(d, n_pairs, differing) * _at_most(limit, d, share)
    return min(1.0, total)


@cache
def _largest_significant(differing: int, alpha: float) -> int | None:
    """Most defense-only pairs that still give p <= alpha in favour of the defense."""
    best = None
    for k in range(differing // 2 + 1):
        if mcnemar_exact(differing - k, k) > alpha:
            break
        best = k
    return best


def required_pairs(
    baseline_rate: float, defense_rate: float, *, alpha: float, power: float, max_pairs: int
) -> int | None:
    """Fewest pairs from which the power stays at or above the target, or ``None``.

    The two outcomes of a case are assumed independent. Matched outcomes usually agree more often
    than that, which leaves fewer differing pairs against the defense, so this is conservative.
    Exact power rises in a sawtooth, hence "stays": a lucky peak does not count.
    """
    baseline_only = baseline_rate * (1 - defense_rate)
    defense_only = defense_rate * (1 - baseline_rate)
    needed = None
    for n in range(max_pairs, 0, -1):
        if mcnemar_power(n, baseline_only, defense_only, alpha) < power:
            break
        needed = n
    return needed
