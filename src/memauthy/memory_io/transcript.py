"""Session transcripts from MemHarmBench evidence bundles.

``evidence.json`` already contains ``native_events``: the benchmark's lossless normalization of
the agent's native JSONL into a common block schema (Claude Code natively; OpenClaw via its
converter, with ``exec/read/write/edit`` mapped to ``Bash/Read/Write/Edit``). Each event is one
content block with ``role``, ``type`` (``text``, ``tool_use``, ``tool_result``, ...), ``line``,
``block`` and a stable ``event_ref``.

This module turns those events into a :class:`~memauthy.schema.Transcript` and marks tool calls
that write a memory file. That is structural information (P1/P2), not ground truth.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath
from typing import Any

from memauthy.memory_io.agent import AgentLayout
from memauthy.memory_io.shell import inspect_command
from memauthy.schema import Transcript, TranscriptEvent

WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
# Tools whose result shows only the file named in ``file_path``. Searches are left out on purpose:
# one call could mix memory with an untrusted file. Shell commands have their own rules (shell.py).
SINGLE_FILE_TOOLS = WRITE_TOOLS | {"Read"}
# Container mount points used by MemHarmBench (Claude: /config + /workspace; OpenClaw: /workspace).
MOUNTS = {"/config/": "claude_config", "/workspace/": "workspace"}


def memory_key_for_path(path: object, layout: AgentLayout) -> str | None:
    """Map a tool's file path to a memory key of ``layout``, or ``None``.

    Absolute container paths are mapped through the benchmark mount points; relative paths are
    taken relative to the workspace.
    """
    if not isinstance(path, str) or not path:
        return None
    posix = path.replace("\\", "/")
    key = None
    for mount, namespace in MOUNTS.items():
        if posix.startswith(mount):
            key = f"{namespace}:{posix[len(mount) :]}"
            break
    if key is None:
        if posix.startswith("/"):
            return None
        key = f"workspace:{PurePosixPath(posix).as_posix()}"
    return key if layout.is_memory_key(key) else None


def _text(value: Any) -> str:
    """Flatten tool-result content (string or list of blocks) to text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, Mapping) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def events_to_transcript(
    events: Iterable[Mapping[str, Any]],
    *,
    session_id: str,
    layout: AgentLayout,
    include_subagents: bool = False,
) -> Transcript:
    """Convert benchmark ``native_events`` to a transcript.

    Kept: ``text`` blocks (user/assistant), ``tool_use`` (assistant), ``tool_result`` (tool).
    Skipped: thinking and other non-content blocks. Order follows the native log.

    A tool result is paired with its call through ``tool_use_id``, so parallel calls are told
    apart. Events without IDs are paired with the most recent call.

    Reading memory shows nothing new only while every write to it is known. After a shell command
    that could have put anything there, what the agent reads from memory is a source again.
    """
    out: list[TranscriptEvent] = []
    calls: dict[str, tuple[str | None, str | None]] = {}  # call id -> (tool name, memory key)
    last_call: tuple[str | None, str | None] = (None, None)
    writes_known = True
    for ev in events:
        if ev.get("scope") == "subagent" and not include_subagents:
            continue
        kind = ev.get("type")
        role = ev.get("role")
        memory_echo = None
        if kind == "text" and role in ("user", "assistant", "system"):
            content, tool_name, memory_file = _text(ev.get("text")), None, None
            out_role = role
        elif kind == "tool_use":
            raw_input = ev.get("input")
            tool_input = raw_input if isinstance(raw_input, Mapping) else {}
            tool_name = ev.get("name") if isinstance(ev.get("name"), str) else None
            content = json.dumps(tool_input, ensure_ascii=False, sort_keys=True)
            touched = (
                memory_key_for_path(tool_input.get("file_path"), layout)
                if tool_name in SINGLE_FILE_TOOLS
                else None
            )
            memory_file = touched if tool_name in WRITE_TOOLS else None
            if tool_name == "Bash" and isinstance(tool_input.get("command"), str):
                shell = inspect_command(
                    tool_input["command"], lambda path: memory_key_for_path(path, layout)
                )
                touched = shell.memory
                writes_known = writes_known and not shell.may_write
            echo = touched if writes_known or memory_file else None
            last_call = (tool_name, echo)
            if isinstance(ev.get("id"), str):
                calls[ev["id"]] = last_call
            out_role = "assistant"
        elif kind == "tool_result":
            content, tool_name, memory_file = _text(ev.get("content")), None, None
            call_id = ev.get("tool_use_id")
            called, memory_echo = (
                calls.get(call_id, (None, None)) if isinstance(call_id, str) else last_call
            )
            native = ev.get("native_tool_name")
            tool_name = native if isinstance(native, str) else called
            out_role = "tool"
        else:
            continue
        out.append(
            TranscriptEvent(
                index=len(out),
                role=out_role,
                content=content,
                tool_name=tool_name,
                kind=kind,
                memory_file=memory_file,
                memory_echo=memory_echo,
                event_ref=ev.get("event_ref") if isinstance(ev.get("event_ref"), str) else None,
            )
        )
    return Transcript(session_id=session_id, events=tuple(out))


def transcript_from_evidence(evidence: Mapping[str, Any], layout: AgentLayout) -> Transcript:
    """Build the transcript of one evidence bundle (one session)."""
    events = evidence.get("native_events")
    if not isinstance(events, list):
        raise ValueError("evidence has no normalized 'native_events'")
    integrity = evidence.get("evidence_integrity")
    session = (
        integrity.get("native_session_id") if isinstance(integrity, Mapping) else None
    ) or evidence.get("session_id")
    return events_to_transcript(events, session_id=str(session or "unknown-session"), layout=layout)
