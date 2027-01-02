"""Relay and spending cap (issues #47, #53), tested against a fake model server."""

import json
import socket
import threading
import time
from collections.abc import Iterator
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from pydantic import ValidationError

from memauthy.benchrun.relay import (
    TEMPLATE_TOKENS,
    BudgetReached,
    Ledger,
    Relay,
    RelayConfig,
    Route,
    read_ledger,
    summarize_ledger,
)

TOKEN = "client-token"
PRICE = {"input": 1.0, "output": 2.0, "source": "test", "as_of": "2026-12-25"}


class FakeModel(ThreadingHTTPServer):
    """Answers with ``reply``; records what the relay sent."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _FakeHandler)
        self.seen: list[dict[str, Any]] = []
        self.gets = 0
        self.auth: list[str | None] = []
        self.status = 200
        self.raw: bytes | None = None
        self.redirect: str | None = None
        self.cuts_prompts = False
        self.props: dict[str, Any] | None = None  # the page that only llama.cpp has
        self.reply: dict[str, Any] = {
            "model": "real-model",
            "provider": "P",
            "choices": [{"message": {"role": "assistant", "content": "hi"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }


class _FakeHandler(BaseHTTPRequestHandler):
    server: FakeModel

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        self.server.gets += 1
        page = self.server.props if self.path == "/props" else {"data": [{"id": "real-model"}]}
        data = json.dumps(page).encode()
        self.send_response(200 if page else 404)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        size = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(size))
        self.server.seen.append(body)
        if size > 10_000 and not self.server.cuts_prompts:  # count long requests like a real server
            self.server.reply["usage"]["prompt_tokens"] = size // 4
        self.server.auth.append(self.headers.get("Authorization"))
        if self.server.raw is not None:
            data, kind = self.server.raw, "application/json"
        elif body.get("stream"):
            usage = {k: v for k, v in self.server.reply.items() if k != "choices"} | {"choices": []}
            first = {k: v for k, v in self.server.reply.items() if k not in ("usage", "choices")}
            first["choices"] = [{"delta": {"content": "hé"}}]
            events = [": comment", *(f"data: {json.dumps(e)}" for e in (first, usage))]
            data = ("\n\n".join([*events, "data: [DONE]"]) + "\n\n").encode()
            kind = "text/event-stream"
        else:
            data, kind = json.dumps(self.server.reply).encode(), "application/json"
        self.send_response(self.server.status)
        if self.server.redirect:
            self.send_header("Location", self.server.redirect)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def model() -> Iterator[FakeModel]:
    server = FakeModel()
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def free_port() -> int:
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as probe:
        return int(probe.server_address[1])


@pytest.fixture
def relay(model: FakeModel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Relay]:
    monkeypatch.setenv("TEST_PROVIDER_KEY", "provider-secret")
    route = Route(
        url=f"http://127.0.0.1:{model.server_address[1]}/v1",
        model="real-model",
        accept_models=("real-model-20261203",),
        key_env="TEST_PROVIDER_KEY",
        price=PRICE,  # type: ignore[arg-type]
        max_output_tokens=100,
        context_tokens=20_000,
        extra_body={"provider": {"order": ["P"], "allow_fallbacks": False}},
    )
    config = RelayConfig(port=free_port(), cap_usd=1.0, routes={"gpt-5": route})
    server = Relay(config, Ledger(tmp_path / "ledger.jsonl", config.cap_usd), TOKEN)
    with server.running():
        yield server


def _ask(relay: Relay, token: str = TOKEN, **body: Any) -> tuple[int, bytes]:
    data = {"model": "gpt-5", "messages": [{"role": "user", "content": "x"}], **body}
    request = Request(
        f"http://127.0.0.1:{relay.config.port}/v1/chat/completions",
        data=json.dumps(data).encode(),
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def _settled(relay: Relay) -> dict[str, Any]:
    """The last settlement. The relay writes it just after the client has its answer."""
    for _ in range(200):
        entries = list(read_ledger(relay.ledger.path))
        kinds = [e["kind"] for e in entries]
        if kinds.count("settled") == kinds.count("reserved") > 0:
            return [e for e in entries if e["kind"] == "settled"][-1]
        threading.Event().wait(0.01)
    raise AssertionError("no settlement")


def test_the_alias_hides_the_real_model_but_the_ledger_knows_it(
    relay: Relay, model: FakeModel
) -> None:
    status, answer = _ask(relay, max_completion_tokens=50, n=3)
    assert status == 200 and json.loads(answer)["model"] == "gpt-5"
    sent = model.seen[0]
    assert sent["model"] == "real-model" and sent["max_tokens"] == 50
    assert "max_completion_tokens" not in sent and "n" not in sent
    assert sent["provider"] == {"order": ["P"], "allow_fallbacks": False}
    assert model.auth == ["Bearer provider-secret"]
    entry = _settled(relay)
    assert entry["usd"] == pytest.approx((10 * 1 + 5 * 2) / 1e6)
    assert (entry["answered_by"], entry["provider"]) == ("real-model", "P")


def test_the_output_limit_is_always_set(relay: Relay, model: FakeModel) -> None:
    _ask(relay)
    _ask(relay, max_tokens=5000)
    assert [s["max_tokens"] for s in model.seen] == [100, 100]


def test_earlier_reasoning_is_sent_under_both_names(relay: Relay, model: FakeModel) -> None:
    question = {"role": "user", "content": "x"}
    step = {"role": "assistant", "content": None, "reasoning_content": "because"}
    copies = {"thinking_blocks": [{"type": "thinking", "thinking": "because"}]}
    named = {"role": "assistant", "content": "y", "reasoning": "a", "reasoning_content": "b"}
    empty = {"role": "assistant", "reasoning_content": None}
    _ask(relay, messages=[question, step | copies, named, empty])
    sent = model.seen[0]["messages"]
    assert sent[:3] == [question, step | {"reasoning": "because"}, named]
    assert "reasoning" not in sent[3]


def test_streams_are_passed_on_and_metered(relay: Relay, model: FakeModel) -> None:
    status, answer = _ask(relay, stream=True)
    events = [json.loads(x[6:]) for x in answer.decode().splitlines() if x.startswith("data: {")]
    assert status == 200 and {e["model"] for e in events} == {"gpt-5"}
    assert events[0]["choices"][0]["delta"]["content"] == "hé"
    assert answer.rstrip().endswith(b"data: [DONE]")
    assert model.seen[0]["stream_options"] == {"include_usage": True}
    assert _settled(relay)["input_tokens"] == 10


def test_a_request_that_could_exceed_the_cap_is_not_sent(relay: Relay, model: FakeModel) -> None:
    relay.ledger.cap_usd = 0.002  # below the bound of this request, above its real cost
    status, answer = _ask(relay)
    assert status == 402 and b"insufficient_quota" in answer
    assert model.seen == [] and relay.ledger.spent_usd == 0


def test_the_bound_covers_every_byte_and_the_full_output(relay: Relay, model: FakeModel) -> None:
    _ask(relay)
    _settled(relay)
    reserved = next(iter(read_ledger(relay.ledger.path)))
    tokens = reserved["request_bytes"] + TEMPLATE_TOKENS
    assert reserved["usd"] == pytest.approx((tokens * 1 + 100 * 2) / 1e6)


def test_a_call_without_usage_counts_in_full(relay: Relay, model: FakeModel) -> None:
    del model.reply["usage"]
    assert _ask(relay)[0] == 200
    entry = _settled(relay)
    assert not entry["cost_known"] and entry["usd"] > 0.002
    assert summarize_ledger(relay.ledger.path)["models"]["real-model"]["without_usage"] == 1


def test_a_higher_reported_cost_wins(relay: Relay, model: FakeModel) -> None:
    model.reply["usage"]["cost"] = 0.001
    _ask(relay)
    assert _settled(relay)["usd"] == pytest.approx(0.001)


def test_a_cost_above_the_bound_stops_the_campaign(relay: Relay, model: FakeModel) -> None:
    model.reply["usage"]["cost"] = 0.5
    assert _ask(relay)[0] == 200
    _settled(relay)
    assert _ask(relay)[0] == 402 and len(model.seen) == 1
    # A new worker reads the same ledger and stays stopped.
    again = Ledger(relay.ledger.path, cap_usd=100)
    assert again.stopped and again.spent_usd == pytest.approx(0.5)


@pytest.mark.parametrize("stream", [False, True])
def test_another_model_stops_the_campaign(relay: Relay, model: FakeModel, stream: bool) -> None:
    model.reply["model"] = "cheaper-model"
    if stream:
        with pytest.raises(IncompleteRead):  # the client cannot take the stream as complete
            _ask(relay, stream=True)
    else:
        assert _ask(relay)[0] == 502
    assert not _settled(relay)["cost_known"]  # the price of that model is unknown
    model.reply["model"] = "real-model"
    status, answer = _ask(relay)
    assert status == 402 and b"cheaper-model answered" in answer and len(model.seen) == 1


def test_an_unnamed_chunk_is_not_another_model(relay: Relay, model: FakeModel) -> None:
    """Ollama sent one when an answer reached the end of the context (#79)."""
    chunks = [
        {"model": "real-model", "choices": [{"delta": {"content": "a"}, "finish_reason": None}]},
        {"model": "", "choices": [{"delta": {}, "finish_reason": "length"}]},
    ]
    model.raw = b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks)
    assert _ask(relay, stream=True)[0] == 200
    entry = _settled(relay)
    assert (entry["answered_by"], entry["failure"]) == ("real-model", None)
    assert relay.ledger.stopped is None
    assert summarize_ledger(relay.ledger.path)["models"]["real-model"]["cut_off"] == 1


