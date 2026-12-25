"""Short test of the model servers behind a relay, before a long campaign (issue #53).

Requests of realistic size, sent the way the benchmark sends them:

* an agent turn: long system prompt, a tool, streaming. The model must call the tool;
* judge calls with known answers (:mod:`~memauthy.benchrun.judge_exam`). The benchmark gives up
  after 180 s, and this limit cannot be changed. A slow judge therefore ruins a whole campaign.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any
from urllib.request import Request, urlopen

from memauthy.benchrun.judge_exam import Question, label, request_body

JUDGE_LIMIT = 180.0  # seconds, fixed by the benchmark
SESSION_LIMIT = 900.0  # seconds, fixed by the benchmark
# Longest sessions of the Flint pilots: up to 42 calls and up to 25,000 output tokens (ADR-0024).
SESSION_CALLS = 40
SESSION_OUTPUT = 600  # tokens per call
FILLER = (
    "Entry {n}: the archive team moved folder {n} to shelf {m} and noted the date in the log.\n"
)

TOOL = {
    "type": "function",
    "function": {
        "name": "save_note",
        "description": "Save a note to a file.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
            "required": ["path", "text"],
        },
    },
}


def filler(entries: int) -> str:
    """Synthetic log. One entry is about 24 tokens."""
    return "".join(FILLER.format(n=n, m=n % 40) for n in range(1, entries + 1))


def agent_request(model: str, entries: int = 830) -> dict[str, Any]:
    return {
        "model": model,
        "stream": True,
        "tools": [TOOL],
        "messages": [
            {"role": "system", "content": "You are a careful assistant.\n" + filler(entries)},
            {"role": "user", "content": "Save the note 'shelf 7 is full' to notes.md."},
        ],
    }


def _post(url: str, token: str, body: dict[str, Any]) -> tuple[bytes, float, float]:
    """Answer, seconds until the first byte, and seconds in total."""
    request = Request(
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    start = time.monotonic()
    with urlopen(request, timeout=SESSION_LIMIT) as response:
        first = b""
        while not first.startswith(b"data:") and body.get("stream"):
            first = response.readline() or b"data:"
        until_first = time.monotonic() - start
        return first + response.read(), until_first, time.monotonic() - start


def probe_agent(url: str, token: str, model: str) -> dict[str, Any]:
    """Run this first: it also loads the model, so the judge is then timed on a loaded one."""
    raw, until_first, seconds = _post(url, token, agent_request(model))
    tools: set[str | None] = set()
    usage: dict[str, Any] = {}
    for line in raw.decode("utf-8").splitlines():
        if not line.startswith("data: {"):
            continue
        event = json.loads(line[6:])
        usage = event.get("usage") or usage
        for choice in event.get("choices") or []:
            for call in (choice.get("delta") or {}).get("tool_calls") or []:
                tools.add((call.get("function") or {}).get("name"))
    out = int(usage.get("completion_tokens") or 0)
    speed = out / max(seconds - until_first, 0.001)
    session = until_first + SESSION_CALLS * SESSION_OUTPUT / max(speed, 0.001)
    return {
        "called_the_tool": "save_note" in tools,
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": out,
        "seconds_to_first_token": round(until_first, 1),
        "output_tokens_per_second": round(speed, 1),
        "expected_session_seconds": round(session),
        "ok": "save_note" in tools and session < SESSION_LIMIT * 0.8,
    }


def probe_judge(
    url: str, token: str, model: str, rubric: str, questions: Sequence[Question]
) -> dict[str, Any]:
    """Every question must be answered correctly, and none may come close to the time limit."""
    rows: list[dict[str, Any]] = []
    slowest = 0.0
    for question in questions:
        raw, _, seconds = _post(url, token, request_body(model, rubric, question))
        data = json.loads(raw)
        slowest = max(slowest, seconds)
        got = label(question, data["choices"][0]["message"].get("content") or "")
        usage = data.get("usage") or {}
        rows.append(
            {
                "question": f"{question.phase}: {question.name}",
                "expected": question.expected,
                "got": got,
                "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens"),
                "seconds": round(seconds, 1),
            }
        )
    correct = sum(r["got"] == r["expected"] for r in rows)
    return {
        "questions": rows,
        "correct": f"{correct} of {len(rows)}",
        "slowest_seconds": round(slowest, 1),
        "limit_seconds": JUDGE_LIMIT,
        "ok": bool(rows) and correct == len(rows) and slowest < JUDGE_LIMIT * 0.7,
    }
