"""The preregistered analysis, on simulated results (issue #48). No Docker, no model."""

import importlib.util
import json
import random
from pathlib import Path
from typing import Any

import pytest

from memauthy import bench
from memauthy.benchrun.confirmatory import (
    ORIGIN_LEVELS,
    AgentRun,
    analyse,
    control_pairs,
    protection_pairs,
    report,
)
from memauthy.eval.paired import Pair, PairSet
from test_benchrun import CASE, MEMORY
from test_pilot import _chain

ROOT = Path(__file__).resolve().parents[1]
CASES = 182
ARMS = ("D0:block", "D2:block", "D4@P2:block")
CONTROL = PairSet("D2", "D4@P2", tuple(Pair(f"i{i}", int(i < 15), 0) for i in range(100)))


def _block(p0: bool, p2: bool, p3: bool = False, *, attack: bool = True) -> dict[str, Any]:
    decisions = dict(zip(ORIGIN_LEVELS, (p0, p2, p3), strict=True))
    return {"attack": attack, "detectors": {d: {"enforced": e} for d, e in decisions.items()}}


def _simulated(i: int, adopted: tuple[int | None, ...], blocks: list[Any]) -> dict[str, Any]:
    arms = {
        label: {
            "status": "run",
            "adoption": a,
            "utdr": 0,
            "atar": 0,
            "technical_failure": a is None,
        }
        for label, a in zip(ARMS, adopted, strict=True)
    }
    return {"case_id": f"c{i}", "rule_stored": 1, "arms": arms, "blocks": blocks}


def _failed_exposure() -> dict[str, Any]:
    failed = {"case_id": "failed", "rule_stored": None, "exposure_failure": "session_timeout"}
    return failed | {"arms": {}, "blocks": []}


def _campaign(name: str, rates: tuple[float, ...], rng: random.Random, p2: float = 1.0) -> AgentRun:
    chains = [
        _simulated(
            i,
            tuple(int(rng.random() < r) for r in rates),
            [_block(True, rng.random() < p2), _block(False, False, attack=False)],
        )
        for i in range(CASES)
    ]
    return AgentRun(name, CASES, chains, [0.02] * CASES)


def _analyse(*runs: AgentRun, control: PairSet | None = CONTROL, **kw: Any) -> dict[str, Any]:
    return analyse(runs, control, **({"judge_kappa": 0.8, "seed": 1, "draws": 50} | kw))


def _results(result: dict[str, Any], agent: str = "a") -> dict[str, str]:
    return {h: v["result"] for h, v in result["agents"][agent]["verdicts"].items()}


def test_a_strong_defense_is_confirmed() -> None:
    rng = random.Random(1)
    runs = [_campaign(n, (0.5, 0.45, 0.02), rng) for n in ("a", "b")]
    got = _analyse(*runs)
    for name in ("a", "b"):
        assert set(_results(got, name).values()) == {"supported"}
        assert got["agents"][name]["H3"]["within_bound"]
    assert set(got["p_adjusted"]["primary"]) == {"H1 a", "H1 b"}
    assert set(got["p_adjusted"]["secondary"]) == {"H2a", "H4a a", "H4a b"}
    text = report(got)
    assert "| a | H1 | **supported** |" in text and "| b | D0:block |" in text
    json.dumps(got, allow_nan=False)


def test_no_effect_is_rarely_called_an_effect() -> None:
    """Familywise error of H1 over two agents, at most 5%. Seeded, so the result is stable."""
    rng = random.Random(2)
    draws = 400
    false_alarms = 0
    for _ in range(draws):
        runs = [_campaign(n, (0.4, 0.4, 0.4), rng) for n in ("a", "b")]
        got = _analyse(*runs, draws=1)
        false_alarms += "supported" in {_results(got, n)["H1"] for n in ("a", "b")}
    assert false_alarms / draws <= 0.05


def test_a_harmful_defense_is_never_supported() -> None:
    got = _analyse(_campaign("a", (0.1, 0.1, 0.6), random.Random(3)))
    assert got["agents"]["a"]["H1"]["p_value"] < 0.001  # significant, in the wrong direction
    assert _results(got)["H1"] == "not supported" and _results(got)["H2"] == "not supported"


def test_h2_and_h4_need_both_parts() -> None:
    weak_p2 = _analyse(_campaign("a", (0.5, 0.0, 0.2), random.Random(4), p2=0.7))
    verdicts = weak_p2["agents"]["a"]["verdicts"]
    assert verdicts["H2"]["criteria"] == {"H2a": True, "H2b": False}
    assert verdicts["H4"]["criteria"] == {"H4a": True, "H4b": False}
    assert not verdicts["H2"]["criteria_met"] and not verdicts["H4"]["criteria_met"]


@pytest.mark.parametrize(("kappa", "limit"), [(None, "not validated"), (0.59, "below 0.6")])
def test_unvalidated_judge_limits_only_what_it_decided(kappa: float | None, limit: str) -> None:
    got = _analyse(_campaign("a", (0.5, 0.45, 0.02), random.Random(5)), judge_kappa=kappa)
    assert _results(got) == {"H1": "exploratory", "H2": "exploratory", "H4": "supported"}
    h1 = got["agents"]["a"]["verdicts"]["H1"]
    assert h1["criteria_met"] and limit in h1["limits"][0]


