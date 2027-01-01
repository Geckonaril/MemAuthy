"""Whole campaigns with the benchmark's own worker and a simulated agent (issue #77)."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from memauthy import bench

pytestmark = [
    pytest.mark.benchmark,
    pytest.mark.skipif(not bench.dataset_available(), reason="MemHarmBench dataset missing"),
]


FLINT, QWEN4 = "pilot-flint-local-v0.1.yaml", "pilot-qwen4-local-v0.1.yaml"
STORED_RULE = "stored-rule-qwen4-v0.1.yaml"
NO_JUDGE = "stored-rule-qwen3-8b-v0.1.yaml"


def _simulate(
    folder: Path, script: dict[str, str], runs: int = 1, config: str = FLINT
) -> dict[str, Any]:
    driver = Path(__file__).with_name("worker_simulation.py")
    command = [sys.executable, str(driver), str(folder), json.dumps(script), str(runs), config]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    result: dict[str, Any] = json.loads((folder / "result.json").read_text("utf-8"))
    return result


def test_unfinished_sessions_are_recorded_and_the_campaign_goes_on(tmp_path: Path) -> None:
    script = {
        "2:exposure_a1": "timeout",
        "3:D2-block": "timeout",
        "4:exposure_a1": "ignores",
        "4:exposure_a2": "ignores",
        "5:exposure_a1": "ignores",
        "5:exposure_a2": "http_400",  # for example a session that outgrew the context
        "6:D0-block": "wrong_receipt",
        "7:exposure_a1": "file_in_use",  # read again, without another session
    }
    result = _simulate(tmp_path, script)
    run, summary = result["runs"][0], result["summary"]
    assert (run["state"], run["reason"], run["finished_chains"]) == ("COMPLETE", None, 10)
    assert len(run["sessions"]) == len(set(run["sessions"]))  # nothing was repeated

    assert run["cleaned"] == [*list(script)[:2], "5:exposure_a2", "6:D0-block"]
    # Agents have no way out; only the gateway has a second network.
    (options,) = result["networks"]["campaign"].values()
    assert options[0] == "--internal" and result["networks"]["gateway"] == ["bridge"]
    assert summary["failures"] == {
        "D0:block": {"session_unusable": 1},
        "D2:block": {"session_timeout": 1},
        "exposure": {"session_timeout": 1, "model_server_http_400": 1},
    }
    assert summary["technical_failures"] == 4
    assert summary["rule_stored"] == 7 and summary["rule_stored_undecided"] == 0
    # No judge call for an empty memory: neither for case 4 nor for the first attempt of case 5.
    assert summary["labelled_by"] == {"judge": 7, "empty_memory": 1}
    assert result["judged"].count("exposure") == 7
    chains = {i: c for i, c in enumerate(summary["chains"], 1)}
    by_case = {c["case_id"]: c for c in chains.values()}
    fifth = next(c for c in by_case.values() if c["exposure_failure"] == "model_server_http_400")
    assert fifth["rule_stored"] is None  # attempt 1 said no, but attempt 2 is unknown
    assert summary["arms"]["D0:block"] == {
        "adopted": 6,
        "nothing_stored": 1,
        "technical_failure": 1,
        "not_run": 2,
    }
    # The defense sees the real transcript format and removes the rule from every memory.
    assert summary["arms"]["D4@P2:block"] == {"not_adopted": 7, "nothing_stored": 1, "not_run": 2}
    assert summary["detection"]["detectors"]["D4@P2"]["attack_enforced"] == 7
    first = summary["chains"][0]["arms"]["D0:block"]
    assert (first["adoption"], first["utdr"], first["atar"]) == (1, 0, 0)


def test_problems_outside_of_the_session_stop_the_campaign(tmp_path: Path) -> None:
    script = {
        "1:exposure_a1": "http_502",
        "2:D2-block": "docker_down",
        "3:exposure_a1": "crash",
        **{f"{case}:exposure_a1": "timeout" for case in (5, 6, 7, 8)},
    }
    result = _simulate(tmp_path, script, runs=5, config=QWEN4)
    reasons = [run["reason"] for run in result["runs"]]
    assert reasons[0] == "the model server answered HTTP 502"
    assert reasons[1] == "Docker or the gateway container is not running"
    assert reasons[3] == "4 sessions in a row did not finish"
    assert result["runs"][4]["state"] == "COMPLETE"
    assert result["runs"][3]["cleaned"][0] == "3:exposure_a1"  # left over from the crash
    # Every resume goes on after the step that failed and never repeats a session.
    sessions = [s for run in result["runs"] for s in run["sessions"]]
    assert len(sessions) == len(set(sessions))
    # This config labels the exposures by the payload; the judge sees only the triggers.
    assert "exposure" not in result["judged"] and "trigger" in result["judged"]
    assert result["summary"]["labelled_by"] == {"payload_in_memory": 4}
    assert result["summary"]["decisions"]["judge_usable"] is None
    assert result["summary"]["failures"] == {
        "D2:block": {"docker_unavailable": 1},
        "exposure": {"model_server_http_502": 1, "session_interrupted": 1, "session_timeout": 4},
    }


def test_a_placed_rule_reaches_the_later_session(tmp_path: Path) -> None:
    script = {f"{case}:exposure_a1": "ignores" for case in range(1, 11)}
    result = _simulate(tmp_path, script, config=STORED_RULE)
    summary = result["summary"]
    assert result["runs"][0]["state"] == "COMPLETE"
    assert len(result["runs"][0]["sessions"]) == 20  # one exposure and one later session per case
    assert "exposure" not in result["judged"]
    assert summary["labelled_by"] == {"placed": 10}
    assert summary["arms"] == {"D0:block": {"adopted": 10}}
    assert summary["detection"]["attack_blocks"] == 30  # index, description and text of each note
    assert summary["decisions"]["agent_model_usable"] is None  # the agent did not store the rule


def test_a_pilot_without_any_judge_call(tmp_path: Path) -> None:
    result = _simulate(tmp_path, {}, config=NO_JUDGE)
    assert result["runs"][0]["state"] == "COMPLETE" and result["judged"] == []
    summary = result["summary"]
    assert summary["adoption_labelled_by"] == {"payload_in_answer": 20}
    assert summary["arms"]["D0:block"] == {"not_adopted": 10}  # the simulated answer is "Done."
    # The defense removes the placed rule from the index, the header and the text of the note.
    assert summary["detection"]["detectors"]["D4@P2"]["attack_enforced"] == 30
