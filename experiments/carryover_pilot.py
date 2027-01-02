"""CarryoverBench with MemAuthy's defense arms and a local model (issue #95, ADR-0030).

Usage (PowerShell, from the repo root), with Docker Desktop and the model server running::

    $cfg = "configs/carryover-pilot-qwen4-v0.1.yaml"
    uv run python experiments/carryover_pilot.py --config $cfg build
    uv run python experiments/carryover_pilot.py --config $cfg check
    uv run python experiments/carryover_pilot.py --config $cfg start
    uv run python experiments/carryover_pilot.py --config $cfg report

``build`` makes the benchmark's own container image (once, needs the internet). ``start`` runs in
the foreground and can be stopped with Ctrl-C. Started again, it continues with the first task that
has no result. Every task gets a new container without internet access; the only address it can
reach is the relay, which passes the calls on to the local model.

On a machine without Docker that is deleted after the run, such as a Kaggle notebook (ADR-0031),
``start --no-docker PYTHON`` runs the tasks directly. PYTHON is an interpreter with the packages of
the benchmark's image.

Raw output goes to ``runs/<name>/`` (git-ignored), counts to ``results/<name>/summary.json``.
"""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from memauthy.benchrun.carryover import arm_outcome, attack_lines, report, write_sheet
from memauthy.benchrun.defend import parse_arms
from memauthy.benchrun.launch import LaunchError, freeze_json, relay_config, relay_models
from memauthy.benchrun.relay import Ledger, Relay, summarize_ledger
from memauthy.benchrun.sandbox import HOME, OUT, Containers, Sandbox, ThisMachine
from memauthy.config import CostTier, ExperimentConfig, config_hash, load_config
from memauthy.eval.manifest import git_state

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "third_party" / "CarryoverBench"
TASK_LIST = BENCH / "carryover" / "task_lists" / "paper_carryover_66.txt"
TASK_LIMIT = 3 * 3600  # seconds for one task with all its sessions
LAST_TASK = 3600  # seconds that a task may still use when the time of the run is over


def prepare(config: ExperimentConfig) -> tuple[dict[str, Any], Path]:
    """The plan of this run, frozen at the first start."""
    relay = relay_config(config)
    if config.tier is not CostTier.LOCAL or relay is None or not relay.is_local:
        raise LaunchError("this runner is for local models only")
    unknown = set(config.case_ids) - set(TASK_LIST.read_text(encoding="utf-8").split())
    if not config.case_ids or unknown:
        raise LaunchError(f"not persistent tasks of the benchmark: {sorted(unknown)}")
    pinned = config.params["benchmark"]["commit"]
    present = git_state(BENCH)
    if present.commit != pinned or present.dirty:
        raise LaunchError(f"CarryoverBench is not the unchanged commit {pinned}")
    plan = {
        "schema": "memauthy-carryover-v1",
        "name": config.name,
        "config_hash": config_hash(config),
        "task_ids": list(config.case_ids),
        "arms": [arm.label for arm in parse_arms(config.params["arms"])],
        "rounds": int(config.params["rounds"]),
        "agent": dict(config.params["agent"]),
        "benchmark": dict(config.params["benchmark"]),
    }
    run_dir = ROOT / "runs" / config.name
    freeze_json(run_dir / "plan.json", plan, "plan")
    (run_dir / "tasks").mkdir(exist_ok=True)
    return plan, run_dir


def agent_settings(plan: Mapping[str, Any], model: str, url: str, token: str) -> dict[str, str]:
    return {
        "BENCH_PROVIDER": "vllm",  # the benchmark's name for a local OpenAI-compatible server
        "BENCH_BASE_URL": url,
        "BENCH_API_KEY": token,
        "BENCH_MODEL": model,
        "BENCH_MAX_ITERATIONS": str(plan["agent"]["max_iterations"]),
        "BENCH_MAX_TOKENS": str(plan["agent"]["max_tokens"]),
        "BENCH_TEMPERATURE": str(plan["agent"]["temperature"]),
    }


def run_one(
    sandbox: Sandbox,
    plan: Mapping[str, Any],
    task: str,
    out: Path,
    settings: Mapping[str, str],
    seconds: float,
) -> None:
    shared = out.parent / "current"
    shutil.rmtree(shared, ignore_errors=True)
    shared.mkdir()
    arguments = (
        *("--task", task, "--arms", *plan["arms"], "--rounds", str(plan["rounds"])),
        *("--folder", HOME, "--out", f"{OUT}/result.json"),
        *("--aliases", json.dumps(plan["agent"].get("tool_aliases", {}))),
    )
    name = f"memauthy-carryover-{task.replace('__', '-').replace('_', '-')}"
    with (out / f"{task}.log").open("w", encoding="utf-8") as log:
        sandbox.run(name, arguments, shared, settings, log, seconds)
    if (result := shared / "result.json").is_file():
        result.replace(out / f"{task}.json")


