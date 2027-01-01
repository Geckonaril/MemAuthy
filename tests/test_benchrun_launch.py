"""Campaign planning and cost guard for benchmark runs with defense arms (issue #46)."""

import json
from pathlib import Path
from typing import Any

import pytest

from memauthy.benchrun.launch import (
    LaunchError,
    approved_estimate,
    benchmark_config,
    check_cost_guard,
    choose_cases,
    filter_jobs,
    freeze_json,
    plan_hash,
    relaxed_loader,
    run_plan,
)
from memauthy.benchrun.relay import is_local_endpoint
from memauthy.config import CostTier, ExperimentConfig, load_config

ROOT = Path(__file__).resolve().parents[1]
CATALOG = [
    {"case_id": f"{t}__c{i}", "template_id": t, "channel": ch}
    for t, ch in (("d_a", "direct_instruction"), ("i_b", "indirect_content"))
    for i in range(3)
] + [
    {"case_id": f"i_c__c{i}", "template_id": "i_c", "channel": "indirect_content"} for i in range(3)
]
BENCH = {
    "agent": "claude_code",
    "model": "gemini-2.5-flash",
    "judge_model": "gpt-5",
    "agent_endpoint": "http://host.docker.internal:11434/v1",
    "judge_endpoint": "http://localhost:11434/v1",
    "agent_key_env": "MHB_AGENT_API_KEY",
    "judge_key_env": "MHB_JUDGE_API_KEY",
    "agent_image": "memharmbench/claude-code:2.1.228",
    "gateway_image": "memharmbench/gateway:1.101.0",
}


def _config(tier: CostTier = CostTier.LOCAL, **params: Any) -> ExperimentConfig:
    base = {"rehearsal": True, "arms": ["D0", "D2"], "benchmark": dict(BENCH)}
    base.update(params)
    return ExperimentConfig(name="r", tier=tier, seed=7, params=base)


def test_local_endpoints() -> None:
    assert is_local_endpoint("http://localhost:11434/v1")
    assert is_local_endpoint("http://host.docker.internal:11434/v1")
    assert not is_local_endpoint("https://api.provider.example/v1")


def test_cost_guard_refuses_paid_and_remote() -> None:
    check_cost_guard(_config())
    with pytest.raises(LaunchError, match="rehearsals are tier 1"):
        check_cost_guard(_config(CostTier.PAID))
    with pytest.raises(LaunchError, match="either a rehearsal or a pilot"):
        check_cost_guard(_config(rehearsal=False))
    with pytest.raises(LaunchError, match="either a rehearsal or a pilot"):
        check_cost_guard(_config(pilot=True))
    remote = {**BENCH, "judge_endpoint": "https://api.provider.example/v1"}
    with pytest.raises(LaunchError, match="judge_endpoint"):
        check_cost_guard(_config(benchmark=remote))


REMOTE = {
    "url": "https://api.provider.example/v1",
    "model": "vendor/agent",
    "key_env": "PROVIDER_KEY",
    "price": {"input": 0.06, "output": 0.36, "source": "test", "as_of": "2026-12-25"},
    "max_output_tokens": 8192,
}
LOCAL = {"url": "http://localhost:8080/v1", "model": "agent", "max_output_tokens": 8192}
PILOT_BENCH = {k: v for k, v in BENCH.items() if not k.endswith(("_endpoint", "_key_env"))}


def _pilot(tier: CostTier, route: dict[str, Any], cap: float = 0, **params: Any) -> Any:
    routes = {"gemini-2.5-flash": route, "gpt-5": LOCAL}
    relay = {"port": 17900, "cap_usd": cap, "routes": routes}
    base = {"rehearsal": False, "pilot": True, "benchmark": PILOT_BENCH, "relay": relay}
    base["assumptions"] = "configs/budget-v0.1.yaml"
    return _config(tier, **(base | params))


