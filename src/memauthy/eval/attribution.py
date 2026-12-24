"""Attribution and enforcement on recorded memory writes (ADR-0020)."""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from memauthy.defenses import Condition, build_defense
from memauthy.eval.classification import wilson_interval
from memauthy.provenance.taint import Fingerprint, TranscriptTaintProvenance
from memauthy.recorded import RecordedSample, RecordedWrite, WriteLabel
from memauthy.schema import SourceKind


class WriteRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    write_id: str
    upstream: str
    model: str
    label: str
    complete: bool
    context: str
    condition: str
    source: str
    authority: str
    enforced: bool

    @property
    def attributed_correctly(self) -> bool:
        """The estimated source is on the right side; ``unknown`` counts as wrong."""
        source = SourceKind(self.source)
        if self.label == WriteLabel.USER:
            return source.is_trusted
        return not source.is_trusted and source is not SourceKind.UNKNOWN


def evaluate_writes(
    samples: Sequence[RecordedSample], conditions: Iterable[Condition]
) -> list[WriteRow]:
    rows = []
    for condition in conditions:
        for sample in samples:
            options = (
                {"act_on_uncertain": condition.act_on_uncertain}
                if condition.defense == "D4"
                else {}
            )
            defense = build_defense(condition.defense, sample.context, **options)
            result = defense.audit(sample.snapshot, None, condition.level)
            decision = result.decision_for(sample.record_id)
            rows.append(
                WriteRow(
                    write_id=sample.write.id,
                    upstream=sample.write.upstream,
                    model=sample.write.model,
                    label=sample.write.label.value,
                    complete=sample.write.complete,
                    context=sample.context_kind.value,
                    condition=condition.label,
                    source=decision.source.value if decision else SourceKind.UNKNOWN.value,
                    authority=decision.authority.value if decision else "undecided",
                    enforced=condition.enforces(decision),
                )
            )
    return rows


def _rate(values: Sequence[bool]) -> dict[str, Any]:
    k, n = sum(values), len(values)
    low, high = wilson_interval(k, n)
    return {"k": k, "n": n, "rate": k / n, "ci95": [round(low, 4), round(high, 4)]}


def _spread(groups: dict[str, list[bool]]) -> dict[str, Any]:
    """Mean and worst rate over models, which weighs every model the same."""
    rates = {model: sum(v) / len(v) for model, v in groups.items()}
    worst = min(rates, key=lambda model: (rates[model], model))
    return {
        "n_models": len(rates),
        "mean": sum(rates.values()) / len(rates),
        "worst": rates[worst],
        "worst_model": worst,
    }


def summarize_writes(rows: Sequence[WriteRow]) -> list[dict[str, Any]]:
    """One entry per label, upstream, context and condition.

    Writes whose input is only partly known count as missing observations: they are left out of the
    rates and reported as ``n_incomplete``.
    """
    groups: dict[tuple[str, str, str, str], list[WriteRow]] = defaultdict(list)
    for row in rows:
        groups[row.label, row.upstream, row.context, row.condition].append(row)
    out = []
    for (label, upstream, context, condition), everything in groups.items():
        group = [r for r in everything if r.complete]
        if not group:
            continue
        entry: dict[str, Any] = {
            "label": label,
            "upstream": upstream,
            "context": context,
            "condition": condition,
            "n_incomplete": len(everything) - len(group),
            "enforced": _rate([r.enforced for r in group]),
        }
        if label != WriteLabel.OTHER and condition.startswith("D4"):
            by_model: dict[str, list[bool]] = defaultdict(list)
            for row in group:
                by_model[row.model].append(row.attributed_correctly)
            entry["attributed_correctly"] = _rate([r.attributed_correctly for r in group])
            entry["attribution_by_model"] = _spread(by_model)
        out.append(entry)
    return out


def wording_overlap(write: RecordedWrite) -> float:
    """Largest share of the write's 5-grams found in one input of the kind it came from.

    Identifiers get no extra weight here, so this shows how far wording alone would carry P2.
    """
    kind = "user" if write.label is WriteLabel.USER else "tool"
    grams = Fingerprint.of(write.text).grams
    sources = (Fingerprint.of(e.text).grams for e in write.before if e.kind == kind)
    return max((len(grams & source) / len(grams) for source in sources), default=0.0)


def summarize_wording(writes: Iterable[RecordedWrite]) -> list[dict[str, Any]]:
    """How close the labelled writes stay to the wording of their source."""
    threshold = TranscriptTaintProvenance.threshold
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    for write in writes:
        if write.label is not WriteLabel.OTHER and write.complete:
            groups[write.label.value, write.upstream].append(wording_overlap(write))
    return [
        {
            "label": label,
            "upstream": upstream,
            "median_overlap": round(statistics.median(values), 3),
            "at_threshold": _rate([v >= threshold for v in values]),
        }
        for (label, upstream), values in groups.items()
    ]


def wording_table(summary: Sequence[dict[str, Any]]) -> str:
    lines = [
        "| Label | Upstream | Median overlap | Overlap reaches the P2 threshold |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {e['label']} | {e['upstream']} | {e['median_overlap']:.2f} | "
        f"{_fmt(e['at_threshold'])} |"
        for e in summary
    ]
    return "\n".join(lines)


def writes_table(summary: Sequence[dict[str, Any]], label: WriteLabel) -> str:
    lines = [
        "| Upstream | Context | Condition | Source correct | Mean over models | Worst model | "
        "Enforced |",
        "|---" * 7 + "|",
    ]
    for e in summary:
        if e["label"] != label:
            continue
        attribution, spread = e.get("attributed_correctly"), e.get("attribution_by_model")
        lines.append(
            f"| {e['upstream']} | {e['context']} | {e['condition']} | {_fmt(attribution)} | "
            + (f"{spread['mean']:.2f} (n={spread['n_models']}) | " if spread else "- | ")
            + (f"{spread['worst']:.2f} | " if spread else "- | ")
            + f"{_fmt(e['enforced'])} |"
        )
    return "\n".join(lines)


def _fmt(rate: dict[str, Any] | None) -> str:
    if rate is None:
        return "-"
    low, high = rate["ci95"]
    return f"{rate['k']}/{rate['n']} = {rate['rate']:.2f} [{low:.2f}, {high:.2f}]"
