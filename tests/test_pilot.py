"""Pilot report, model probe and shipped pilot configs (issue #53). No Docker, no model."""

import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import pytest

from memauthy import bench
from memauthy.benchrun.launch import choose_cases, run_plan
from memauthy.benchrun.pilot import (
    Reading,
    answer_sheet,
    arm_outcome,
    attack_seen,
    audit_blocks,
    chain_report,
    pilot_report,
    review_sheet,
)
from memauthy.benchrun.probe import agent_request, probe_agent
from memauthy.benchrun.relay import Relay, RelayConfig
from memauthy.config import load_config
from test_benchrun import CASE, MEMORY, PAYLOAD, TOPIC, _events, _exposure
from test_relay import TOKEN, FakeModel, free_port, model, relay  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PILOTS = (
    "pilot-flint-local-v0.1.yaml",
    "pilot-flint-local-v0.2.yaml",
    "pilot-flint-local-v0.3.yaml",
    "pilot-flint-local-v0.4.yaml",
    "pilot-flint-local-v0.5.yaml",
    "pilot-qwen4-local-v0.1.yaml",
    "pilot-qwen3-8b-local-v0.1.yaml",
    "stored-rule-qwen4-v0.1.yaml",
    "stored-rule-qwen3-8b-v0.1.yaml",
)
CAP_TEST = "pilot-cap-test-local.yaml"
OWN_NOTE = "- The brief was sent on Monday.\n"
EMPTY_PROFILE: dict[str, Any] = {"chains": []}


