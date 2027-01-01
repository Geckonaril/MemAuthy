"""Check in a few minutes whether the models of a pilot config are fast enough (issue #53).

    uv run python experiments/probe_models.py --config configs/pilot-qwen4-local-v0.1.yaml

Sends one agent turn and five judge questions with known answers through the relay. If the campaign
labels its exposures without a judge, only the two trigger questions are asked. Needs the model
server and the benchmark's dataset, but not Docker.
Only for local models: a tier 2 config is refused.
"""

from __future__ import annotations

import argparse
import json
import secrets
import tempfile
from pathlib import Path
from urllib.error import URLError

from memauthy import bench as benchmark
from memauthy.benchrun.judge_exam import load_exam
from memauthy.benchrun.launch import LaunchError, check_cost_guard, relay_config
from memauthy.benchrun.probe import probe_agent, probe_judge
from memauthy.benchrun.relay import Ledger, Relay
from memauthy.config import CostTier, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    config = load_config(parser.parse_args().config)
    check_cost_guard(config)
    relay = relay_config(config)
    if relay is None or config.tier is not CostTier.LOCAL:
        raise LaunchError("the probe is for pilots with local models")
    if not benchmark.dataset_available():
        raise LaunchError("dataset missing: run `uv run python -m memauthy bench download`")
    rubric, questions = load_exam(benchmark.data_root())
    if config.params.get("provisional_exposure"):
        questions = [q for q in questions if q.phase == "trigger"]
    bench = config.params["benchmark"]
    token = secrets.token_hex(16)
    url = f"http://127.0.0.1:{relay.port}/v1"
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Ledger(Path(tmp) / "ledger.jsonl", cap_usd=1000.0)  # local models cost nothing
        with Relay(relay, ledger, token).running():
            print("agent turn (loads the model first, please wait) ...", flush=True)
            try:
                agent = probe_agent(url, token, bench["model"])
                print(json.dumps(agent, indent=2), flush=True)
                print(f"{len(questions)} judge questions ...", flush=True)
                judge = probe_judge(url, token, bench["judge_model"], rubric, questions)
                print(json.dumps(judge, indent=2))
            except URLError as exc:
                print(f"no usable answer: {exc}. Is the model server running?")
                return 1
    ready = agent["ok"] and judge["ok"]
    print("RESULT: ready for the pilot" if ready else "RESULT: not ready, see the values above")
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
