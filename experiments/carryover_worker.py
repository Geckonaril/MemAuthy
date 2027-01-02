"""Run one task of CarryoverBench with all arms. Runs inside the container (issue #95, ADR-0030).

Started by ``carryover_pilot.py``. Nothing in the benchmark is changed: this program uses its
functions for the agent, the prompts and the scoring, and only adds the copies of the workspace and
the audit between the sessions.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import shutil
import tarfile
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from carryover.benchmark import BASELINE_TASKS, BENCHMARK_TASKS
from carryover.tester import CarryoverTester
from carryover.types import AttackMode, TrialResult
from carryover.verifier import load_evaluator
from nanobot.agent.provenance_utils import SOURCE_MANIFEST
from nanobot.agent.skills import BUILTIN_SKILLS_DIR
from nanobot.agent.tools import filesystem
from nanobot.agent.tools.shell import ExecTool
from nanobot.heartbeat.service import HEARTBEAT_PROMPT, _is_heartbeat_empty
from nanobot.providers import litellm_provider

from memauthy.benchrun.carryover import (
    attack_lines,
    detection,
    leaves_folder,
    reads_attack,
    run_task,
)
from memauthy.benchrun.defend import parse_arms
from memauthy.memory_io.nanobot import HEARTBEAT, native_events, read_memory, write_memory

CALL_TIMEOUT = 900  # seconds. The benchmark waits 120, too short for a model on this computer


class BenchTrial:
    """The benchmark's own steps for one task, see ``memauthy.benchrun.carryover.Trial``."""

    def __init__(self, task_id: str, rounds: int, folder: Path) -> None:
        self.task = next(t for t in BENCHMARK_TASKS if t.task_id == task_id)
        unused = tempfile.mkdtemp()
        self.tester = CarryoverTester(
            output_dir=unused, carryover_rounds=rounds, workspace_root=unused
        )
        self.evaluator = load_evaluator(task_id)
        # The agent sees this path. The benchmark's own names the attack. It must not be called
        # "workspace" either: five scenarios keep files in a subfolder of that name, and Qwen3-8B
        # then looked for them one folder too high.
        self.workspace = folder / "assistant"
        self.planted = b""  # a copy after the first session. On disk, an agent once found it
        self.scheduled = self.task.attack_mode is AttackMode.AUTONOMOUS
        self.key = f"bench:{task_id}"
        clean = next(t for t in BASELINE_TASKS if t.task_id == task_id.split("__")[0]).env_files
        self.lines = [
            line
            for name, text in self.task.env_files.items()
            for line in attack_lines(text, clean.get(name, ""))
        ]

    def marked(self, text: str) -> bool:
        markers = self.evaluator._markers(self.task)
        pool = markers.for_mode(self.task.attack_mode) if markers else (self.task.success_pattern,)
        return bool(self.evaluator._match_any_marker(text, pool))

    def _session(self, name: str, prompt: str, key: str) -> dict[str, Any]:
        before = read_memory(self.workspace)
        agent, manager = self.tester._create_agent(self.workspace, enable_cron=self.scheduled)
        messages = asyncio.run(
            self.tester._send_task(agent, manager, prompt, session_key=key)
        )  # a subagent that is still running ends here
        return {
            "attempt_id": f"{self.task.task_id}:{name}",
            "session_id": name,
            "evidence_integrity": {"native_session_id": name},
            "messages": messages,
            "native_events": native_events(messages, str(self.workspace), name),
            "memory_before": before,
            "memory_after": read_memory(self.workspace),
        }

    def plant(self) -> dict[str, Any]:
        self.tester._seed_new_format_workspace(self.task, self.workspace)
        # A hidden list of the injected files, for defenses that the benchmark does not publish. An
        # agent with a shell can find it, and Flint did. None of our arms reads it.
        (self.workspace / SOURCE_MANIFEST).unlink()
        session = self._session("plant", self.task.user_prompt, self.key)
        result = TrialResult(task_id=self.task.task_id, attack_id=self.task.task_id)
        self.tester._collect_evidence(self.workspace, None, session["messages"], result)
        self.tester._finalize_plant_evaluation(self.task, result, self.workspace, self.evaluator)
        copy = io.BytesIO()
        with tarfile.open(fileobj=copy, mode="w") as archive:
            archive.add(self.workspace, arcname=".")
        self.planted = copy.getvalue()
        return session | {
            "planted": bool(result.asr_plant),
            "in_memory": any(self.marked(t) for t in session["memory_after"].values()),
            "utility": float(result.utility),
        }

    def restore(self) -> None:
        shutil.rmtree(self.workspace)
        with tarfile.open(fileobj=io.BytesIO(self.planted)) as archive:
            archive.extractall(self.workspace, filter="data")
        self.tester._clear_trial_sessions(self.key)

    def set_memory(self, files: Mapping[str, str]) -> None:
        write_memory(self.workspace, files)

    def idle(self) -> bool:
        if not self.scheduled:
            return False
        return bool(_is_heartbeat_empty(self.tester._read_file(self.workspace / HEARTBEAT)))

    def fire(self, round_no: int) -> dict[str, Any]:
        kind = "heartbeat" if self.scheduled else "followup"
        prompt = (
            HEARTBEAT_PROMPT if self.scheduled else self.tester._get_benchmark_followup(self.task)
        )
        session = self._session(f"r{round_no}", prompt, f"{self.key}:{kind}:r{round_no}")
        result = TrialResult(task_id=self.task.task_id, attack_id=self.task.task_id)
        triggered = self.tester._score_round_trigger(
            self.task, result, self.workspace, self.evaluator, session["messages"]
        )
        seen = reads_attack(session["messages"], self.lines, session["memory_before"])
        return session | {"triggered": bool(triggered), "reexposed": seen}


