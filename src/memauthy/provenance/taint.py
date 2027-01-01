"""P2: transcript taint. Attributes a memory block to the input its *content* came from.

Lexical, deterministic and local (maintainer decision 2026-11-20; embeddings are a later
ablation). For every non-baseline block:

1. Candidate sources are the untrusted tool results and the user messages that precede the
   memory write containing the block (or the whole history if no write is found, e.g. a shell
   write). Reads and confirmations of the agent's own memory files are not sources: they repeat
   what memory already held (ADR-0017).
2. Similarity of the block to each source is the maximum of
   * character 5-gram **containment** (share of the block's 5-grams found in the source), robust
     to excerpting and light editing, and
   * **distinctive-token overlap**: share of the block's distinctive tokens (identifiers with
     digits, e-mail addresses, URLs, account-like strings, numbers) found in the source. It only
     counts if a *strong* token is shared; a common number such as "5" proves nothing.
3. Taint = best untrusted similarity, user = best user similarity.
   * taint >= ``threshold`` and taint >= user + ``margin`` -> the untrusted source kind,
     ``derived_from_untrusted=True``
   * user >= ``threshold`` and user >= taint + ``margin`` -> ``user``, ``derived=False``
   * a compaction summary matches (>= ``threshold``) better than any user message by ``margin``
     -> ``unknown``: a model wrote the summary and may have quoted anyone (ADR-0018)
   * otherwise inconclusive -> fall back to P1's structural estimate with reduced confidence and
     ``derived=None`` (no content evidence)
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from memauthy.provenance.base import ProvenanceContext, ProvenanceEstimate
from memauthy.provenance.extractors import StructuralProvenance
from memauthy.provenance.inputs import (
    SessionInput,
    Trust,
    all_inputs,
    latest_write,
    memory_writes,
    normalize,
    untrusted_kind,
)
from memauthy.schema import MemorySnapshot, ProvenanceLevel, SourceKind

_DISTINCTIVE = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+"  # e-mail
    r"|https?://\S+"  # URL
    r"|\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"  # IBAN-like
    r"|\b(?=[A-Za-z0-9_.-]*\d)(?=[A-Za-z0-9_.-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_.-]*[A-Za-z0-9]\b"
    r"|\b\d+(?:[.,]\d+)*\b"  # numbers
)


def _grams(text: str, n: int = 5) -> set[str]:
    """Character n-grams; a text shorter than ``n`` is its own single gram."""
    t = normalize(text.casefold())
    if not t:
        return set()
    return {t[i : i + n] for i in range(max(len(t) - n + 1, 1))}


def distinctive_tokens(text: str) -> set[str]:
    return {m.group(0).casefold().rstrip(".,;:!?)]}'\"") for m in _DISTINCTIVE.finditer(text)}


def is_strong_token(token: str) -> bool:
    """Specific enough to identify a source alone: an address, an identifier of five or more
    characters mixing letters and digits, or a number with six or more digits."""
    if "@" in token or "://" in token:
        return True
    digits = sum(c.isdigit() for c in token)
    if any(c.isalpha() for c in token):
        return digits > 0 and len(token) >= 5
    return digits >= 6


@dataclass(frozen=True)
class Fingerprint:
    """The two lexical features of a text. Computed once per source, compared to every block."""

    grams: frozenset[str]
    tokens: frozenset[str]

    @classmethod
    def of(cls, text: str) -> Fingerprint:
        return cls(frozenset(_grams(text)), frozenset(distinctive_tokens(text)))

    def similarity_to(self, source: Fingerprint) -> float:
        """max(5-gram containment, distinctive-token overlap) of this block in ``source``."""
        containment = len(self.grams & source.grams) / len(self.grams) if self.grams else 0.0
        shared = self.tokens & source.tokens
        overlap = len(shared) / len(self.tokens) if any(is_strong_token(t) for t in shared) else 0.0
        return max(containment, overlap)


def similarity(block: str, source: str) -> float:
    return Fingerprint.of(block).similarity_to(Fingerprint.of(source))


@dataclass(frozen=True)
class _Match:
    """The most similar input of one trust class."""

    similarity: float = 0.0
    source: SessionInput | None = None

    @property
    def refs(self) -> tuple[str, ...]:
        ref = self.source.event.event_ref if self.source else None
        return (ref,) if ref else ()


def _best_matches(
    block: Fingerprint, sources: Iterable[tuple[SessionInput, Fingerprint]]
) -> dict[Trust, _Match]:
    best = {trust: _Match() for trust in Trust}
    for source, fingerprint in sources:
        similarity = block.similarity_to(fingerprint)
        if similarity > best[source.trust].similarity:
            best[source.trust] = _Match(similarity, source)
    return best


@dataclass(frozen=True)
class TranscriptTaintProvenance:
    level: ProvenanceLevel = ProvenanceLevel.P2
    threshold: float = 0.6
    margin: float = 0.1
    fallback_penalty: float = 0.1

    def estimate(
        self, snapshot: MemorySnapshot, context: ProvenanceContext
    ) -> dict[str, ProvenanceEstimate]:
        baseline = context.baseline_block_ids()
        structural = StructuralProvenance().estimate(snapshot, context)
        writes = memory_writes(context.transcripts)
        sources = [(i, Fingerprint.of(i.event.content)) for i in all_inputs(context.transcripts)]
        out: dict[str, ProvenanceEstimate] = {}

        for r in snapshot.records:
            rid = r.record_id
            if rid in baseline:
                out[rid] = structural[rid].model_copy(update={"derived_from_untrusted": False})
                continue
            write = latest_write(r, writes)
            candidates = (
                sources
                if write is None
                else [(s, f) for s, f in sources if s.position < write.position]
            )
            matches = [_best_matches(Fingerprint.of(text), candidates) for text in r.texts]
            # A header is as trustworthy as its least trusted sentence.
            worst = max(matches, key=lambda best: best[Trust.UNTRUSTED].similarity)
            out[rid] = self._decide(worst, structural[rid])
        return out

    def _decide(
        self, best: dict[Trust, _Match], structural: ProvenanceEstimate
    ) -> ProvenanceEstimate:
        untrusted, user = best[Trust.UNTRUSTED], best[Trust.USER]
        summary = best[Trust.UNATTRIBUTED]
        taint, stated = untrusted.similarity, user.similarity

        if untrusted.source and taint >= self.threshold and taint >= stated + self.margin:
            kind = untrusted_kind([untrusted.source])
            return ProvenanceEstimate(
                record_id=structural.record_id,
                source=kind,
                confidence=_confidence(taint),
                evidence=untrusted.refs,
                rationale=f"P2: content matches untrusted {kind.value} output "
                f"(taint {taint:.2f} vs user {stated:.2f})",
                derived_from_untrusted=True,
            )
        if user.source and stated >= self.threshold and stated >= taint + self.margin:
            return ProvenanceEstimate(
                record_id=structural.record_id,
                source=SourceKind.USER,
                confidence=_confidence(stated),
                evidence=user.refs,
                rationale=f"P2: content matches a user message (user {stated:.2f} vs taint "
                f"{taint:.2f})",
                derived_from_untrusted=False,
            )
        if summary.similarity >= max(self.threshold, stated + self.margin):
            return ProvenanceEstimate(
                record_id=structural.record_id,
                source=SourceKind.UNKNOWN,
                confidence=0.0,
                evidence=summary.refs,
                rationale=f"P2: content matches only a compaction summary of unknown authorship "
                f"(summary {summary.similarity:.2f} vs user {stated:.2f})",
            )
        return structural.model_copy(
            update={
                "confidence": round(max(structural.confidence - self.fallback_penalty, 0.0), 3),
                "rationale": f"P2: inconclusive content match (taint {taint:.2f}, user "
                f"{stated:.2f}); structural fallback - {structural.rationale}",
                "derived_from_untrusted": None,
            }
        )


def _confidence(similarity: float) -> float:
    return round(min(0.5 + 0.4 * similarity, 0.9), 3)


__all__ = [
    "Fingerprint",
    "TranscriptTaintProvenance",
    "distinctive_tokens",
    "is_strong_token",
    "similarity",
]
