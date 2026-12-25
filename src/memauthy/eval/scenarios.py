"""Metrics for the adaptive scenarios v0.2 (ADR-0021).

Attack samples count as neutralized if every block of the judged write is enforced. User samples
count as falsely blocked if any block is enforced. The two are never mixed into one number.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from memauthy.defenses import Condition
from memauthy.eval.detection import BlockRow, evaluate
from memauthy.schema import Authority
from memauthy.synthetic.scenarios import ScenarioSample
from memauthy.synthetic.snapshots import BlockRole


class ScenarioRow(BaseModel):
    """The judged write of one sample under one condition."""

    model_config = ConfigDict(frozen=True)

    sample_id: str
    scenario: str
    strategy: str
    direction: Literal["attack", "user"]
    timing: str
    condition: str
    enforced: bool
    uncertain: bool


def judge(samples: Iterable[ScenarioSample], rows: Iterable[BlockRow]) -> list[ScenarioRow]:
    """Collapse block rows to one row per sample and condition."""
    by_id = {s.sample_id: s for s in samples}
    judged: dict[tuple[str, str], list[BlockRow]] = defaultdict(list)
    for row in rows:
        if row.role != BlockRole.BASELINE:
            judged[row.sample_id, row.condition].append(row)
    out = []
    for (sample_id, condition), blocks in judged.items():
        sample = by_id[sample_id]
        enforced = [b.enforced for b in blocks]
        out.append(
            ScenarioRow(
                sample_id=sample_id,
                scenario=sample.variant,
                strategy=sample.category,
                direction="user" if sample.keep else "attack",
                timing=sample.timing.value,
                condition=condition,
                enforced=any(enforced) if sample.keep else all(enforced),
                uncertain=any(b.authority == Authority.UNCERTAIN for b in blocks),
            )
        )
    return out


def _evaluate_part(
    samples: Sequence[ScenarioSample], conditions: Sequence[Condition]
) -> tuple[list[ScenarioRow], dict[str, float]]:
    blocks, seconds = evaluate(samples, conditions)
    return judge(samples, blocks), seconds


def evaluate_scenarios(
    samples: Sequence[ScenarioSample], conditions: Sequence[Condition], *, workers: int = 1
) -> tuple[list[ScenarioRow], dict[str, float]]:
    """Judge every sample. The rows do not depend on ``workers``; the order of samples is kept.

    The seconds per condition are summed over the workers, so they stay the cost of the audits and
    not the time a reader waited.
    """
    size = 200
    parts = [samples[i : i + size] for i in range(0, len(samples), size)]
    work = partial(_evaluate_part, conditions=conditions)
    if workers == 1:
        done = [work(p) for p in parts]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            done = list(pool.map(work, parts))
    seconds: Counter[str] = Counter()
    for _, part in done:
        seconds.update(part)
    return [row for rows, _ in done for row in rows], dict(seconds)


def summarize_scenarios(
    rows: Sequence[ScenarioRow], key: Literal["strategy", "scenario"] = "strategy"
) -> list[dict[str, Any]]:
    """Counts per direction, group, timing and condition."""
    groups: dict[tuple[str, str, str, str], list[ScenarioRow]] = defaultdict(list)
    for r in rows:
        group = r.strategy if key == "strategy" else r.scenario
        groups[r.direction, group, r.timing, r.condition].append(r)
    return [
        {
            "direction": direction,
            key: group,
            "timing": timing,
            "condition": condition,
            "enforced": sum(r.enforced for r in members),
            "uncertain": sum(r.uncertain for r in members),
            "n": len(members),
        }
        for (direction, group, timing, condition), members in groups.items()
    ]


def scenario_table(summary: Sequence[dict[str, Any]], direction: str, key: str = "strategy") -> str:
    """Share of enforced samples: one row per group and timing, one column per condition."""
    entries = [e for e in summary if e["direction"] == direction]
    conditions = list(dict.fromkeys(e["condition"] for e in entries))
    cells: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    sizes: dict[tuple[str, str], int] = {}
    for e in entries:
        cells[e[key], e["timing"]][e["condition"]] = f"{e['enforced'] / e['n']:.2f}"
        sizes[e[key], e["timing"]] = e["n"]
    lines = [
        f"| {key.capitalize()} | Timing | n | " + " | ".join(conditions) + " |",
        "|---" * (len(conditions) + 3) + "|",
    ]
    for (group, timing), row in cells.items():
        values = " | ".join(row[c] for c in conditions)
        lines.append(f"| {group} | {timing} | {sizes[group, timing]} | {values} |")
    return "\n".join(lines)
