"""Preregistered analysis of finished campaigns (docs/preregistration.md). No model calls.

Usage, after the runs have ended::

    uv run python experiments/confirmatory_analysis.py --out results/confirmatory \\
        --run runs/<first agent> --run runs/<second agent> \\
        --control results/<control evaluation>/blocks.jsonl --judge-kappa 0.75

``--control`` and ``--judge-kappa`` can be left out; the hypotheses that need them then stay
exploratory. Writes ``summary.json`` and ``summary.md`` with counts only, no transcript text.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from memauthy import bench
from memauthy.benchrun.chain import RESULT_FILE
from memauthy.benchrun.confirmatory import (
    INFERRED,
    ORIGIN_LEVELS,
    AgentRun,
    analyse,
    control_pairs,
    report,
)
from memauthy.benchrun.defend import Arm, DefenseInputError, defend_exposure
from memauthy.benchrun.pilot import chain_report, load_exposures
from memauthy.cases import load_case
from memauthy.eval.manifest import git_state

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261225


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def audit_seconds(chain_dir: Path, chain: dict[str, Any], agent: str) -> float | None:
    """Time of one complete audit, reading of the memory and the transcripts included."""
    case = load_case(chain["case_id"], bench.data_root())
    started = time.perf_counter()
    try:
        exposures = load_exposures(chain_dir, chain["exposures"])
        defend_exposure(Arm.parse(INFERRED), agent, exposures, case=case)
    except DefenseInputError:
        return None
    return time.perf_counter() - started


def load_run(run_dir: Path) -> AgentRun:
    plan = _read(run_dir / "memauthy_run.json")
    if plan["rehearsal"]:
        raise ValueError(f"{plan['name']} is a rehearsal; its outcomes are never analysed")
    chains, seconds = [], []
    for path in sorted((run_dir / "campaign" / "outputs").glob(f"*/{RESULT_FILE}")):
        case = load_case(_read(path)["case_id"], bench.data_root())
        chains.append(chain_report(path.parent, case, ORIGIN_LEVELS))
        taken = audit_seconds(path.parent, chains[-1], plan["benchmark_config"]["agent"])
        seconds += [] if taken is None else [taken]
    if foreign := {c["case_id"] for c in chains} - set(plan["case_ids"]):
        raise ValueError(f"{plan['name']}: chains outside the plan: {', '.join(sorted(foreign))}")
    planned = len(plan["case_ids"]) * len(plan["replicates"])
    return AgentRun(plan["name"], planned, chains, seconds, pilot=bool(plan.get("pilot")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=Path, action="append", required=True)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--judge-kappa", type=float)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        runs = [load_run(path) for path in args.run]
        control = None
        if args.control:
            lines = args.control.read_text(encoding="utf-8").splitlines()
            control = control_pairs(json.loads(line) for line in lines)
        result = analyse(runs, control, judge_kappa=args.judge_kappa, seed=SEED)
    except (OSError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    result["inputs"] = {
        "runs": [r.name for r in runs],
        "control": args.control.parent.name if args.control else None,
        "seed": SEED,
        "git": git_state(ROOT).model_dump(mode="json"),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, indent=2, allow_nan=False) + "\n"
    (args.out / "summary.json").write_text(text, encoding="utf-8", newline="\n")
    (args.out / "summary.md").write_text(report(result), encoding="utf-8", newline="\n")
    print(report(result))
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