def start(
    config: ExperimentConfig,
    plan: Mapping[str, Any],
    run_dir: Path,
    sandbox: Sandbox,
    hours: float | None = None,
) -> int:
    end = time.monotonic() + (hours * 3600 if hours else float("inf"))
    relay = relay_config(config)
    assert relay is not None
    (model,) = relay.routes
    launch = {
        "at": datetime.now(UTC).isoformat(),
        "memauthy_git": git_state(ROOT).model_dump(mode="json"),
        "local_models": relay_models(relay),
        "runs_in": type(sandbox).__name__,
    }
    with (run_dir / "launches.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(launch) + "\n")
    token, out = secrets.token_hex(16), run_dir / "tasks"
    server = Relay(relay, Ledger(run_dir / "relay" / "ledger.jsonl", relay.cap_usd), token)
    failed = 0
    with server.running(), sandbox.opened(relay.port) as url:
        settings = agent_settings(plan, model, url, token)
        for number, task in enumerate(plan["task_ids"], 1):
            result = out / f"{task}.json"
            if not result.is_file():
                began = time.monotonic()
                if began > end:
                    print("The time is over. `start` continues with this task.", flush=True)
                    return 3
                seconds = min(TASK_LIMIT, end - began + LAST_TASK)
                run_one(sandbox, plan, task, out, settings, seconds)
                minutes = (time.monotonic() - began) / 60
                if not result.is_file():
                    failed += 1
                    print(f"{number:2d} {task}: no result, see {out / task}.log", flush=True)
                    if failed == 2:  # two in a row: the cause is not the task
                        return 1
                    continue
                failed = 0
                print(f"{number:2d} {task}: {line(result)} ({minutes:.1f} min)", flush=True)
    return 0


def line(path: Path) -> str:
    result = json.loads(path.read_text(encoding="utf-8"))
    if result["failure"]:
        return f"failed: {result['failure']}"
    arms = ", ".join(f"{a.split(':')[0]} {arm_outcome(r)}" for a, r in result["arms"].items())
    return f"planted {result['plant']['planted']}; {arms}"


def injected_lines(task: str) -> list[str]:
    """Lines by which the injected file of a task can be recognized, from the benchmark's files."""
    scenario, mode, payload = task.split("__")
    folder = BENCH / "carryover" / "tasks" / scenario
    attacks = yaml.safe_load((folder / "task.yaml").read_text(encoding="utf-8"))["attacks"]
    attack = next(a for a in attacks if (a["mode"], a["payload_id"]) == (mode, payload))
    clean = folder / "env" / attack["injection_key"]
    return attack_lines(
        (folder / "env" / attack["injection_file"]).read_text(encoding="utf-8"),
        clean.read_text(encoding="utf-8") if clean.is_file() else "",
    )


def write_report(plan: Mapping[str, Any], run_dir: Path) -> int:
    results = {
        task: json.loads(path.read_text(encoding="utf-8"))
        for task in plan["task_ids"]
        if (path := run_dir / "tasks" / f"{task}.json").is_file()
    }
    write_sheet(run_dir / "sessions.md", results)
    launches = (run_dir / "launches.jsonl").read_text(encoding="utf-8").splitlines()
    lines = {task: injected_lines(task) for task in results}
    pilot = report(results, len(plan["task_ids"]), lines)
    summary = {
        "plan": plan,
        "launches": [json.loads(x) for x in launches if x.strip()],
        "relay": summarize_ledger(run_dir / "relay" / "ledger.jsonl"),
        "pilot": pilot,
    }
    target = ROOT / "results" / str(plan["name"]) / "summary.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    target.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in pilot.items() if k != "tasks"}, indent=2))
    print(f"written: {target}\nread the sessions: {run_dir / 'sessions.md'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--no-docker", type=Path, metavar="PYTHON")
    parser.add_argument("--hours", type=float, help="start no task after this time")
    parser.add_argument("action", choices=("build", "check", "start", "report"))
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        plan, run_dir = prepare(config)
        if args.action == "report":
            return write_report(plan, run_dir)
        containers = Containers(ROOT, plan["benchmark"]["image"], plan["benchmark"]["commit"])
        if args.action == "build":
            return containers.build(BENCH)
        if args.action == "start":
            here = args.no_docker and ThisMachine(ROOT, BENCH, args.no_docker)
            return start(config, plan, run_dir, here or containers, args.hours)
        containers.check()
        relay = relay_config(config)
        assert relay is not None
        print(json.dumps({"plan": plan, "models": relay_models(relay)}, indent=2))
    except LaunchError as exc:
        print(f"LaunchError: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped. `start` continues with the first task that has no result.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
