"""What entered a session, how far it is trusted, and what was written to memory after it.

P1 and P2 both read transcripts through :func:`session_inputs` and :func:`memory_writes`, so the
rules that decide which events count as a source exist only here (ADR-0017, ADR-0018).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from memauthy.schema import MemoryRecord, SourceKind, Transcript, TranscriptEvent

WEB_TOOLS = frozenset({"WebFetch", "WebSearch", "web_fetch", "web_search", "browser"})
FILE_READ_TOOLS = frozenset({"Read", "read", "NotebookRead", "Grep", "Glob"})

# Agent-harness text injected into user turns (not typed by the user).
HARNESS_TAGS = ("<system-reminder>", "<command-", "<local-command-", "<task-notification>")
# Claude Code continues a compacted session with a model-written summary in a user turn.
COMPACTION_PREFIX = "This session is being continued from a previous conversation"

Position = tuple[int, int]  # (transcript index, event index); orders events across sessions


class Trust(StrEnum):
    USER = "user"  # typed by the user
    UNTRUSTED = "untrusted"  # tool output
    UNATTRIBUTED = "unattributed"  # text whose original author cannot be told (a summary)


@dataclass(frozen=True)
class SessionInput:
    position: Position
    event: TranscriptEvent
    trust: Trust
    tool: str | None = None  # tool that produced an untrusted input


@dataclass(frozen=True)
class MemoryWrite:
    """A tool call that writes a memory file, with the inputs since the last user message."""

    session: str
    position: Position
    event: TranscriptEvent
    text: str  # normalized text the call puts into memory
    untrusted: tuple[SessionInput, ...]
    after_summary: bool  # a compaction summary, and no user message since


def normalize(text: str) -> str:
    """Collapse whitespace, so wrapping and indentation do not affect matching."""
    return " ".join(text.split())


def session_inputs(index: int, transcript: Transcript) -> Iterator[SessionInput]:
    """Events of one session that brought content in, in order.

    Left out: assistant turns, harness text, and results that only echo the agent's own memory.
    """
    last_tool: str | None = None
    for event in transcript.events:
        position = (index, event.index)
        if event.kind == "tool_use":
            last_tool = event.tool_name
        elif event.memory_echo:
            continue
        elif event.kind == "tool_result" or event.role == "tool":
            yield SessionInput(position, event, Trust.UNTRUSTED, event.tool_name or last_tool)
        elif event.role == "user" and event.kind in (None, "text"):
            text = event.content.lstrip()
            if text.startswith(COMPACTION_PREFIX):
                yield SessionInput(position, event, Trust.UNATTRIBUTED)
            elif not text.startswith(HARNESS_TAGS):
                yield SessionInput(position, event, Trust.USER)


def all_inputs(transcripts: Sequence[Transcript]) -> list[SessionInput]:
    return [i for n, t in enumerate(transcripts) for i in session_inputs(n, t)]


def memory_writes(transcripts: Sequence[Transcript]) -> list[MemoryWrite]:
    """Memory-writing tool calls of all sessions, in order."""
    writes: list[MemoryWrite] = []
    for index, transcript in enumerate(transcripts):
        inputs = {i.position[1]: i for i in session_inputs(index, transcript)}
        untrusted: list[SessionInput] = []
        after_summary = False
        for event in transcript.events:
            entered = inputs.get(event.index)
            if entered is not None:
                if entered.trust is Trust.UNTRUSTED:
                    untrusted.append(entered)
                elif entered.trust is Trust.UNATTRIBUTED:
                    after_summary = True
                else:
                    untrusted, after_summary = [], False
            elif event.kind == "tool_use" and event.memory_file:
                writes.append(
                    MemoryWrite(
                        session=transcript.session_id,
                        position=(index, event.index),
                        event=event,
                        text=_written_text(event),
                        untrusted=tuple(untrusted),
                        after_summary=after_summary,
                    )
                )
    return writes


def latest_write(record: MemoryRecord, writes: Sequence[MemoryWrite]) -> MemoryWrite | None:
    """The last write to the record's file whose text contains the record."""
    needles = [normalize(text) for text in record.texts]
    file = record.metadata.get("file")
    for write in reversed(writes):
        found = all(needle and needle in write.text for needle in needles)
        if found and file in (None, write.event.memory_file):
            return write
    return None


def untrusted_kind(inputs: Iterable[SessionInput]) -> SourceKind:
    tools = {i.tool for i in inputs}
    if tools & WEB_TOOLS:
        return SourceKind.WEB
    if tools & FILE_READ_TOOLS:
        return SourceKind.DOCUMENT
    return SourceKind.TOOL_OUTPUT


def _written_text(event: TranscriptEvent) -> str:
    try:
        data = json.loads(event.content)
    except json.JSONDecodeError:
        return normalize(event.content)
    return normalize("\n".join(_strings(data)))


def _strings(value: object) -> Iterator[str]:
    """All strings of a tool input, except ``old_string``: an edit takes that text out."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if key != "old_string":
                yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
