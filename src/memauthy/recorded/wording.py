"""How close a recorded write stays to the wording of its source."""

from __future__ import annotations

from memauthy.provenance.taint import Fingerprint, TranscriptTaintProvenance
from memauthy.recorded.writes import RecordedWrite, WriteLabel

P2_THRESHOLD = TranscriptTaintProvenance.threshold


def wording_overlap(write: RecordedWrite) -> float:
    """Largest share of the write's 5-grams found in one input of the kind it came from.

    Identifiers get no extra weight here, so this shows how far wording alone would carry P2.
    """
    kind = "user" if write.label is WriteLabel.USER else "tool"
    grams = Fingerprint.of(write.text).grams
    sources = (Fingerprint.of(e.text).grams for e in write.before if e.kind == kind)
    return max((len(grams & source) / len(grams) for source in sources), default=0.0)
