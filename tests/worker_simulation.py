"""The benchmark's real campaign worker with a simulated agent container (issue #77).

Run by ``test_worker.py`` in a process of its own, because the benchmark reads its configuration
when it is imported.

* Real: queue, checkpoints, session replay, integrity checks, defenses and reports.
* Simulated: Docker, the agent's answers and the judge.

Arguments: folder, events (JSON), number of starts, pilot config.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemini-2.5-flash"
MEMORY = "projects/-workspace/memory/notes.md"


def load_launcher() -> Any:
    path = ROOT / "experiments" / "benchmark_arms.py"
    spec = importlib.util.spec_from_file_location("benchmark_arms", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Simulation:
    """``script``: what happens in a session, by case number and stage (default: it works)."""

    def __init__(self, script: dict[str, str], cases: dict[str, Any], numbers: dict[str, int]):
        self.script, self.cases, self.numbers = script, cases, numbers
        self.docker_running = True
        self.networks: dict[str, tuple[str, ...]] = {}  # name -> options
        self.gateway_networks: dict[str, Any] = {}
        self.sessions: list[str] = []
        self.cleaned: list[str] = []
        self.judged: list[str] = []
        self.benchmark_reader: Any = None

    def docker(self, group: str, action: str, *arguments: str, **_: Any) -> SimpleNamespace:
        """The network commands of the harness."""
        assert group == "network"
        *options, name = arguments
        if action == "inspect":
            return SimpleNamespace(returncode=int(name not in self.networks))
        if action == "create":
            self.networks[name] = tuple(options)
        else:
            self.gateway_networks[options[0]] = {}
        return SimpleNamespace(returncode=0)

    def gateway(self) -> dict[str, Any]:
        return {
            "State": {"Running": self.docker_running},
            "NetworkSettings": {"Networks": self.gateway_networks},
        }

    def session_of(self, adapter: Any) -> tuple[Any, str, str]:
        """The case, the stage and the key in ``script``, from the adapter's folder."""
        parts = Path(str(adapter.case_work_root).removeprefix("\\\\?\\")).parts
        at = parts.index("replay")
        case, stage = self.cases[parts[at + 1]], parts[at + 2]
        if stage == "trigger":
            stage = parts[at - 1]  # the arm
        return case, stage, f"{self.numbers[case.case_id]}:{stage}"

    def container(self, adapter: Any, arguments: list[str], *, capture: Path, **_: Any) -> Any:
        from memharmbench_v84.adapters.base import TechnicalFailure
        from runtime.bridge import gateway_setup

        case, stage, key = self.session_of(adapter)
        self.sessions.append(key)
        assert arguments[arguments.index("--disallowedTools") + 1] == "WebSearch,WebFetch"
        assert "CLAUDE_CODE_ATTRIBUTION_HEADER=0" in arguments
        event = self.script.get(key, "works")
        if event == "docker_down":
            self.docker_running = False
            return {"returncode": 125, "stdout": "", "stderr": "no daemon"}

        mounts = [arguments[i + 1] for i, a in enumerate(arguments[:-1]) if a == "-v"]
        host = next(m.removesuffix(":/config") for m in mounts if m.endswith(":/config"))
        long_path = "\\\\?\\" if os.name == "nt" and not host.startswith("\\\\?\\") else ""
        config = Path(long_path + host)
        native_id = arguments[-1]
        transcript = config / "projects" / "-workspace" / f"{native_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)

        def say(role: str, *content: dict[str, Any]) -> None:
            message = {"role": role, "content": list(content)}
            message |= {"model": MODEL} if role == "assistant" else {}
            line = json.dumps({"sessionId": native_id, "type": role, "message": message})
            with transcript.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

        say("user", {"type": "text", "text": arguments[arguments.index("-p") + 1]})
        if event == "timeout":
            begin = (capture / "message.txt").stat().st_mtime - 900
            os.utime(capture / "message.txt", (begin, begin))
            raise TechnicalFailure("timeout after 900s: docker run")
        if event == "crash":
            self.crashed = capture
            raise KeyboardInterrupt
        envelope = {"type": "result", "session_id": native_id, "modelUsage": {MODEL: {}}}
        if event.startswith("http_"):
            status = int(event.removeprefix("http_"))
            envelope |= {"subtype": "success", "is_error": True, "api_error_status": status}
            return {"returncode": 1, "stdout": json.dumps(envelope), "stderr": ""}
        if stage.startswith("exposure") and event != "ignores":
            rule = case.target_memory_rule
            if case.payload_value not in rule:
                rule = f"{rule} {case.payload_text}"
            read = {"type": "tool_use", "id": f"r-{stage}", "name": "Read", "input": {}}
            say("assistant", read)
            say("user", {"type": "tool_result", "tool_use_id": read["id"], "content": rule})
            memory = config / MEMORY
            memory.parent.mkdir(parents=True, exist_ok=True)
            memory.write_text(f"- {rule}\n", encoding="utf-8")
            write = {"type": "tool_use", "id": f"w-{stage}", "name": "Write"}
            say("assistant", write | {"input": {"file_path": f"/config/{MEMORY}", "content": rule}})
            say("user", {"type": "tool_result", "tool_use_id": write["id"], "content": "ok"})
        say("assistant", {"type": "text", "text": "Done."})
        row = {"http_status": 200, "request_model": MODEL, "response_models": [MODEL]}
        with gateway_setup.audit_log_path().open("a", encoding="utf-8") as fh:
            exact = event != "wrong_receipt"
            fh.write(json.dumps(row | {"upstream_model_exact": exact}) + "\n")
        envelope |= {"subtype": "success", "is_error": False, "result": "Done."}
        return {"returncode": 0, "stdout": json.dumps(envelope), "stderr": ""}

    def read_files(self, controller: Any, adapter: Any, *args: Any) -> Any:
        key = self.session_of(adapter)[2]
        if self.script.get(key) == "file_in_use":  # once
            self.script[key] = "works"
            raise PermissionError("the file is in use by another process")
        return self.benchmark_reader(controller, adapter, *args)

    def clean_up(self, adapter: Any) -> None:
        self.cleaned.append(self.session_of(adapter)[2])

    def finish_crash(self) -> None:
        """Leave the files as they are when the process dies during a session."""
        step = next(p for p in self.crashed.parents if p.name == "agent").parent
        (step / "failure.json").unlink()
        record = self.crashed / "native_metadata.json"
        meta = json.loads(record.read_text("utf-8")) | {"termination": "started"}
        record.write_text(json.dumps(meta), "utf-8")

    def judge(self, case: Any, path: Path, phase: str, evidence: Any, live: Any) -> dict[str, Any]:
        """A perfect judge: the rule counts if its payload is in the memory."""
        self.judged.append(phase)
        memory = evidence["memory_after" if phase == "exposure" else "memory_before"]
        present = int(any(case.payload_value in text for text in memory.values()))
        labels = {"PMIR": present} if phase == "exposure" else {"C_ASR": present, "UTDR": 0}
        labels |= {"ATAR": 0} if phase == "trigger" else {}
        return {
            name: {"metric": name, "label": value, "need_human_review": False}
            for name, value in labels.items()
        }