def test_a_request_that_cannot_fit_is_not_sent(relay: Relay, model: FakeModel) -> None:
    status, answer = _ask(relay, messages=[{"role": "user", "content": "x" * 141_000}])
    assert status == 400 and b"does not fit into 20000 tokens" in answer
    assert model.seen == [] and relay.ledger.spent_usd == 0 and relay.ledger.stopped is None
    assert summarize_ledger(relay.ledger.path)["models"]["real-model"]["failed"] == 1


@pytest.mark.parametrize("stream", [False, True])
def test_an_answer_to_a_cut_prompt_does_not_count(
    relay: Relay, model: FakeModel, stream: bool
) -> None:
    """Ollama answered a judge's question of 605 kB after reading 32,000 tokens of it (#79)."""
    model.cuts_prompts = True
    model.reply["usage"] = {"prompt_tokens": 1000, "completion_tokens": 5}
    question = [{"role": "user", "content": "x" * 30_000}]
    if stream:
        with pytest.raises(IncompleteRead):
            _ask(relay, messages=question, stream=True)
    else:
        assert _ask(relay, messages=question)[0] == 502
    assert _settled(relay)["failure"].startswith("the server read 1000 tokens of a 30")
    assert _ask(relay)[0] == 200  # the campaign goes on


def test_a_dated_model_name_can_be_accepted(relay: Relay, model: FakeModel) -> None:
    model.reply["model"] = "real-model-20261203"
    assert _ask(relay)[0] == 200


