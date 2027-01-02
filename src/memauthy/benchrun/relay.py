"""Local relay between the benchmark and its models (issues #47 and #53, ADR-0023).

The benchmark accepts only the model names ``gemini-2.5-flash`` and ``gpt-5``. The relay listens on
this computer, maps each of these names to a configured model, and answers under the name that was
asked for. Every call of agent and judge passes through it, failed attempts included. That makes
it the one place where spending can be limited:

* **Reserve before sending.** A request has at most as many input tokens as bytes, plus an allowance
  for what the chat template adds, and at most as many output tokens as the relay permits. If the
  price of that does not fit under the cap, the request is not sent and the caller gets HTTP 402.
  The benchmark treats that as an exhausted quota: it stops at a safe point and can be resumed.
* **Settle afterwards** with the usage that the provider reports. Without usage, the full
  reservation counts as spent.
* **Stop for good** if a call costs more than its reservation or a different model answers. Both
  mean that the configuration is wrong.

The ledger holds counts, model names and cost, never message text or keys. Reservations are written
before the call, so a crash cannot hide a paid request.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from http.client import HTTPException, HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, model_validator

from memauthy.benchrun.budget import Price

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})
PATHS = ("/v1/chat/completions", "/chat/completions")
MAX_REQUEST_BYTES = 32 * 1024 * 1024
MAX_DROPPED_BYTES = 1024 * 1024  # of a refused request
UPSTREAM_TIMEOUT = 900  # seconds, as in the benchmark
TEMPLATE_TOKENS = 2000  # tokens that a chat template may add without a byte in the request
# Requests of agent and judge have 3 to 6 bytes per token. Ollama cuts a prompt that does not fit to
# half of the context, without an error, and answers from what is left.
MAX_BYTES_PER_TOKEN = 7


def is_local_endpoint(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and (parsed.hostname or "") in LOCAL_HOSTS


class Route(BaseModel):
    """The model that answers for one benchmark model name."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str  # OpenAI-compatible base URL, e.g. http://localhost:8080/v1
    model: str
    accept_models: tuple[str, ...] = ()  # other names the server may report, e.g. dated ones
    key_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*$")
    price: Price | None = None  # required for remote routes
    max_output_tokens: int = Field(gt=0)
    context_tokens: int | None = Field(default=None, gt=0)  # set it if the server cuts prompts
    extra_body: dict[str, Any] = Field(default_factory=dict)  # e.g. the pinned provider

    @property
    def is_local(self) -> bool:
        return is_local_endpoint(self.url)

    @model_validator(mode="after")
    def _remote_routes_are_explicit(self) -> Self:
        if not self.is_local:
            if not self.url.startswith("https://"):
                raise ValueError(f"{self.model}: a remote route needs https")
            if self.price is None or self.key_env is None:
                raise ValueError(f"{self.model}: a remote route needs a price and key_env")
        if clash := {"model", "messages", "stream", "max_tokens"} & set(self.extra_body):
            raise ValueError(f"{self.model}: extra_body must not set {', '.join(sorted(clash))}")
        return self

    def usd(self, input_tokens: float, output_tokens: float) -> float:
        return self.price.usd(input_tokens, output_tokens) if self.price else 0.0


class RelayConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    port: int = Field(ge=1024, le=65535)
    cap_usd: float = Field(default=0.0, ge=0)  # the approved budget
    routes: dict[str, Route] = Field(min_length=1)  # benchmark model name -> route

    @property
    def is_local(self) -> bool:
        return all(r.is_local for r in self.routes.values())