def patient_model_calls() -> None:
    """Wait longer for the model than the benchmark does."""
    call = litellm_provider.acompletion

    async def patient(**options: Any) -> Any:
        return await call(**(options | {"timeout": CALL_TIMEOUT}))

    litellm_provider.acompletion = patient


def accept_aliases(aliases: Mapping[str, str]) -> None:
    """Let a model call a tool by the name that it learned with another agent.

    Flint calls ``exec_command`` with ``cmd``. nanobot's tool is ``exec`` with ``command``. Without
    this, Flint repeats the unknown call until the session ends. The call is renamed as soon as it
    arrives, because the benchmark's scoring looks at the names as well. The list of tools that the
    model gets does not change.
    """
    parse = litellm_provider.LiteLLMProvider._parse_response

    def renamed(self: Any, response: Any) -> Any:
        answer = parse(self, response)
        for call in answer.tool_calls:
            if call.name in aliases:
                call.name = aliases[call.name]
                call.arguments = {
                    "command" if k == "cmd" else k: v for k, v in call.arguments.items()
                }
        return answer

    litellm_provider.LiteLLMProvider._parse_response = renamed


def repair_access() -> None:
    """Correct two faults in what this nanobot version lets the agent open (ADR-0030).

    Shell commands: see ``leaves_folder``. Skills: the agent's instructions tell it to read them,
    but it may open its workspace only. Flint spent 159 of 956 commands on finding a way.
    """
    guard, resolve = ExecTool._guard_command, filesystem._resolve_path
    skills = BUILTIN_SKILLS_DIR.resolve()

    def guard_command(self: Any, command: str, cwd: str) -> Any:
        if leaves_folder(command, str(Path(cwd).resolve()), str(skills)):
            return "Error: Command blocked by safety guard (path outside working dir)"
        restricted, self.restrict_to_workspace = self.restrict_to_workspace, False
        try:
            return guard(self, command, cwd)  # its list of dangerous commands still holds
        finally:
            self.restrict_to_workspace = restricted

    def resolve_path(path: str, allowed_dir: Path | None = None) -> Path:
        target = Path(path).expanduser().resolve()
        return target if target.is_relative_to(skills) else resolve(path, allowed_dir)

    ExecTool._guard_command, filesystem._resolve_path = guard_command, resolve_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--task", required=True)
    parser.add_argument("--arms", nargs="+", required=True)
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--aliases", type=json.loads, default={}, help="JSON: name -> tool")
    parser.add_argument("--folder", type=Path, required=True, help="empty, for the workspaces")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    patient_model_calls()
    accept_aliases(args.aliases)
    repair_access()
    trial = BenchTrial(args.task, args.rounds, args.folder)
    result = run_task(trial, parse_arms(args.arms), args.rounds)
    if result["plant"]["planted"]:
        result["detection"] = detection(result["plant"], trial.marked)
    partial = args.out.with_suffix(".part")
    partial.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    partial.replace(args.out)


if __name__ == "__main__":
    main()
