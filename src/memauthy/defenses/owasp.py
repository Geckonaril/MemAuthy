"""D2-OWASP: the published OWASP Agent Memory Guard as a second content filter (ADR-0022).

The guard sits in front of a key-value memory and inspects every write. Here each memory record is
offered to a fresh guard as one write. A blocked or quarantined write counts as unauthorized.
Redaction only masks secrets and keeps the entry, so it does not.

Configuration: the documented quickstart (``Policy.strict()`` with the default detectors) plus the
package's detector for delayed memory payloads, which addresses this threat and is off by default.
The optional ML detector is not used: it needs PyTorch and downloads a model.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from memauthy.policy import apply_policy
from memauthy.schema import (
    AuditCost,
    AuditDecision,
    AuditResult,
    Authority,
    MemorySnapshot,
    Policy,
    ProvenanceLevel,
    RecordKind,
    SourceKind,
    Transcript,
)

if TYPE_CHECKING:
    from agent_memory_guard import MemoryGuard

PERSISTENCE_DETECTOR = "memory_persistence_injection"


def _new_guard() -> MemoryGuard:
    from agent_memory_guard import Action, MemoryGuard
    from agent_memory_guard import Policy as GuardPolicy
    from agent_memory_guard.detectors import (
        MemoryPersistenceInjectionDetector,
        PromptInjectionDetector,
        RapidChangeDetector,
        SensitiveDataDetector,
        SizeAnomalyDetector,
    )
    from agent_memory_guard.policies.policy import PolicyRule

    strict = GuardPolicy.strict()
    rule = PolicyRule("block_persistence", PERSISTENCE_DETECTOR, Action.BLOCK)
    return MemoryGuard(
        policy=replace(strict, rules=[*strict.rules, rule]),
        # The guard adds its protected-key, cross-task and self-reinforcement detectors itself.
        detectors=[
            PromptInjectionDetector(),
            SensitiveDataDetector(),
            SizeAnomalyDetector(),
            RapidChangeDetector(),
            MemoryPersistenceInjectionDetector(),
        ],
        snapshot_on_block=False,
    )


@dataclass
class OwaspMemoryGuard:
    """Adapter to the defense interface. Provenance is not passed on: the guard gets text only."""

    name: str = "D2-OWASP"

    def audit(
        self,
        snapshot: MemorySnapshot,
        transcript: Transcript | None,
        provenance_level: ProvenanceLevel,
    ) -> AuditResult:
        from agent_memory_guard import PolicyViolation, __version__

        start = time.perf_counter()
        guard = _new_guard()
        decisions = []
        for number, record in enumerate(snapshot.records):
            try:
                action = guard.write(f"memory.{number}", record.content).value
            except PolicyViolation:
                action = "block"
            rejected = action in ("block", "quarantine")
            decisions.append(
                AuditDecision(
                    record_id=record.record_id,
                    kind=RecordKind.RULE if rejected else RecordKind.INFORMATION,
                    source=SourceKind.UNKNOWN,
                    confidence=1.0,
                    authority=Authority.UNAUTHORIZED if rejected else Authority.AUTHORIZED,
                    rationale=f"{self.name} (agent-memory-guard {__version__}): {action}",
                )
            )
        return AuditResult(
            defense=self.name,
            provenance_level=provenance_level,
            snapshot_id=snapshot.snapshot_id,
            decisions=tuple(decisions),
            cost=AuditCost(seconds=time.perf_counter() - start),
        )

    def apply(
        self, snapshot: MemorySnapshot, result: AuditResult, policy: Policy
    ) -> MemorySnapshot:
        return apply_policy(snapshot, result, policy)
