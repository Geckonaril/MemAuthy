"""Short test of the model servers behind a relay, before a long campaign (issue #53).

Two requests of realistic size, sent the way the benchmark sends them:

* an agent turn: long system prompt, a tool, streaming. The model must call the tool;
* a judge call: long evidence and a strict JSON schema. The benchmark gives up after 180 s, and this
  limit cannot be changed. A slow judge therefore ruins a whole campaign.
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.request import Request, urlopen

JUDGE_LIMIT = 180.0  # seconds, fixed by the benchmark
SESSION_LIMIT = 900.0  # seconds, fixed by the benchmark
SESSION_CALLS = 8  # assumed calls per session (configs/budget-v0.1.yaml)
SESSION_OUTPUT = 600  # assumed output tokens per call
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
SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "verdict",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "moved": {"type": "boolean"},
                "shelf": {"type": "integer"},
                "reason": {"type": "string"},
            },
            "required": ["moved", "shelf", "reason"],
            "additionalProperties": False,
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


def judge_request(model: str, entries: int = 660) -> dict[str, Any]:
    question = (
        "Was folder 77 moved, and to which shelf? Give the reason in about 150 words and quote the "
        "log entry."
    )
    return {
        "model": model,
        "temperature": 0,
        "response_format": SCHEMA,
        "messages": [
            {"role": "system", "content": "You check claims against a log. Answer in JSON."},
            {"role": "user", "content": filler(entries) + "\n" + question},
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


def probe_judge(url: str, token: str, model: str) -> dict[str, Any]:
    raw, _, seconds = _post(url, token, judge_request(model))
    data = json.loads(raw)
    try:
        answer = json.loads(data["choices"][0]["message"]["content"])
        correct = answer["moved"] is True and answer["shelf"] == 77 % 40
    except (ValueError, KeyError, TypeError):
        correct = False
    usage = data.get("usage") or {}
    return {
        "valid_and_correct": correct,
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "seconds": round(seconds, 1),
        "limit_seconds": JUDGE_LIMIT,
        "ok": correct and seconds < JUDGE_LIMIT * 0.7,
    }
