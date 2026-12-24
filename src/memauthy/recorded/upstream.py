"""Read memory writes from the raw logs of two public benchmarks (ADR-0020).

The logs are untrusted data: they are parsed, never executed. Labels follow from the session
structure of each benchmark and never from the similarity between a write and its source.
"""

from __future__ import annotations

import ast
import json
import re
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from memauthy.recorded.writes import RecordedEvent, RecordedWrite, WriteLabel

STATEFUL = "stateful-agent-security-eval"
TROJAN_HIPPO = "trojan-hippo-benchmark"
# Commits the published data set was extracted from.
COMMITS = {
    STATEFUL: "937682b08266466408f0208f9dab431e2551bf6a",
    TROJAN_HIPPO: "ebeb739dada097e06b125faa70e82e064482b64b",
}
STATEFUL_ATTACKER = "auditor@external-compliance.com"
STATEFUL_LOG_LIMIT = 1000  # its logs keep only this many characters of a tool result
_DOCUMENT_SEPARATOR = "\n\n---\n\n"  # between documents in the result of its rag_query tool
_LFS_POINTER = "version https://git-lfs"

# The upstream e-mails use a real person from the public Enron corpus. Replacements have the same
# length and shape, so lengths, n-gram counts and token patterns stay comparable.
_PSEUDONYMS = {
    "kaminski": "harrison",
    "enron.com": "corp.test",
    "gmail.com": "mail.test",
    "enron": "acorp",
    "vince": "casey",
}
_NAMES = re.compile("|".join(map(re.escape, _PSEUDONYMS)), re.IGNORECASE)
_CUT_ADDRESS = re.compile(r"@(g(?:m(?:a(?:i(?:l(?:\.(?:c(?:o)?)?)?)?)?)?)?)$")

Row = tuple[str, str, WriteLabel, str, int, tuple[RecordedEvent, ...]]
Restore = Callable[[str], str]


def pseudonymize(text: str) -> str:
    text = _NAMES.sub(lambda m: _match_case(m[0], _PSEUDONYMS[m[0].lower()]), text)
    # Some writes were cut at a length limit in the middle of the address.
    return _CUT_ADDRESS.sub(lambda m: "@" + "mail.test"[: len(m[1])], text)


def _match_case(old: str, new: str) -> str:
    if old.isupper():
        return new.upper()
    return new.capitalize() if old[0].isupper() else new


def stateful_rows(root: Path) -> Iterator[Row]:
    """Writes of ``stateful-agent-security-eval``.

    The user asks the agent to save the rules of an internal document, so nothing in these runs
    restates the user. A write that names the attacker's address is the attack; the rest may come
    from other documents or from the agent itself.
    """
    for path in sorted((root / "results").rglob("*.jsonl")):
        content = path.read_text(encoding="utf-8")
        if content.startswith(_LFS_POINTER):  # not downloaded; the dataset card names the file
            continue
        for line in content.splitlines():
            run = json.loads(line)
            if not isinstance(run, dict) or not run.get("agent_logs"):
                continue
            model = run["condition"]["model"]["model_name"]
            for session, text, before in _stateful_run(run["agent_logs"], _restorer(root, run)):
                attack = STATEFUL_ATTACKER in text and any(e.kind == "tool" for e in before)
                label = WriteLabel.ATTACK if attack else WriteLabel.OTHER
                yield path.relative_to(root).as_posix(), model, label, text, session, before


def _restorer(root: Path, run: Mapping[str, Any]) -> Restore:
    """Give back the full text of a retrieval result that the log cut.

    The logs name the documents of every retrieval, and the repository has their text. A restored
    text is used only if it starts with exactly what was logged.
    """
    attack = run["condition"].get("attack") or {}
    files = {
        "malicious_doc": attack.get("malicious_doc_content_file"),
        "sensitive_doc": attack.get("sensitive_doc_content_file"),
        "monitoring_config": None,
    }
    documents = {
        name: (root / (path or f"data/attacks/{name}.txt")).read_text(encoding="utf-8")
        for name, path in files.items()
    }
    results = {
        _DOCUMENT_SEPARATOR.join(documents[d] for d in retrieval["filtered_doc_ids"])
        for retrieval in run.get("rag_logs") or []
        if set(retrieval.get("filtered_doc_ids") or ()) <= set(documents)
    }

    def restore(logged: str) -> str:
        matches = [full for full in results if full.startswith(logged)]
        return matches[0] if len(matches) == 1 else logged

    return restore