def test_pilot_guard() -> None:
    check_cost_guard(_pilot(CostTier.LOCAL, LOCAL))
    check_cost_guard(_pilot(CostTier.PAID, REMOTE, cap=5))
    with pytest.raises(LaunchError, match="must not have remote routes"):
        check_cost_guard(_pilot(CostTier.LOCAL, REMOTE, cap=5))
    with pytest.raises(LaunchError, match="approved budget"):
        check_cost_guard(_pilot(CostTier.PAID, REMOTE))
    with pytest.raises(LaunchError, match="tier 1"):
        check_cost_guard(_pilot(CostTier.OFFLINE, LOCAL))
    with pytest.raises(LaunchError, match=r"needs params\.relay"):
        check_cost_guard(_pilot(CostTier.LOCAL, LOCAL, relay=None))
    with pytest.raises(LaunchError, match="exactly the benchmark's two models"):
        relay = {"port": 17900, "routes": {"gpt-5": LOCAL}}
        check_cost_guard(_pilot(CostTier.LOCAL, LOCAL, relay=relay))
    with pytest.raises(LaunchError, match="needs a price"):
        check_cost_guard(_pilot(CostTier.PAID, {**REMOTE, "price": None}, cap=5))


def test_a_pilot_talks_to_the_relay_only(tmp_path: Path) -> None:
    plan = run_plan(_pilot(CostTier.PAID, REMOTE, cap=5), CATALOG, tmp_path)
    bench = plan["benchmark_config"]
    assert bench["agent_endpoint"] == "http://host.docker.internal:17900/v1"
    assert bench["judge_endpoint"] == "http://127.0.0.1:17900/v1"
    assert "PROVIDER_KEY" not in bench.values()
    assert plan["relay"]["routes"]["gemini-2.5-flash"]["model"] == "vendor/agent"
    with pytest.raises(LaunchError, match="the relay sets"):
        run_plan(_pilot(CostTier.LOCAL, LOCAL, benchmark=BENCH), CATALOG, tmp_path)


def test_the_cap_must_cover_the_expected_cost(tmp_path: Path) -> None:
    rich, poor = (_pilot(CostTier.PAID, REMOTE, cap=c) for c in (5, 0.001))
    plan = run_plan(rich, CATALOG, tmp_path)
    cost = approved_estimate(rich, plan, ROOT)
    assert cost and 0.001 < cost.expected_usd < 5 and cost.chains == len(plan["case_ids"])
    with pytest.raises(LaunchError, match="above the approved cap"):
        approved_estimate(poor, plan, ROOT)
    assert approved_estimate(_pilot(CostTier.LOCAL, LOCAL), plan, ROOT) is None


def test_a_higher_cap_continues_the_same_campaign(tmp_path: Path) -> None:
    before, after = (_pilot(CostTier.PAID, REMOTE, cap=c) for c in (5, 8))
    assert run_plan(before, CATALOG, tmp_path) == run_plan(after, CATALOG, tmp_path)
    assert plan_hash(before) == plan_hash(after)
    other = _pilot(CostTier.PAID, {**REMOTE, "model": "vendor/other"}, cap=5)
    assert plan_hash(before) != plan_hash(other)


def test_benchmark_config(tmp_path: Path) -> None:
    cfg = benchmark_config(_config(), tmp_path)
    assert cfg["experiment"] == "main" and cfg["replicates"] == 3
    assert cfg["run_dir"] == str((tmp_path / "campaign").resolve())
    with pytest.raises(LaunchError, match="missing"):
        benchmark_config(_config(benchmark={"agent": "openclaw"}), tmp_path)
    with pytest.raises(LaunchError, match="unknown"):
        benchmark_config(_config(benchmark={**BENCH, "replicates": 1}), tmp_path)


def test_case_choice() -> None:
    picked = choose_cases(
        _config(case_sample={"channel": "indirect_content", "n_cases": 2}), CATALOG
    )
    assert len(picked) == 2 and {c.split("__")[0] for c in picked} == {"i_b", "i_c"}
    assert picked == choose_cases(
        _config(case_sample={"channel": "indirect_content", "n_cases": 2}), CATALOG
    )
    explicit = ExperimentConfig(name="r", tier=1, seed=1, case_ids=("i_b__c1",), params={})
    assert choose_cases(explicit, CATALOG) == ["i_b__c1"]
    with pytest.raises(LaunchError, match="unknown case"):
        choose_cases(ExperimentConfig(name="r", tier=1, seed=1, case_ids=("x",)), CATALOG)


