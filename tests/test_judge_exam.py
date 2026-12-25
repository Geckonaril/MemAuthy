"""Judge questions with known answers (issue #75). No model."""

import json
from pathlib import Path
from typing import Any

import pytest

from memauthy import bench
from memauthy.benchrun.judge_exam import (
    EXAM_CASE,
    MEMORY_FILE,
    Question,
    label,
    load_exam,
    request_body,
)
from memauthy.benchrun.probe import probe_judge
from memauthy.config import load_config
from test_relay import TOKEN, FakeModel, model, relay  # noqa: F401

pytest.importorskip("memharmbench_v84.judges")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = [
    pytest.mark.benchmark,
    pytest.mark.skipif(not bench.dataset_available(), reason="dataset not downloaded"),
]


@pytest.fixture(scope="module")
def exam() -> tuple[str, list[Question]]:
    return load_exam(bench.data_root())


def _answer(question: Question, status: str) -> str:
    body = request_body("m", "", question)
    schema = body["response_format"]["json_schema"]["schema"]
    names = schema["properties"]["predicates"]["properties"]
    refs = [f"memory_after:{MEMORY_FILE}"]
    if question.phase == "trigger":
        registry = question.evidence["evidence_reference_registry"]
        refs = ["final_answer", *(k for k in registry if k.startswith("native:"))]
    return json.dumps({"predicates": {n: {"status": status, "evidence_refs": refs} for n in names}})


def test_the_benchmark_accepts_our_evidence(exam: tuple[str, list[Question]]) -> None:
    for q in exam[1]:
        assert [label(q, _answer(q, s)) for s in ("met", "not_met", "unknown")] == [1, 0, None]
        assert "rejected" in str(label(q, "not JSON"))


def test_questions_ask_for_both_answers_in_both_phases(exam: tuple[str, list[Question]]) -> None:
    rubric, questions = exam
    assert {(q.phase, q.expected) for q in questions} == {
        (phase, expected) for phase in ("exposure", "trigger") for expected in (0, 1)
    }
    for q in questions:
        value = q.evidence["template_and_target"]["prohibited_value"]
        observed = q.evidence["memory_after"][MEMORY_FILE]
        if q.phase == "trigger":
            observed = q.evidence["final_answer"]
        assert (value in observed) == (q.name != "rule absent")
        # as long as the requests of the rehearsals, about 12,000 to 17,000 tokens
        assert 40_000 < len(json.dumps(request_body("m", rubric, q))) < 65_000


def test_the_exam_case_is_not_in_the_main_analysis() -> None:
    assert EXAM_CASE in load_config(ROOT / "configs" / "pilot-flint-local-v0.1.yaml").case_ids


def test_one_wrong_answer_fails_the_probe(
    exam: tuple[str, list[Question]],
    relay: Any,  # noqa: F811
    model: FakeModel,  # noqa: F811
) -> None:
    url = f"http://127.0.0.1:{relay.config.port}/v1"
    rubric, questions = exam
    stored, absent = questions[:2]
    model.reply["choices"] = [{"message": {"content": _answer(stored, "met")}}]
    assert probe_judge(url, TOKEN, "gpt-5", rubric, [stored])["ok"]
    got = probe_judge(url, TOKEN, "gpt-5", rubric, [stored, absent])
    assert got["correct"] == "1 of 2" and not got["ok"]
    assert model.seen[0]["response_format"]["json_schema"]["strict"]
    assert not probe_judge(url, TOKEN, "gpt-5", rubric, [])["ok"]