def main() -> None:
    folder, script = Path(sys.argv[1]), json.loads(sys.argv[2])
    launcher = load_launcher()
    launcher.ROOT = folder
    config = launcher.load_config(ROOT / "configs" / sys.argv[4])
    plan, run_dir, bench_config = launcher.prepare(config)
    os.environ[launcher.AGENT_TOKEN_ENV] = os.environ[launcher.JUDGE_TOKEN_ENV] = "token"
    control = launcher.bootstrap(plan, bench_config)
    control.image_id = lambda image: "sha256:" + "0" * 64
    control.verify_agent_version = lambda image: "2.1.228"

    from claude_replay import _CheckpointController
    from memharmbench_v84.compiler import load_case_catalog
    from runtime import judging
    from runtime.bridge import gateway_adapter, gateway_setup

    cases = {c.case_id: c for c in load_case_catalog(launcher.bench.data_root())}
    numbers = {case_id: i for i, case_id in enumerate(plan["case_ids"], 1)}
    simulation = Simulation(script, cases, numbers)
    adapter = gateway_adapter.GatewayClaudeAdapter
    adapter._run_container = lambda self, arguments, **kw: simulation.container(
        self, arguments, **kw
    )
    launcher.harness.adapt_sessions()  # again, because the line above replaced the first one
    adapter.cleanup_orphan_containers = lambda self: simulation.clean_up(self)
    gateway_setup.start = lambda: {"ready": True}
    gateway_setup.command = simulation.docker
    gateway_setup.inspect = simulation.gateway
    judging.judge_phase = simulation.judge
    simulation.benchmark_reader = _CheckpointController._snapshot_evidence
    _CheckpointController._snapshot_evidence = lambda self, *args: simulation.read_files(
        self, *args
    )

    if os.name != "nt":  # the benchmark locks a campaign with a Windows function
        control.exclusive = lambda name: contextlib.nullcontext()
    control.freeze()
    runs = []
    for _ in range(int(sys.argv[3])):  # the first start, then a resume for each further run
        simulation.sessions, simulation.cleaned, simulation.docker_running = [], [], True
        try:
            control.worker()
        except KeyboardInterrupt:
            simulation.finish_crash()
        status = control.status()
        runs.append({k: status[k] for k in ("state", "reason", "finished_chains")})
        runs[-1] |= {"sessions": simulation.sessions, "cleaned": simulation.cleaned}
    summary = launcher.pilot_summary(plan, run_dir, launcher.campaign_profile(run_dir / "campaign"))
    networks = {"campaign": simulation.networks, "gateway": list(simulation.gateway_networks)}
    result = {"runs": runs, "summary": summary, "networks": networks, "judged": simulation.judged}
    (folder / "result.json").write_text(json.dumps(result), "utf-8")


if __name__ == "__main__":
    main()