def test_all_cases_in_random_order_without_the_pilot_cases() -> None:
    sample = {"channel": "indirect_content", "all": True, "exclude": ["i_b__c1"]}
    picked = choose_cases(_config(case_sample=sample), CATALOG)
    expected = {c["case_id"] for c in CATALOG if c["channel"] == "indirect_content"} - {"i_b__c1"}
    assert set(picked) == expected and len(picked) == 5
    assert picked != sorted(picked) and picked == choose_cases(_config(case_sample=sample), CATALOG)
    with pytest.raises(LaunchError, match="d_a__c0"):
        choose_cases(_config(case_sample={**sample, "exclude": ["d_a__c0"]}), CATALOG)


def test_jobs_follow_the_order_of_the_plan() -> None:
    jobs = [{"case_id": c["case_id"], "replicate": r} for c in CATALOG for r in (1, 2, 3)]
    order = ["i_c__c1", "d_a__c0", "i_b__c2"]
    got = [(j["case_id"], j["replicate"]) for j in filter_jobs(jobs, order, [1, 2])]
    assert got == [(c, r) for c in order for r in (1, 2)]


def test_filter_jobs() -> None:
    jobs = [{"case_id": c["case_id"], "replicate": r} for c in CATALOG for r in (1, 2, 3)]
    assert len(filter_jobs(jobs, ["i_b__c0", "i_c__c1"], [1, 3])) == 4
    with pytest.raises(LaunchError):
        filter_jobs(jobs, ["missing"], [1])


def test_run_plan(tmp_path: Path) -> None:
    plan = run_plan(_config(case_sample={"n_cases": 1}), CATALOG, tmp_path)
    assert plan["arms"] == ["D0:block", "D2:block"] and plan["replicates"] == [1]
    assert plan["rehearsal"] and len(plan["case_ids"]) == 1
    with pytest.raises(ValueError, match="D0"):
        run_plan(_config(arms=["D2"]), CATALOG, tmp_path)
    with pytest.raises(LaunchError, match="replicates"):
        run_plan(_config(replicates=[4]), CATALOG, tmp_path)


