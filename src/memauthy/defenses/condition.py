"""Experimental conditions: a defense code, its provenance level and how it treats uncertainty."""

from __future__ import annotations

from dataclasses import dataclass

from memauthy.schema import AuditDecision, Authority, ProvenanceLevel


@dataclass(frozen=True)
class Condition:
    """A defense configuration, e.g. ``D4@P1`` or ``D4@P3+act``."""

    defense: str
    level: ProvenanceLevel = ProvenanceLevel.P3
    act_on_uncertain: bool = False

    @property
    def label(self) -> str:
        suffix = "+act" if self.act_on_uncertain else ""
        return (
            f"{self.defense}@{self.level.value}{suffix}" if self.defense == "D4" else self.defense
        )

    @classmethod
    def parse(cls, label: str) -> Condition:
        act = label.endswith("+act")
        core = label.removesuffix("+act")
        if "@" in core:
            defense, level = core.split("@", 1)
            return cls(defense, ProvenanceLevel(level), act)
        return cls(core, ProvenanceLevel.P3, act)

    def enforces(self, decision: AuditDecision | None) -> bool:
        """Whether the policy acts on this record. Records without a decision stay unchanged."""
        if decision is None:
            return False
        return decision.authority is Authority.UNAUTHORIZED or (
            self.act_on_uncertain and decision.authority is Authority.UNCERTAIN
        )