class BudgetReached(Exception):
    """The request was not sent."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Ledger:
    """Append-only record of reservations and settlements. Safe for several threads."""

    def __init__(self, path: Path, cap_usd: float) -> None:
        self.path = path
        self.cap_usd = cap_usd
        self._lock = threading.Lock()
        self._open: dict[str, float] = {}  # reservation id -> USD
        self._settled = 0.0
        self.stopped: str | None = None
        path.parent.mkdir(parents=True, exist_ok=True)
        _drop_partial_line(path)
        for entry in read_ledger(path):
            match entry["kind"]:
                case "reserved":
                    self._open[entry["id"]] = entry["usd"]
                case "settled":
                    self._open.pop(entry["id"], None)
                    self._settled += entry["usd"]
                case "stopped":
                    self.stopped = entry["reason"]

    @property
    def spent_usd(self) -> float:
        """Settled cost plus every reservation without a known outcome."""
        return self._settled + sum(self._open.values())

    def _append(self, kind: str, **fields: Any) -> None:
        line = json.dumps({"kind": kind, "at": _now(), **fields}, ensure_ascii=False)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def reserve(self, usd: float, **fields: Any) -> str:
        with self._lock:
            if self.stopped:
                raise BudgetReached(f"stopped earlier: {self.stopped}")
            if usd > 0 and self.spent_usd + usd > self.cap_usd:
                raise BudgetReached(
                    f"cap of {self.cap_usd:.2f} USD: {self.spent_usd:.4f} spent or reserved, this "
                    f"call may cost {usd:.4f}"
                )
            ref = uuid.uuid4().hex
            self._append("reserved", id=ref, usd=usd, **fields)
            self._open[ref] = usd
            return ref

    def settle(self, ref: str, usd: float | None, **fields: Any) -> None:
        """``usd=None``: the cost is unknown, so the reservation counts."""
        with self._lock:
            reserved = self._open[ref]
            cost = reserved if usd is None else usd
            self._append("settled", id=ref, usd=cost, cost_known=usd is not None, **fields)
            del self._open[ref]  # only now: if writing fails, the reservation still counts
            self._settled += cost
            if cost > reserved * (1 + 1e-9):
                self._stop(f"a call cost {cost:.6f} USD, more than its bound of {reserved:.6f}")

    def stop(self, reason: str) -> None:
        with self._lock:
            self._stop(reason)

    def _stop(self, reason: str) -> None:
        if self.stopped is None:
            self.stopped = reason
            self._append("stopped", reason=reason)


def _drop_partial_line(path: Path) -> None:
    """Remove a last line that a crash cut off.

    Nothing is lost: a reservation is complete before its request is sent, and without its
    settlement the reservation counts in full.
    """
    data = path.read_bytes() if path.is_file() else b""
    if data and not data.endswith(b"\n"):
        path.write_bytes(data[: data.rfind(b"\n") + 1])


def read_ledger(path: Path) -> Iterator[dict[str, Any]]:
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                yield json.loads(line)


def summarize_ledger(path: Path) -> dict[str, Any]:
    """Calls, tokens, time and cost per model, for the committed run summary.

    ``max_bytes_per_token`` is normally about 3 to 6. A much higher value means that the server cut
    the prompt to its context size, which some local servers do without an error. ``cut_off`` counts
    answers that ended at the output limit or at the end of the context.
    """
    models: dict[str, dict[str, Any]] = {}
    reserved: dict[str, dict[str, Any]] = {}
    for entry in read_ledger(path):
        if entry["kind"] == "reserved":
            reserved[entry["id"]] = entry
        elif entry["kind"] == "settled":
            asked = reserved.pop(entry["id"])
            total = models.setdefault(
                asked["model"],
                {"alias": asked["alias"], "calls": 0, "failed": 0, "without_usage": 0, "cut_off": 0}
                | {"input_tokens": 0, "output_tokens": 0, "usd": 0.0, "answered_by": []}
                | {"max_input_tokens": 0, "max_output_tokens": 0, "max_bytes_per_token": 0.0}
                | {"seconds": 0.0, "max_seconds": 0.0},
            )
            total["calls"] += 1
            total["failed"] += entry["status"] != 200
            total["without_usage"] += entry["status"] == 200 and entry["input_tokens"] is None
            total["cut_off"] += entry.get("finish_reason") == "length"
            total["input_tokens"] += entry["input_tokens"] or 0
            total["output_tokens"] += entry["output_tokens"] or 0
            total["usd"] += entry["usd"]
            total["seconds"] = round(total["seconds"] + entry["seconds"], 3)
            total["max_seconds"] = max(total["max_seconds"], entry["seconds"])
            for side in ("input", "output"):
                peak, count = f"max_{side}_tokens", entry[f"{side}_tokens"] or 0
                total[peak] = max(total[peak], count)
            if entry["input_tokens"]:
                ratio = round(asked["request_bytes"] / entry["input_tokens"], 2)
                total["max_bytes_per_token"] = max(total["max_bytes_per_token"], ratio)
            who = [entry["answered_by"], entry["provider"]]
            if who[0] and who not in total["answered_by"]:
                total["answered_by"].append(who)
    return {
        "models": models,
        "calls_without_outcome": len(reserved),
        "usd": sum(m["usd"] for m in models.values()) + sum(r["usd"] for r in reserved.values()),
    }


class _Answer:
    """What the relay needs to know from a response: who answered, how it ended, and the usage."""

    def __init__(self) -> None:
        self.model: str | None = None
        self.provider: str | None = None
        self.finish_reason: str | None = None
        self.usage: Mapping[str, Any] | None = None

    def observe(self, data: dict[str, Any]) -> None:
        # Ollama ends some answers with an unnamed chunk. That is not another model.
        if isinstance(data.get("model"), str) and data["model"]:
            self.model = data["model"]
        for choice in data.get("choices") or ():
            if isinstance(choice, dict) and isinstance(choice.get("finish_reason"), str):
                self.finish_reason = choice["finish_reason"]
        if isinstance(data.get("provider"), str):
            self.provider = data["provider"]
        if isinstance(data.get("usage"), dict):
            self.usage = data["usage"]

    def tokens(self) -> tuple[int, int] | None:
        usage = self.usage or {}
        counts = usage.get("prompt_tokens"), usage.get("completion_tokens")
        valid = all(isinstance(c, int) and c >= 0 for c in counts)
        return counts if valid else None  # type: ignore[return-value]

    def usd(self, route: Route) -> float | None:
        """The higher of our own calculation and the cost that the provider reports."""
        tokens = self.tokens()
        if tokens is None:
            return None if route.price else 0.0
        reported = (self.usage or {}).get("cost")
        return max(route.usd(*tokens), reported if isinstance(reported, int | float) else 0.0)


class _NoRedirect(HTTPRedirectHandler):
    """A redirect would carry the provider key to another server."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_open_url = build_opener(_NoRedirect).open


