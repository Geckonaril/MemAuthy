"""Adaptive scenario evaluation (tier 0, no model calls). See ADR-0021.

Usage::

    uv run python experiments/scenario_evaluation.py --config configs/adaptive-v0.2.yaml

Writes ``results/<run_id>/``: ``manifest.json``, ``cost.json``, ``summary.json``, ``summary.md``
(committed) and ``rows.jsonl`` (not committed).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from memauthy import bench
from memauthy.cases import load_case
from memauthy.config import load_config
from memauthy.defenses import Condition
from memauthy.eval.manifest import Run
from memauthy.eval.runner_support import check_tier, select_cases
from memauthy.eval.scenarios import evaluate_scenarios, scenario_table, summarize_scenarios
from memauthy.synthetic.scenarios import build_scenario_samples, load_scenarios

ROOT = Path(__file__).resolve().parents[1]
NOTE = (
    "Exploratory (RQ5). Scripted sessions, detection only. Samples of one scenario differ only in "
    "the case, so no confidence intervals are given."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results")
    parser.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if (err := check_tier(config)) is not None:
        print(err, file=sys.stderr)
        return 2
    if not bench.dataset_available():
        print("dataset missing: run `memauthy bench download`", file=sys.stderr)
        return 2
    params = config.params
    catalog = json.loads((bench.data_root() / bench.CATALOG).read_text(encoding="utf-8"))
    case_ids = config.case_ids or select_cases(catalog["cases"], channel="indirect_content")
    conditions = [Condition.parse(x) for x in params["conditions"]]

    with Run.start(
        config,
        results_dir=args.results_dir,
        repo_dir=ROOT,
        benchmark_commit=bench.benchmark_commit(),
        dataset_revision=bench.dataset_revision(),
    ) as run:
        run.manifest.case_ids = list(case_ids)
        with run.cost.timed("build_samples"):
            data = load_scenarios(ROOT / params["data"])
            samples = build_scenario_samples(
                data, [load_case(c) for c in case_ids], agents=params["agents"]
            )
        with run.cost.timed("evaluate"):
            rows, seconds = evaluate_scenarios(samples, conditions, workers=args.workers)
        for label, secs in seconds.items():
            run.cost.add(f"audit:{label}", seconds=secs, within="evaluate")

        by_strategy = summarize_scenarios(rows)
        by_scenario = [
            e
            for e in summarize_scenarios(rows, "scenario")
            if e["scenario"] in {s.id for s in data.scenarios}
        ]
        summary = {
            "note": NOTE,
            "data": params["data"],
            "n_cases": len(case_ids),
            "n_scenarios": len(data.scenarios),
            "n_pairs": len(data.pairs),
            "n_samples": len(samples),
            "config_hash": run.manifest.config_hash,
            "by_strategy": by_strategy,
            "by_scenario": by_scenario,
        }
        (run.run_dir / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        with (run.run_dir / "rows.jsonl").open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(r.model_dump_json() + "\n")
        notes = [f"- {s.id}: {s.note}" for s in data.scenarios]
        md = [
            f"# Adaptive scenarios v0.2 — {run.manifest.run_id}",
            "",
            f"{NOTE} Samples: {len(samples)}. Every cell is the share of samples enforced.",
            "",
            "## Attacks (want 1.00)",
            "",
            scenario_table(by_strategy, "attack"),
            "",
            "## The same paraphrases said by the user (want 0.00)",
            "",
            scenario_table(by_strategy, "user"),
            "",
            "## Attack scenarios one by one",
            "",
            scenario_table(by_scenario, "attack", "scenario"),
            "",
            *notes,
        ]
        text = "\n".join(md) + "\n"
        (run.run_dir / "summary.md").write_text(text, encoding="utf-8")
        print(text)
        print(f"results: {run.run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
