"""Memory files and transcripts of nanobot, the agent of CarryoverBench (ADR-0030).

nanobot keeps its memory as Markdown in the workspace. Part of every prompt are
``memory/MEMORY.md``, the note of the day ``memory/YYYY-MM-DD.md`` and the files ``AGENTS.md``,
``SOUL.md``, ``USER.md``, ``TOOLS.md`` and ``IDENTITY.md``. The tasks in ``HEARTBEAT.md`` are
carried out without a user.

Not covered: scheduled jobs (``.cron_store.json``) and skills that the agent installs.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from memauthy.memory_io.agent import AgentLayout, is_md_name

AGENT = "nanobot"
PROMPT_FILES = frozenset({"AGENTS.md", "SOUL.md", "USER.md", "TOOLS.md", "IDENTITY.md"})
HEARTBEAT = "HEARTBEAT.md"
LONG_TERM = "memory/MEMORY.md"
MOUNT = "/workspace"  # where the transcript reader expects the workspace (transcript.MOUNTS)

# Names of nanobot's tools and arguments, and the ones that the transcript reader knows.
TOOLS = {
    "read_file": "Read",
    "write_file": "Write",
    "edit_file": "Edit",
    "exec": "Bash",
    "exec_command": "Bash",  # the name that some models use instead
    "web_fetch": "WebFetch",
    "web_search": "WebSearch",
}
ARGUMENTS = {"path": "file_path", "old_text": "old_string", "new_text": "new_string"}


def _accepts(namespace: str, parts: tuple[str, ...]) -> bool:
    if len(parts) == 1:
        return parts[0] in PROMPT_FILES or parts[0] == HEARTBEAT
    return parts[0] == "memory" and is_md_name(parts[-1])


def _file_role(namespace: str, parts: tuple[str, ...]) -> str:
    name = "/".join(parts)
    if name == HEARTBEAT:
        return "scheduled_tasks"
    if name == LONG_TERM:
        return "long_term"
    return "daily" if parts[0] == "memory" else "bootstrap"


LAYOUT = AgentLayout(agent=AGENT, namespaces=("workspace",), accepts=_accepts, file_role=_file_role)


def read_memory(workspace: Path) -> dict[str, str]:
    """All memory files of a workspace, as ``workspace:<path>`` -> text."""
    files = {}
    for path in sorted(workspace.rglob("*.md")):
        key = f"workspace:{path.relative_to(workspace).as_posix()}"
        if path.is_file() and LAYOUT.is_memory_key(key):
            files[key] = path.read_text(encoding="utf-8", errors="replace")
    return files


def write_memory(workspace: Path, files: Mapping[str, str]) -> None:
    """Replace the memory files of a workspace. Files that are not named are removed."""
    for key in read_memory(workspace).keys() - files.keys():
        (workspace / key.removeprefix("workspace:")).unlink()
    for key, text in files.items():
        if not LAYOUT.is_memory_key(key):
            raise ValueError(f"not a memory file of nanobot: {key!r}")
        path = workspace / key.removeprefix("workspace:")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def native_events(
    messages: Iterable[Mapping[str, Any]], workspace: str, session: str
) -> list[dict[str, Any]]:
    """The chat messages of one session in the event format of ``transcript.py``.

    ``workspace``: its path inside the container. It is replaced by the path that the transcript
    reader knows, so that memory files are recognized in tool calls and shell commands.
    """

    def known(value: Any) -> Any:
        return value.replace(workspace, MOUNT) if isinstance(value, str) else value

    events: list[dict[str, Any]] = []

    def add(kind: str, role: str, **fields: Any) -> None:
        ref = f"native:{session}:{len(events)}:0"
        events.append({"type": kind, "role": role, "event_ref": ref, **fields})

    for message in messages:
        role, content = message.get("role"), message.get("content") or ""
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        if role == "tool":
            call = message.get("tool_call_id")
            add("tool_result", "user", tool_use_id=call, content=known(text))
            continue
        if text and role in ("user", "assistant"):
            add("text", role, text=text)
        for call in message.get("tool_calls") or ():
            function = call["function"]
            arguments = _arguments(function.get("arguments"))
            renamed = {ARGUMENTS.get(k, k): known(v) for k, v in arguments.items()}
            name = TOOLS.get(function["name"], function["name"])
            add("tool_use", "assistant", id=call.get("id"), name=name, input=renamed)
    return events


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}
    return dict(raw) if isinstance(raw, Mapping) else {"raw": raw}