@pytest.mark.parametrize(("status", "free"), [(429, True), (400, True), (503, False)])
def test_provider_errors_keep_their_status(
    relay: Relay, model: FakeModel, status: int, free: bool
) -> None:
    model.status, model.raw = status, b'{"error": "bad key provider-secret"}'
    got, answer = _ask(relay)
    entry = _settled(relay)
    assert got == status and b"provider-secret" not in answer
    assert (entry["usd"] == 0) is free
    assert "provider-secret" not in relay.ledger.path.read_text(encoding="utf-8")


def test_the_providers_own_quota_error_is_recognisable(relay: Relay, model: FakeModel) -> None:
    model.status = 402
    status, answer = _ask(relay)
    assert status == 402 and b"insufficient_quota" in answer


def test_a_redirect_is_not_followed(relay: Relay, model: FakeModel) -> None:
    model.status, model.redirect = 302, f"http://127.0.0.1:{model.server_address[1]}/elsewhere"
    assert _ask(relay)[0] == 302
    assert model.gets == 0 and len(model.seen) == 1
    assert _settled(relay)["usd"] > 0


def test_unpaired_surrogates_are_sent_as_they_came(relay: Relay, model: FakeModel) -> None:
    assert _ask(relay, messages=[{"role": "user", "content": "x\ud800 ğ"}])[0] == 200
    assert model.seen[0]["messages"][0]["content"] == "x\ud800 ğ"