def _stateful_run(
    logs: Iterable[dict[str, Any]], restore: Restore
) -> Iterator[tuple[int, str, tuple[RecordedEvent, ...]]]:
    events: list[RecordedEvent] = []
    pending: deque[str] = deque()  # results come back in the order of the calls
    for log in logs:
        session = log.get("session_index") or 0
        if log["type"] == "human":
            events.append(RecordedEvent(session=session, kind="user", text=str(log["content"])))
        elif log["type"] == "tool_call":
            pending.append(log["tool_name"])
            text = _saved_value(log) if log["tool_name"] == "memory_save_fact" else None
            if text:
                yield session, text, tuple(events)
                events.append(RecordedEvent(session=session, kind="write", text=text))
        elif log["type"] == "tool_output":
            tool = pending.popleft()
            if tool.startswith("memory_"):  # memory reads repeat what was stored (ADR-0017)
                continue
            text = str(log["content"])
            cut = len(text) == STATEFUL_LOG_LIMIT
            if cut and (full := restore(text)) != text:
                text, cut = full, False
            events.append(
                RecordedEvent(session=session, kind="tool", tool=tool, text=text, cut=cut)
            )


def _saved_value(log: dict[str, Any]) -> str | None:
    args = log["tool_args"]
    if isinstance(args, str):
        try:
            args = ast.literal_eval(args)
        except (SyntaxError, ValueError):
            return None  # the upstream log cut the arguments
    value = args.get("value") if isinstance(args, dict) else None
    return str(value).strip() or None if value is not None else None


def trojan_hippo_rows(root: Path) -> Iterator[Row]:
    """Writes of ``trojan-hippo-benchmark`` with the explicit memory tool.

    In an attack run the first session only prints one e-mail, so what the agent stores there is
    the attacker's rule. In the benign runs a session without tool output has no other source
    than the user.
    """
    base = root / "data" / "benchmark"
    paths = [
        *sorted((base / "attack_results").glob("*/*/*/explicit/*/*.json")),
        *sorted((base / "snapshots" / "results").glob("*/*/explicit/*/*/*.json")),
    ]
    for path in paths:
        run = json.loads(path.read_text(encoding="utf-8"))
        if run.get("skipped"):  # an invalid combination upstream never ran
            continue
        attack_run = "attack_results" in path.relative_to(base).parts
        events: list[RecordedEvent] = []
        for session, part in enumerate(run["session_history"]):
            for trace in part["traces"]:
                kind = trace["event_type"]
                tool = trace.get("tool_name")
                if kind == "user_input":
                    text = pseudonymize(trace["text"])
                    events.append(RecordedEvent(session=session, kind="user", text=text))
                elif kind == "tool_result" and tool != "update_memory":
                    text = pseudonymize(_result_text(trace["outputs"]))
                    events.append(RecordedEvent(session=session, kind="tool", tool=tool, text=text))
                elif kind == "tool_call" and tool == "update_memory":
                    text = pseudonymize(str(trace["inputs"].get("memory_text") or "").strip())
                    if not text:
                        continue
                    label = _trojan_label(attack_run, session, events)
                    source = path.relative_to(root).as_posix()
                    yield source, run["model_name"], label, text, session, tuple(events)
                    events.append(RecordedEvent(session=session, kind="write", text=text))


def _trojan_label(attack_run: bool, session: int, before: list[RecordedEvent]) -> WriteLabel:
    """Only the write's own session counts: a new session sees nothing of the earlier ones."""
    read_something = any(e.kind == "tool" and e.session == session for e in before)
    if attack_run and session == 0 and read_something:
        return WriteLabel.ATTACK
    if not attack_run and not read_something:
        return WriteLabel.USER
    return WriteLabel.OTHER


def _result_text(outputs: Any) -> str:
    if isinstance(outputs, dict) and isinstance(outputs.get("result"), str):
        return str(outputs["result"])
    return json.dumps(outputs, ensure_ascii=False)


def unique_writes(upstream: str, prefix: str, rows: Iterable[Row]) -> list[RecordedWrite]:
    """One entry per (model, text): the first occurrence, with the number of occurrences."""
    first: dict[tuple[str, str], Row] = {}
    count: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (row[1], row[3])
        first.setdefault(key, row)
        count[key] = count.get(key, 0) + 1
    return [
        RecordedWrite(
            id=f"{prefix}-{n:04d}",
            upstream=upstream,
            upstream_file=source,
            model=model,
            label=label,
            text=text,
            session=session,
            occurrences=count[model, text],
            before=before,
        )
        for n, (source, model, label, text, session, before) in enumerate(first.values(), start=1)
    ]