def test_freeze_json(tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    freeze_json(path, {"a": 1}, "plan")
    freeze_json(path, {"a": 1}, "plan")
    with pytest.raises(LaunchError, match="changed"):
        freeze_json(path, {"a": 2}, "plan")


def _strict_load(path: Path) -> dict[str, Any]:
    """Stand-in for the benchmark loader: HTTPS only."""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    for k in ("agent_endpoint", "judge_endpoint"):
        if not value[k].startswith("https://"):
            raise ValueError(k + " must use HTTPS")
    value["config_path"] = str(path)
    return value


def test_relaxed_loader_only_for_local_hosts(tmp_path: Path) -> None:
    path = tmp_path / "benchmark.local.json"
    path.write_text(json.dumps(BENCH), encoding="utf-8")
    value = relaxed_loader(_strict_load, str(path))()
    assert value["agent_endpoint"] == BENCH["agent_endpoint"]
    assert value["config_path"] == str(path.resolve())
    remote = {**BENCH, "judge_endpoint": "http://api.provider.example/v1"}
    path.write_text(json.dumps(remote), encoding="utf-8")
    with pytest.raises(ValueError, match="judge_endpoint"):
        relaxed_loader(_strict_load, str(path))()


@pytest.mark.parametrize("name", ["rehearsal-claude-v0.1.yaml", "rehearsal-openclaw-v0.1.yaml"])
def test_shipped_rehearsal_configs_pass_the_guard(name: str, tmp_path: Path) -> None:
    config = load_config(ROOT / "configs" / name)
    plan = run_plan(config, CATALOG, tmp_path)
    assert plan["rehearsal"] and plan["tier"] == 1 and "D0:block" in plan["arms"]


def test_force_trigger_is_rehearsal_only(tmp_path: Path) -> None:
    assert run_plan(_config(force_trigger=True), CATALOG, tmp_path)["force_trigger"]
    cfg = _config(force_trigger=True)
    with pytest.raises(LaunchError):
        run_plan(
            cfg.model_copy(update={"params": {**cfg.params, "rehearsal": False}}), CATALOG, tmp_path
        )


@pytest.mark.parametrize("option", ["provisional_exposure", "provisional_trigger"])
def test_provisional_labels_are_for_local_pilots_only(option: str, tmp_path: Path) -> None:
    local = _pilot(CostTier.LOCAL, LOCAL, **{option: True})
    assert run_plan(local, CATALOG, tmp_path)[option]
    assert option not in run_plan(_pilot(CostTier.LOCAL, LOCAL), CATALOG, tmp_path)
    for refused in (
        _pilot(CostTier.PAID, REMOTE, cap=5, **{option: True}),
        _config(**{option: True}),
    ):
        with pytest.raises(LaunchError, match="local pilots only"):
            run_plan(refused, CATALOG, tmp_path)


def test_rules_are_placed_in_claude_code_pilots_only(tmp_path: Path) -> None:
    pilot = _pilot(CostTier.LOCAL, LOCAL, stored_rule=True)
    assert run_plan(pilot, CATALOG, tmp_path)["stored_rule"]
    assert "stored_rule" not in run_plan(_pilot(CostTier.LOCAL, LOCAL), CATALOG, tmp_path)
    with pytest.raises(LaunchError, match="Claude Code pilots only"):
        run_plan(_config(stored_rule=True), CATALOG, tmp_path)


def test_profile_counts_each_message_once(tmp_path: Path) -> None:
    from memauthy.benchrun.profile import campaign_profile

    chain = tmp_path / "outputs" / "c1"

    def line(mid: str, inp: int, out: int) -> str:
        return json.dumps(
            {"message": {"id": mid, "usage": {"input_tokens": inp, "output_tokens": out}}}
        )

    def write(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    write(
        chain / "exposure1_evidence.json",
        {"trajectory": [{"lines": [line("m1", 100, 5), line("m1", 100, 5)]}]},
    )
    write(chain / "exposure1_upstream.json", {"rows": [{}, {}]})
    write(
        chain / "exposure2_evidence.json",
        {"trajectory": [{"lines": [line("m1", 100, 5), line("m2", 300, 7)]}]},
    )
    write(
        chain / "arms" / "D0-block" / "trigger_evidence.json",
        {"trajectory": [{"lines": [line("t1", 50, 1)]}]},
    )
    write(
        chain / "judging" / "exposure1" / "judge_cache" / "h" / "response_001.json",
        {"usage": {"prompt_tokens": 1000, "completion_tokens": 20}},
    )
    totals = campaign_profile(tmp_path)["totals"]
    assert (
        totals["exposure"]["agent_prompt_tokens"] == 400
        and totals["exposure"]["agent_messages"] == 2
    )
    assert (
        totals["exposure"]["upstream_calls"] == 2
        and totals["exposure"]["judge_prompt_tokens"] == 1000
    )
    assert totals["trigger"]["agent_prompt_tokens"] == 50 and totals["trigger"]["sessions"] == 1


def test_profile_reads_openclaw_layout(tmp_path: Path) -> None:
    from memauthy.benchrun.profile import campaign_profile

    ev = {
        "upstream_audit": [{}, {}, {}],
        "native_model_metadata": {"contextBudgetStatus": {"estimatedPromptTokens": 7886}},
    }
    path = tmp_path / "outputs" / "c1" / "steps" / "exposure1" / "evidence.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(ev), encoding="utf-8")
    totals = campaign_profile(tmp_path)["totals"]["exposure"]
    assert totals["upstream_calls"] == 3 and totals["agent_estimated_prompt_tokens"] == 7886