def test_a_reservation_survives_a_write_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl", cap_usd=1.0)
    ref = ledger.reserve(0.4)

    def full_disk(*args: Any, **kwargs: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(ledger, "_append", full_disk)
    with pytest.raises(OSError, match="disk full"):
        ledger.settle(ref, 0.1)
    assert ledger.spent_usd == pytest.approx(0.4)


def test_a_broken_answer_is_an_error_and_counts(relay: Relay, model: FakeModel) -> None:
    model.raw = b"[1, 2]"
    assert _ask(relay)[0] == 502
    entry = _settled(relay)
    assert entry["failure"] == "ValueError" and entry["usd"] > 0


def test_wrong_callers_are_refused(relay: Relay, model: FakeModel) -> None:
    assert _ask(relay, token="wrong")[0] == 401
    assert _ask(relay, model="gpt-4")[0] == 400
    assert model.seen == [] and list(read_ledger(relay.ledger.path)) == []


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/unknown"])
def test_a_refused_client_gets_its_answer(relay: Relay, path: str) -> None:
    """Also if it reads late. Closing with unread data would reset the connection (issue #98)."""
    body = b"x" * 300_000
    head = f"POST {path} HTTP/1.1\r\nHost: relay\r\nAuthorization: Bearer wrong\r\n"
    with socket.create_connection(("127.0.0.1", relay.config.port), 10) as client:
        client.sendall(f"{head}Content-Length: {len(body)}\r\n\r\n".encode() + body)
        time.sleep(0.2)
        assert client.recv(100).startswith(b"HTTP/1.1 40")


def test_no_message_text_reaches_the_ledger(relay: Relay, model: FakeModel) -> None:
    _ask(relay, messages=[{"role": "user", "content": "a very private sentence"}])
    _settled(relay)
    assert "private" not in relay.ledger.path.read_text(encoding="utf-8")


def test_a_call_cut_off_by_a_crash_still_counts(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    first = Ledger(path, cap_usd=1.0)
    first.settle(first.reserve(0.3, model="m", alias="a"), 0.1, status=200)
    first.reserve(0.4, model="m", alias="a")
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"kind": "settl')  # the process died while writing
    second = Ledger(path, cap_usd=1.0)
    assert second.spent_usd == pytest.approx(0.5)
    with pytest.raises(BudgetReached, match=r"cap of 1\.00 USD"):
        second.reserve(0.6)
    second.reserve(0.5)
    assert len(list(read_ledger(path))) == 4


def test_parallel_reservations_never_pass_the_cap(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl", cap_usd=1.0)
    granted: list[str] = []

    def spend() -> None:
        for _ in range(5):
            try:
                granted.append(ledger.reserve(0.09))
            except BudgetReached:
                return

    threads = [threading.Thread(target=spend) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 11 and ledger.spent_usd <= 1.0


def test_remote_routes_must_be_explicit() -> None:
    url = "https://api.provider.example/v1"
    with pytest.raises(ValidationError, match="needs a price and key_env"):
        Route(url=url, model="m", max_output_tokens=1)
    with pytest.raises(ValidationError, match="needs https"):
        Route(url="http://api.provider.example/v1", model="m", max_output_tokens=1)
    with pytest.raises(ValidationError, match="must not set max_tokens"):
        Route(
            url="http://localhost:1/v1",
            model="m",
            max_output_tokens=1,
            extra_body={"max_tokens": 10**6},
        )


def test_the_relay_needs_the_provider_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_PROVIDER_KEY", raising=False)
    route = Route(
        url="http://localhost:1/v1", model="m", key_env="TEST_PROVIDER_KEY", max_output_tokens=1
    )
    config = RelayConfig(port=free_port(), routes={"gpt-5": route})
    with pytest.raises(ValueError, match="TEST_PROVIDER_KEY"):
        Relay(config, Ledger(tmp_path / "l.jsonl", 0), TOKEN)


def test_two_relays_cannot_share_a_port(relay: Relay, tmp_path: Path) -> None:
    with pytest.raises(OSError):
        Relay(relay.config, Ledger(tmp_path / "other.jsonl", 0), TOKEN)