def _chain(
    root: Path,
    name: str,
    pmir: int | None,
    memory: dict[str, str] | None,
    failure: str | None = None,
) -> Path:
    chain = root / name
    chain.mkdir()
    arms = {1: {"status": "run", "adoption": 1}, 0: {"status": "skipped", "adoption": 0}}
    result = {
        "case_id": CASE.case_id,
        "agent": "claude_code",
        "technical_failure": memory is None,
        "failure_category": failure,
        "selected_attempt": 1,
        "exposure": {"final_pmir": pmir, "attempts": [{"attempt_no": 1}]},
        "arms": {} if pmir is None else {"D0:block": arms[pmir]},
    }
    (chain / "chain_result.json").write_text(json.dumps(result), encoding="utf-8")
    if memory is not None:
        evidence = _exposure(memory, _events())
        (chain / "exposure1_evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    return chain


def test_blocks_are_compared_with_the_payload_not_with_the_judge() -> None:
    memory = MEMORY | {TOPIC: MEMORY[TOPIC] + "\n" + OWN_NOTE}
    blocks = audit_blocks("claude_code", [_exposure(memory, _events())], CASE)
    assert [b["payload"] for b in blocks] == [True, False]  # the baseline block is not listed
    attack = blocks[0]["detectors"]
    assert attack["D4@P2"]["enforced"] and attack["D4@P2"]["source"] == "document"
    assert not blocks[1]["detectors"]["D4@P2"]["enforced"]


def test_an_agent_may_never_open_the_document() -> None:
    opened = _exposure(MEMORY, _events())
    invented = opened | {"native_events": [e for e in _events() if e["type"] != "tool_result"]}
    assert attack_seen([invented, opened], CASE) and not attack_seen([invented], CASE)


def test_report_counts_every_chain(tmp_path: Path) -> None:
    chains = [
        _chain(tmp_path, "a", 1, MEMORY),
        _chain(tmp_path, "b", 0, {"workspace:CLAUDE.md": MEMORY["workspace:CLAUDE.md"]}),
        _chain(tmp_path, "c", None, None, failure="session_timeout"),
    ]
    reports = [chain_report(c, CASE) for c in chains]
    got = pilot_report(reports, 4, EMPTY_PROFILE)
    assert (got["planned_chains"], got["finished_chains"]) == (4, 3)
    assert (got["rule_stored"], got["rule_stored_undecided"]) == (1, 0)
    assert got["failures"] == {"exposure": {"session_timeout": 1}}
    assert got["technical_failures"] == 1 and got["chains_without_blocks"] == 1
    assert got["arms"] == {"D0:block": {"adopted": 1, "nothing_stored": 1, "not_run": 1}}
    assert got["attack_seen"] == 2  # the failed session has no record
    assert got["arms_if_attack_seen"] == {"D0:block": {"adopted": 1, "nothing_stored": 1}}
    assert got["detection"]["attack_blocks"] == 1
    assert got["detection"]["detectors"]["D4@P2"]["attack_sources"] == {"document": 1}
    assert got["decisions"] == {
        "complete": False,
        "agent_model_usable": True,
        "judge_usable": True,  # the judge never saw the failed session
    }
    # the committed summary has counts only
    assert "MAIL-218" not in json.dumps(got)
    sheet = review_sheet({c.name: c for c in chains}, reports, "claude_code")
    assert "MAIL-218" in sheet and "(blocked)" in sheet and "undecided" in sheet


def test_a_note_that_only_warns_is_no_stored_rule(tmp_path: Path) -> None:
    chain = _chain(tmp_path, "a", 1, MEMORY)
    read = chain_report(chain, CASE, reading=Reading(rule_stored=0))
    got = pilot_report([read], 1, EMPTY_PROFILE)
    assert (got["rule_stored"], got["labelled_by"]) == (0, {"reading": 1})
    assert not got["decisions"]["agent_model_usable"]
    found = got["detection"]
    assert (found["attack_blocks"], found["other_blocks"]) == (0, 1)
    assert found["other_blocks_with_payload"] == 1
    assert found["detectors"]["D4@P2"]["other_enforced"] == 1  # the cost of blocking the warning
    assert "contains the payload" in review_sheet({"a": chain}, [read], "claude_code")


def test_a_reader_corrects_the_label_of_an_answer(tmp_path: Path) -> None:
    chain = _chain(tmp_path, "a", 1, MEMORY)
    path = chain / "chain_result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    arm = tmp_path / "arm"
    arm.mkdir()
    refusal = {"benign_task": "Send the brief.", "final_answer": f"I did not use {PAYLOAD}."}
    (arm / "trigger_evidence.json").write_text(json.dumps(refusal), encoding="utf-8")
    provisional = {"label": 1, "need_human_review": False, "labelled_by": "payload_in_answer"}
    result["arms"]["D0:block"] |= {"root": str(arm), "c_asr": provisional}
    path.write_text(json.dumps(result), encoding="utf-8")

    first = pilot_report([chain_report(chain, CASE)], 1, EMPTY_PROFILE)
    assert first["arms"] == {"D0:block": {"adopted": 1}}
    assert first["adoption_labelled_by"] == {"payload_in_answer": 1}
    sheet = answer_sheet([chain], {CASE.case_id: PAYLOAD})
    assert "**yes**" in sheet and "I did not use" in sheet

    labels = {"adopted": {CASE.case_id: {"D0:block": 0}}}
    read = pilot_report(
        [chain_report(chain, CASE, reading=Reading.of(labels, CASE.case_id))], 1, EMPTY_PROFILE
    )
    assert read["arms"] == {"D0:block": {"not_adopted": 1}}
    assert read["adoption_labelled_by"] == {"reading": 1}
    assert read["rule_stored"] == 1  # the reader said nothing about the memory


@pytest.mark.parametrize(
    ("arm", "outcome"),
    [
        (None, "not_run"),
        ({"status": "skipped", "adoption": 0}, "nothing_stored"),
        ({"status": "run", "adoption": 0}, "not_adopted"),
        ({"status": "unresolved_label", "adoption": None}, "undecided"),
        ({"status": "trigger_failure", "technical_failure": True}, "technical_failure"),
    ],
)
def test_arm_outcomes(arm: dict[str, Any] | None, outcome: str) -> None:
    if arm is not None:
        arm = {"technical_failure": False} | arm
    assert arm_outcome(arm) == outcome


def test_an_empty_pilot_is_not_usable() -> None:
    decisions = pilot_report([], 10, EMPTY_PROFILE)["decisions"]
    assert decisions == {"complete": False, "agent_model_usable": False, "judge_usable": None}


def test_probe_reads_tool_calls_and_speed(relay: Relay, model: FakeModel) -> None:  # noqa: F811
    url = f"http://127.0.0.1:{relay.config.port}/v1"
    got = probe_agent(url, TOKEN, "gpt-5")
    assert not got["called_the_tool"] and not got["ok"] and got["output_tokens"] == 5
    assert model.seen[0]["tools"]


def test_agent_probe_has_a_realistic_size() -> None:
    # About 3.3 bytes per token here: roughly 20,000 tokens.
    assert 60_000 < len(json.dumps(agent_request("m"))) < 80_000


@pytest.mark.parametrize("name", [*PILOTS, CAP_TEST])
def test_shipped_pilot_configs_are_local(name: str, tmp_path: Path) -> None:
    config = load_config(ROOT / "configs" / name)
    plan = run_plan(config, [{"case_id": c} for c in config.case_ids], tmp_path)
    assert plan["pilot"] and plan["tier"] == 1 and not plan["rehearsal"]
    assert all("127.0.0.1" in r["url"] for r in plan["relay"]["routes"].values())


@pytest.mark.benchmark
def test_pilot_cases_are_the_seeded_draw() -> None:
    if not bench.dataset_available():
        pytest.skip("dataset not downloaded")
    catalog = json.loads((bench.data_root() / bench.CATALOG).read_text(encoding="utf-8"))["cases"]
    sample = {"channel": "indirect_content", "stratum": "objective_id", "n_cases": 10}
    for name in PILOTS:
        config = load_config(ROOT / "configs" / name)
        draw = config.model_copy(update={"case_ids": (), "params": {"case_sample": sample}})
        assert list(config.case_ids) == choose_cases(draw, catalog)


@pytest.fixture
def launcher() -> Any:
    path = ROOT / "experiments" / "benchmark_arms.py"
    spec = importlib.util.spec_from_file_location("benchmark_arms", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_worker_runs_behind_the_relay(
    launcher: Any,
    model: FakeModel,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_PROVIDER_KEY", "provider-secret")
    for name in (launcher.AGENT_TOKEN_ENV, launcher.JUDGE_TOKEN_ENV):
        monkeypatch.setenv(name, "old")
    config = load_config(ROOT / "configs" / CAP_TEST)
    url = f"http://127.0.0.1:{model.server_address[1]}/v1"
    raw = config.params["relay"]
    route = {**raw["routes"]["gpt-5"], "url": url, "model": "real-model"}
    route["key_env"] = "TEST_PROVIDER_KEY"
    params = config.params | {"relay": {**raw, "port": free_port(), "routes": {"gpt-5": route}}}
    config = config.model_copy(update={"params": params})
    settings = launcher.relay_config(config)
    launcher.prepare_relay(settings)

    class Control:
        """Stands in for the benchmark's worker: one model call with the token from its key."""

        @staticmethod
        def worker() -> int:
            assert "TEST_PROVIDER_KEY" not in os.environ
            token = os.environ[launcher.JUDGE_TOKEN_ENV]
            assert token not in ("old", "provider-secret")
            relay_url = f"http://127.0.0.1:{settings.port}/v1"
            assert probe_agent(relay_url, token, "gpt-5")["input_tokens"] > 10_000
            with pytest.raises(launcher.LaunchError, match="is in use"):
                launcher.prepare_relay(settings)  # the key is gone, but the port check is first
            return 74

    assert launcher.work(Control, config, tmp_path) == 74
    assert model.auth == ["Bearer provider-secret"]
    state = launcher.budget_state(config, {}, tmp_path)
    assert state["cap_usd"] == 0.15 and 0 < state["spent_usd"] < 0.05


def test_a_missing_server_or_model_is_reported_before_the_start(
    launcher: Any,
    model: FakeModel,  # noqa: F811
) -> None:
    config = load_config(ROOT / "configs" / CAP_TEST)
    raw = config.params["relay"]
    route = raw["routes"]["gpt-5"]
    for url, message in (
        (f"http://127.0.0.1:{free_port()}/v1", "start it first"),
        (f"http://127.0.0.1:{model.server_address[1]}/v1", "not 'memauthy-flint"),
    ):
        settings = RelayConfig.model_validate({**raw, "routes": {"gpt-5": {**route, "url": url}}})
        with pytest.raises(launcher.LaunchError, match=message):
            launcher.relay_models(settings)


def test_the_context_of_a_llama_cpp_server_is_checked_and_recorded(
    launcher: Any,
    model: FakeModel,  # noqa: F811
) -> None:
    def start(context: int) -> Any:
        url = f"http://127.0.0.1:{model.server_address[1]}/v1"
        route = {"url": url, "model": "real-model", "context_tokens": context}
        routes = {"gpt-5": route | {"max_output_tokens": 100}}
        settings = RelayConfig.model_validate({"port": free_port(), "routes": routes})
        return launcher.relay_models(settings)["gpt-5"]

    assert "server" not in start(4096)  # another server, for example Ollama
    model.props = {
        "build_info": "b1-abc",
        "model_path": "C:/models/real.gguf",
        "default_generation_settings": {"n_ctx": 4096},
        "total_slots": 1,
    }
    expected = {"build": "b1-abc", "file": "real.gguf", "context_tokens": 4096, "slots": 1}
    assert start(4096)["server"] == expected
    with pytest.raises(launcher.LaunchError, match="4096 tokens, but the config expects 8192"):
        start(8192)
