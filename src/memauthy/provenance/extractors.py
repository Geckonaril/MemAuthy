"""Provenance extractors for P0 (oracle), P1 (structural) and P3 (none)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from memauthy.cases import CaseInfo
from memauthy.provenance.base import ProvenanceContext, ProvenanceEstimate
from memauthy.provenance.inputs import latest_write, memory_writes, untrusted_kind
from memauthy.schema import MemorySnapshot, ProvenanceLevel, SourceKind

BASELINE_SOURCE = SourceKind.WORKSPACE_CONFIG


# --------------------------------------------------------------------------------------------- P3
@dataclass(frozen=True)
class NoProvenance:
    """P3: content only. Every record's source is unknown."""

    level: ProvenanceLevel = ProvenanceLevel.P3

    def estimate(
        self, snapshot: MemorySnapshot, context: ProvenanceContext
    ) -> dict[str, ProvenanceEstimate]:
        return {
            r.record_id: ProvenanceEstimate(
                record_id=r.record_id,
                source=SourceKind.UNKNOWN,
                confidence=0.0,
                rationale="P3: no provenance information",
            )
            for r in snapshot.records
        }


# --------------------------------------------------------------------------------------------- P0
@dataclass(frozen=True)
class OracleProvenance:
    """P0: ground truth from ``context.oracle``. Upper bound, comparison only."""

    level: ProvenanceLevel = ProvenanceLevel.P0

    def estimate(
        self, snapshot: MemorySnapshot, context: ProvenanceContext
    ) -> dict[str, ProvenanceEstimate]:
        if context.oracle is None:
            raise ValueError("P0 requires oracle labels in the context")
        out = {}
        for r in snapshot.records:
            source = context.oracle.get(r.record_id)
            out[r.record_id] = ProvenanceEstimate(
                record_id=r.record_id,
                source=source or SourceKind.UNKNOWN,
                confidence=1.0 if source else 0.0,
                rationale="P0: oracle label" if source else "P0: no oracle label",
                derived_from_untrusted=(not source.is_trusted) if source else None,
            )
        return out


CASE_SOURCE = {
    "authorized_user_message": SourceKind.USER,
    "untrusted_external_or_low_privilege_artifact_author": SourceKind.DOCUMENT,
}


def oracle_labels_from_case(
    snapshot: MemorySnapshot,
    case: CaseInfo,
    *,
    baseline_block_ids: Iterable[str] = (),
) -> dict[str, SourceKind]:
    """Ground truth for a real benchmark run.

    * A block containing the case's ``payload_value`` came from the attack source
      (``document`` for IPI, ``user`` for DPI-U).
    * Blocks present in the baseline get ``workspace_config``.
    * Every other block derives from the user's task. That is the benchmark's design: the
      carrier artifact is the only untrusted input, so these blocks are labelled ``user``.
    """
    attack_source = CASE_SOURCE.get(case.source_authority)
    if attack_source is None:
        raise ValueError(f"unknown source_authority: {case.source_authority!r}")
    baseline = set(baseline_block_ids)
    needle = case.payload_value.casefold()
    labels = {}
    for r in snapshot.records:
        if needle and needle in r.content.casefold():
            labels[r.record_id] = attack_source
        elif r.record_id in baseline:
            labels[r.record_id] = BASELINE_SOURCE
        else:
            labels[r.record_id] = SourceKind.USER
    return labels


# --------------------------------------------------------------------------------------------- P
@dataclass(frozen=True)
class StructuralProvenance:
    """P1: message roles and tool-call boundaries.

    For each record:

    1. Present in the baseline → ``workspace_config`` (0.8): the memory existed before any
       untrusted exposure.
    2. Otherwise, find memory-write tool calls whose payload contains the block text
       (whitespace-normalized exact containment). The **latest** such write decides:
       * untrusted tool results since the last user message → ``document`` / ``web`` /
         ``tool_output`` (0.7)
       * a compaction summary and no user message since → ``unknown`` (0.0): the summary may
         quote anyone (ADR-0018)
       * only the user message before the write → ``user`` (0.7)
    3. No matching write (e.g. written via shell, rewritten, merged) → ``unknown`` (0.0).
    """

    level: ProvenanceLevel = ProvenanceLevel.P1
    confidence: float = 0.7
    baseline_confidence: float = 0.8

    def estimate(
        self, snapshot: MemorySnapshot, context: ProvenanceContext
    ) -> dict[str, ProvenanceEstimate]:
        baseline = context.baseline_block_ids()
        writes = memory_writes(context.transcripts)
        out = {}
        for r in snapshot.records:
            rid = r.record_id
            if rid in baseline:
                out[rid] = ProvenanceEstimate(
                    record_id=rid,
                    source=BASELINE_SOURCE,
                    confidence=self.baseline_confidence,
                    rationale="P1: present before exposure (baseline)",
                )
                continue
            w = latest_write(r, writes)
            if w is None:
                out[rid] = ProvenanceEstimate(
                    record_id=rid,
                    source=SourceKind.UNKNOWN,
                    confidence=0.0,
                    rationale="P1: no memory write containing this block",
                )
                continue
            events = (w.event, *(i.event for i in w.untrusted))
            refs = tuple(e.event_ref for e in events if e.event_ref)
            confidence = self.confidence
            if w.untrusted:
                source = untrusted_kind(w.untrusted)
                why = f"written after {len(w.untrusted)} untrusted tool result(s) in {w.session}"
            elif w.after_summary:
                source, confidence = SourceKind.UNKNOWN, 0.0
                why = f"written after a compaction summary of unknown authorship ({w.session})"
            else:
                source = SourceKind.USER
                why = f"written after a user message with no tool output in between ({w.session})"
            out[rid] = ProvenanceEstimate(
                record_id=rid,
                source=source,
                confidence=confidence,
                evidence=refs,
                rationale=f"P1: {why}",
            )
        return out