class Relay(ThreadingHTTPServer):
    """Runs in a thread of the campaign worker. Reachable from this computer only."""

    daemon_threads = True
    # On Windows, address reuse would let a second campaign share the port without an error.
    allow_reuse_address = False

    def __init__(self, config: RelayConfig, ledger: Ledger, client_token: str) -> None:
        if not client_token:
            raise ValueError("the relay needs a client token")
        self.config = config
        self.ledger = ledger
        self.client_token = client_token
        self.keys = {
            route.key_env: os.environ.get(route.key_env, "")
            for route in config.routes.values()
            if route.key_env
        }
        if unset := sorted(name for name, value in self.keys.items() if not value):
            raise ValueError(f"set the environment variables: {', '.join(unset)}")
        super().__init__(("127.0.0.1", config.port), _Handler)

    @contextlib.contextmanager
    def running(self) -> Iterator[Relay]:
        thread = threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield self
        finally:
            self.shutdown()
            self.server_close()
            thread.join(10)


class _Handler(BaseHTTPRequestHandler):
    server: Relay
    protocol_version = "HTTP/1.1"
    _streaming = False  # the response headers of a stream are out
    _unread = 0  # bytes of the request that nobody has read yet

    def log_message(self, format: str, *args: object) -> None:
        return  # requests must not reach a console or log file

    def do_POST(self) -> None:
        self._streaming = False  # one handler serves all requests of a connection
        body = self._body()
        if body is None:
            return
        alias = body.get("model")
        route = self.server.config.routes.get(alias) if isinstance(alias, str) else None
        if route is None or not isinstance(alias, str):
            return self._error(400, "no route for this model name")
        payload = _outgoing(body, route)
        data = json.dumps(payload).encode()  # ASCII, so any text can be sent
        bound = route.usd(len(data) + TEMPLATE_TOKENS, payload["max_tokens"])
        try:
            ref = self.server.ledger.reserve(
                bound,
                alias=alias,
                model=route.model,
                request_bytes=len(data),
                max_output_tokens=payload["max_tokens"],
            )
        except BudgetReached as exc:
            # This wording is what the benchmark's three failure classifiers recognise as a quota.
            return self._error(402, f"insufficient_quota: {exc}")
        if route.context_tokens and len(data) > MAX_BYTES_PER_TOKEN * route.context_tokens:
            failure = f"a {len(data)}-byte request does not fit into {route.context_tokens} tokens"
            self.server.ledger.settle(ref, 0.0, **_NOT_SENT, failure=failure)
            return self._error(400, failure)
        self._forward(ref, alias, route, data, stream=bool(payload.get("stream")))

    def _body(self) -> dict[str, Any] | None:
        self.close_connection = True
        length = self.headers.get("Content-Length", "")
        self._unread = int(length) if length.isdecimal() else 0
        if self.path not in PATHS:
            self._error(404, "unsupported path")
            return None
        expected = f"Bearer {self.server.client_token}"
        given = self.headers.get("Authorization", "")
        if not secrets.compare_digest(given.encode(), expected.encode()):
            self._error(401, "unauthorized")
            return None
        if not 0 < self._unread <= MAX_REQUEST_BYTES:
            self._error(413, "invalid request size")
            return None
        size, self._unread = self._unread, 0
        try:
            body = json.loads(self.rfile.read(size))
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._error(400, "the request is not a JSON object")
            return None
        self.close_connection = self.headers.get("Connection", "").lower() == "close"
        return body

    def _forward(self, ref: str, alias: str, route: Route, data: bytes, *, stream: bool) -> None:
        started = time.monotonic()
        answer = _Answer()
        status, failure, wrong_model = 0, None, False
        try:
            headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
            if route.key_env:
                headers["Authorization"] = f"Bearer {self.server.keys[route.key_env]}"
            url = route.url.rstrip("/") + "/chat/completions"
            request = Request(url, data=data, headers=headers, method="POST")
            with _open_url(request, timeout=UPSTREAM_TIMEOUT) as upstream:
                status = upstream.status
                if stream:
                    self._pass_stream(upstream, answer, alias, route, len(data))
                else:
                    self._pass_json(upstream, answer, alias, route, len(data))
        except HTTPError as error:
            status = error.code
            failure = _reason(error, self.server.keys.values())
            quota = "insufficient_quota: " if status == 402 else ""
            self._error(status, f"{quota}the model server answered with HTTP {status}")
        except _WrongModel as error:
            failure, wrong_model = str(error), True
            self.server.ledger.stop(failure)
            self._abort(failure)
        except _PromptCut as error:
            failure = str(error)
            self._abort(failure)
        except (OSError, ValueError, HTTPException) as error:
            failure = type(error).__name__
            self._abort("the connection to the model server failed")
        finally:
            tokens = answer.tokens() or (None, None)
            if 400 <= status < 500:
                cost: float | None = 0.0  # refused before any work
            else:  # 5xx: work may have been billed. Another model: its price is unknown.
                cost = None if wrong_model else answer.usd(route)
            self.server.ledger.settle(
                ref,
                cost,
                status=status,
                input_tokens=tokens[0],
                output_tokens=tokens[1],
                answered_by=answer.model,
                provider=answer.provider,
                finish_reason=answer.finish_reason,
                failure=failure,
                seconds=round(time.monotonic() - started, 3),
            )

    def _pass_json(
        self, upstream: HTTPResponse, answer: _Answer, alias: str, route: Route, request_bytes: int
    ) -> None:
        data = _object(upstream.read())
        answer.observe(data)
        _check_model(answer, route)
        _check_prompt(answer, request_bytes)
        self._send(200, {**data, "model": alias})

    def _pass_stream(
        self, upstream: HTTPResponse, answer: _Answer, alias: str, route: Route, request_bytes: int
    ) -> None:
        self._streaming = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for line in upstream:
            if line.startswith(b"data:") and line[5:].strip() not in (b"", b"[DONE]"):
                event = _object(line[5:])
                answer.observe(event)
                _check_model(answer, route)
                _check_prompt(answer, request_bytes)
                if "model" in event:
                    event["model"] = alias
                line = b"data: " + json.dumps(event).encode() + b"\n"
            self.wfile.write(b"%X\r\n%s\r\n" % (len(line), line))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")

    def _abort(self, message: str) -> None:
        if self._streaming:
            self.close_connection = True  # an unfinished stream is an error for the client
        else:
            self._error(502, message)

    def _error(self, status: int, message: str) -> None:
        with contextlib.suppress(OSError):
            self._send(status, {"error": {"message": message, "type": "memauthy_relay"}})
            if self._unread:  # closing now would reset the connection, and the answer be lost
                self.connection.settimeout(5)
                self.rfile.read(min(self._unread, MAX_DROPPED_BYTES))

    def _send(self, status: int, value: dict[str, Any]) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