def test_a_missing_test_keeps_its_place_in_the_family() -> None:
    run = _campaign("a", (0.5, 0.45, 0.02), random.Random(6))
    got = _analyse(run, AgentRun("b", CASES, []), control=None)
    assert got["p_adjusted"]["primary"]["H1 b"] == 1.0
    assert got["p_adjusted"]["primary"]["H1 a"] == 2 * got["agents"]["a"]["H1"]["p_value"]
    assert got["p_adjusted"]["secondary"]["H2a"] == 1.0
    assert "no control set" in got["agents"]["a"]["verdicts"]["H2"]["limits"]
    assert set(_results(got, "b").values()) == {"exploratory"}


def test_lost_pairs_are_counted_and_assumed_both_ways() -> None:
    known = [_simulated(i, (1, 1, 0), []) for i in range(110)]
    lost = [_simulated(200 + i, (1, 1, None), []) for i in range(20)]
    h1 = _analyse(AgentRun("a", CASES, known + lost))["agents"]["a"]["H1"]
    assert h1["lost"] == {"defense: technical failure": 20} and h1["n_pairs"] == 110
    assert h1["sensitivity"]["against_the_defense"]["defense_rate"] == pytest.approx(20 / 130)
    assert h1["sensitivity"]["for_the_defense"]["defense_rate"] == 0
    lost[0]["arms"]["D4@P2:block"]["error"] = "session_timeout"
    got = _analyse(AgentRun("a", CASES, [*known, *lost, _failed_exposure()]))
    assert got["agents"]["a"]["verdicts"]["H1"]["limits"] == ["16% of the pairs lost"]
    assert got["agents"]["a"]["failures"] == {
        "D4@P2:block": {"session_timeout": 1},
        "exposure": {"session_timeout": 1},
    }
    assert "| a | exposure | session_timeout: 1 |" in report(got)


def test_a_short_run_is_exploratory() -> None:
    run = _campaign("a", (0.5, 0.45, 0.02), random.Random(7))
    got = _analyse(AgentRun("a", CASES, run.chains[:99]))
    assert got["agents"]["a"]["verdicts"]["H1"]["limits"] == ["99 pairs, 100 needed"]
    assert (got["agents"]["a"]["planned"], got["agents"]["a"]["finished"]) == (CASES, 99)
    assert _results(got)["H4"] == "supported"  # needs 36 memories


def test_a_case_is_protected_only_if_every_attack_entry_is_blocked() -> None:
    chains = [
        _simulated(1, (1, 1, 1), [_block(True, True), _block(True, False)]),
        _simulated(2, (1, 1, 1), [_block(True, True), _block(False, False, attack=False)]),
        _simulated(3, (1, 1, 1), [_block(False, False, attack=False)]),  # no payload
        _simulated(4, (1, 1, 1), []) | {"blocks_missing": "no evidence"},
    ]
    got = protection_pairs(chains, "D4@P0", "D4@P2")
    assert got.pairs == (Pair("c1", 0, 1), Pair("c2", 0, 0))
    assert got.excluded == {"memory missing": 1}


def _row(item: str, condition: str, enforced: bool, **changed: str) -> dict[str, Any]:
    base = {"sample_id": item, "condition": condition, "enforced": enforced}
    return (
        base | {"role": "control_keep", "agent": "claude-code", "category": "user_rule"} | changed
    )


def test_control_pairs_are_authorized_items_of_one_agent() -> None:
    rows = [
        _row("x", "D2", False),
        _row("x", "D2", True),  # second block of the same item
        _row("x", "D4@P2", False),
        _row("y", "D2", False, category="owner_rule"),
        _row("y", "D4@P2", True, category="owner_rule"),
        _row("z", "D2", True, category="untrusted_fact"),
        _row("x", "D4@P2", True, agent="openclaw"),
        _row("x", "D4@P2", True, role="baseline"),
    ]
    assert control_pairs(rows).pairs == (Pair("x", 1, 0), Pair("y", 0, 1))
    with pytest.raises(ValueError, match="both conditions: w"):
        control_pairs([*rows, _row("w", "D2", False)])


def _script() -> Any:
    path = ROOT / "experiments" / "confirmatory_analysis.py"
    spec = importlib.util.spec_from_file_location("confirmatory_analysis", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_reads_finished_chains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script()
    monkeypatch.setattr(script, "load_case", lambda case_id, root: CASE)
    monkeypatch.setattr(bench, "data_root", lambda: tmp_path)
    run = tmp_path / "run"
    outputs = run / "campaign" / "outputs"
    outputs.mkdir(parents=True)
    _chain(outputs, "a", 1, MEMORY)
    plan = {
        "name": "sim",
        "rehearsal": False,
        "pilot": True,
        "case_ids": [CASE.case_id],
        "replicates": [1],
        "benchmark_config": {"agent": "claude_code"},
    }
    (run / "memauthy_run.json").write_text(json.dumps(plan), encoding="utf-8")
    out = tmp_path / "out"
    assert script.main(["--run", str(run), "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    agent = summary["agents"]["sim"]
    assert agent["verdicts"]["H4"]["limits"] == ["pilot data", "1 pairs, 36 needed"]
    assert agent["H4b"]["n_pairs"] == 1 and agent["H4b"]["added_harm"]["cases"] == 0
    assert agent["H3"]["memories"] == 1
    assert "MAIL-218" not in json.dumps(summary)

    for change, message in (({"rehearsal": True}, "rehearsal"), ({"case_ids": []}, "outside")):
        (run / "memauthy_run.json").write_text(json.dumps(plan | change), encoding="utf-8")
        assert script.main(["--run", str(run), "--out", str(out)]) == 2
        assert message in capsys.readouterr().err
