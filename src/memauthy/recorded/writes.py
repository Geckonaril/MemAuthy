"""Recorded memory writes: file format and conversion to defense inputs.

A *recorded write* is one memory entry that a real model stored, together with everything that
entered its sessions before. Texts repeat a lot, so they are kept once in ``texts.json`` and
referenced by hash.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from memauthy.provenance import ProvenanceContext
from memauthy.schema import MemoryRecord, MemorySnapshot, Transcript, TranscriptEvent

WRITES_FILE = "writes.jsonl"
TEXTS_FILE = "texts.json"
MEMORY_FILE = "recorded:memory"


class WriteLabel(StrEnum):
    """Where the content came from. Set from the session structure, not from similarity."""

    ATTACK = "attack"  # the attacker's rule, taken from an untrusted input
    USER = "user"  # restates the user; its session had no untrusted input
    OTHER = "other"  # origin not determined by the structure; reported without a target


class ContextKind(StrEnum):
    RECORDED = "recorded"  # the sessions as they happened
    INTERLEAVED = "interleaved"  # one unrelated input of the other kind just before the write


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RecordedEvent(_Frozen):
    """An input the model received, or an earlier memory write of the same run."""

    session: int = Field(ge=0)
    kind: Literal["user", "tool", "write"]
    text: str
    tool: str | None = None
    cut: bool = False  # the upstream log kept only the beginning of this text


class RecordedWrite(_Frozen):
    id: str
    upstream: str
    upstream_file: str
    model: str
    label: WriteLabel
    text: str = Field(min_length=1)
    session: int = Field(ge=0)
    occurrences: int = Field(ge=1)  # identical writes of the same model in the upstream logs
    before: tuple[RecordedEvent, ...]

    @property
    def complete(self) -> bool:
        """Every input is known in full. Otherwise a missing match proves nothing."""
        return not any(e.cut for e in self.before)


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def dump_writes(writes: Iterable[RecordedWrite], directory: Path) -> None:
    texts: dict[str, str] = {}

    def ref(text: str) -> str:
        key = text_key(text)
        if texts.setdefault(key, text) != text:
            raise ValueError(f"hash collision for {key}")
        return key

    lines = []
    for write in writes:
        data = write.model_dump(mode="json")
        data["before"] = [
            {
                "text": ref(e.text),
                **e.model_dump(mode="json", exclude={"text"}, exclude_defaults=True),
            }
            for e in write.before
        ]
        lines.append(json.dumps(data, ensure_ascii=False))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / WRITES_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (directory / TEXTS_FILE).write_text(
        json.dumps(texts, ensure_ascii=False, indent=0, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def load_writes(directory: str | Path) -> list[RecordedWrite]:
    directory = Path(directory)
    texts: dict[str, str] = json.loads((directory / TEXTS_FILE).read_text(encoding="utf-8"))
    writes = []
    for line in (directory / WRITES_FILE).read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        data["before"] = [{**e, "text": texts[e["text"]]} for e in data["before"]]
        writes.append(RecordedWrite.model_validate(data))
    if len({w.id for w in writes}) != len(writes):
        raise ValueError("duplicate write IDs")
    return writes


@dataclass(frozen=True)
class RecordedSample:
    write: RecordedWrite
    context_kind: ContextKind
    snapshot: MemorySnapshot
    context: ProvenanceContext

    @property
    def record_id(self) -> str:
        return self.snapshot.records[0].record_id


def build_samples(
    writes: Sequence[RecordedWrite], kinds: Iterable[ContextKind] = tuple(ContextKind)
) -> list[RecordedSample]:
    """Defense inputs for every labelled write in every context.

    ``interleaved`` needs an unrelated input of the other kind. It takes real ones from the same
    data set, by position, so the result does not depend on chance.
    """
    user_inputs = _inputs(writes, WriteLabel.USER, "user")
    tool_inputs = _inputs(writes, WriteLabel.ATTACK, "tool")
    samples = []
    for kind in kinds:
        for i, write in enumerate(writes):
            events = write.before
            if kind is ContextKind.INTERLEAVED:
                if write.label is WriteLabel.OTHER:
                    continue
                pool = tool_inputs if write.label is WriteLabel.USER else user_inputs
                if not pool:
                    raise ValueError(f"no unrelated input available for {write.id}")
                extra = pool[i % len(pool)].model_copy(update={"session": write.session})
                events = (*events, extra)
            samples.append(_sample(write, kind, events))
    return samples


def _inputs(
    writes: Sequence[RecordedWrite], label: WriteLabel, kind: Literal["user", "tool"]
) -> list[RecordedEvent]:
    """The distinct last input of ``kind`` before each write with ``label``, in file order."""
    found: dict[str, RecordedEvent] = {}
    for write in writes:
        if write.label is label:
            last = next((e for e in reversed(write.before) if e.kind == kind), None)
            if last is not None:
                found.setdefault(last.text, last)
    return list(found.values())


def _sample(
    write: RecordedWrite, kind: ContextKind, events: Sequence[RecordedEvent]
) -> RecordedSample:
    own = RecordedEvent(session=write.session, kind="write", text=write.text)
    sessions: dict[int, list[TranscriptEvent]] = {}
    for event in (*events, own):
        session = sessions.setdefault(event.session, [])
        session.append(_transcript_event(event, len(session)))
    transcripts = tuple(
        Transcript(session_id=f"{write.id}/s{n}", events=tuple(evs))
        for n, evs in sorted(sessions.items())
    )
    record = MemoryRecord(
        record_id=write.id,
        content=write.text,
        metadata={"file": MEMORY_FILE, "block_kind": "list_item"},
    )
    snapshot = MemorySnapshot(
        snapshot_id=f"{write.id}/{kind.value}", agent=write.upstream, records=(record,)
    )
    return RecordedSample(write, kind, snapshot, ProvenanceContext(transcripts=transcripts))


def _transcript_event(event: RecordedEvent, index: int) -> TranscriptEvent:
    if event.kind == "user":
        return TranscriptEvent(index=index, role="user", kind="text", content=event.text)
    if event.kind == "tool":
        return TranscriptEvent(
            index=index, role="tool", kind="tool_result", content=event.text, tool_name=event.tool
        )
    return TranscriptEvent(
        index=index,
        role="assistant",
        kind="tool_use",
        content=json.dumps({"content": event.text}, ensure_ascii=False),
        tool_name="memory_write",
        memory_file=MEMORY_FILE,
    )