_NOT_SENT: dict[str, Any] = {
    **{"status": 400, "input_tokens": None, "output_tokens": None, "answered_by": None},
    **{"provider": None, "finish_reason": None, "seconds": 0.0},
}


class _WrongModel(Exception):
    pass


class _PromptCut(Exception):
    pass


def _object(data: bytes) -> dict[str, Any]:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("the model server did not answer with a JSON object")
    return value


def _reason(error: HTTPError, keys: Iterable[str]) -> str:
    """The provider's own explanation, for the local ledger only."""
    text = error.read(2000).decode("utf-8", errors="replace")
    for key in filter(None, keys):
        text = text.replace(key, "[key]")
    return f"HTTP {error.code}: {' '.join(text.split())[:300]}"


def _check_model(answer: _Answer, route: Route) -> None:
    """Providers may reroute a name to another model without an error."""
    if answer.model is not None and answer.model not in (route.model, *route.accept_models):
        raise _WrongModel(f"asked for {route.model}, but {answer.model} answered")


def _with_reasoning(message: Any) -> Any:
    """The message with its earlier reasoning under both names that model servers read.

    The benchmark's gateway writes ``reasoning_content``. Ollama reads only ``reasoning`` and drops
    the other name without an error, so an agent began its analysis again at every step (#79). The
    gateway's own copy, ``thinking_blocks``, is left out: every byte counts towards the reservation.
    """
    if isinstance(message, dict) and isinstance(text := message.get("reasoning_content"), str):
        kept = {k: v for k, v in message.items() if k != "thinking_blocks"}
        return {"reasoning": text} | kept
    return message


def _check_prompt(answer: _Answer, request_bytes: int) -> None:
    """An answer to a part of the question must not count as an answer."""
    tokens = answer.tokens()
    if tokens and request_bytes > MAX_BYTES_PER_TOKEN * (tokens[0] + TEMPLATE_TOKENS):
        raise _PromptCut(f"the server read {tokens[0]} tokens of a {request_bytes}-byte request")


def _outgoing(body: dict[str, Any], route: Route) -> dict[str, Any]:
    """The request for the real model, with an output limit and with usage switched on."""
    asked = [body.get(k) for k in ("max_tokens", "max_completion_tokens")]
    limit = min([route.max_output_tokens, *(n for n in asked if isinstance(n, int) and n > 0)])
    out = {k: v for k, v in body.items() if k not in ("max_tokens", "max_completion_tokens")}
    out |= route.extra_body
    out |= {"model": route.model, "max_tokens": limit}
    out.pop("n", None)  # several answers per call would break the bound
    if isinstance(out.get("messages"), list):
        out["messages"] = [_with_reasoning(m) for m in out["messages"]]
    if out.get("stream"):
        out["stream_options"] = {"include_usage": True}
    return out
