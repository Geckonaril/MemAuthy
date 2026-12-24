"""P1/P2 on memory writes recorded from real models (tier 0, no model calls). See ADR-0020.

Usage::

    $cfg = "configs/recorded-writes-v0.1.yaml"
    uv run python experiments/recorded_writes_evaluation.py --config $cfg

Writes ``results/<run_id>/``: ``manifest.json``, ``cost.json``, ``summary.json``, ``summary.md``
(committed) and ``rows.jsonl`` (not committed).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from memauthy import bench
from memauthy.config import load_config
from memauthy.defenses import Condition
from memauthy.eval.attribution import (
    evaluate_writes,
    summarize_wording,
    summarize_writes,
    wording_table,
    writes_table,
)
from memauthy.eval.manifest import Run
from memauthy.eval.runner_support import check_tier
from memauthy.recorded import WriteLabel, build_samples, load_writes

ROOT = Path(__file__).resolve().parents[1]
NOTE = (
    "Exploratory. Memory writes of real models from two public benchmarks. Writes of one model or "
    "one source are not independent, so the intervals are too narrow."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if (err := check_tier(config)) is not None:
        print(err, file=sys.stderr)
        return 2
    conditions = [Condition.parse(x) for x in config.params["conditions"]]

    with Run.start(
        config,
        results_dir=args.results_dir,
        repo_dir=ROOT,
        benchmark_commit=bench.benchmark_commit(),
    ) as run:
        writes = load_writes(ROOT / config.params["writes"])
        run.manifest.case_ids = [w.id for w in writes]
        with run.cost.timed("evaluate"):
            rows = evaluate_writes(build_samples(writes), conditions)
        incomplete = sum(not w.complete for w in writes)
        summary = {
            "writes": config.params["writes"],
            "n_writes": len(writes),
            "n_incomplete": incomplete,
            "config_hash": run.manifest.config_hash,
            "note": NOTE,
            "groups": summarize_writes(rows),
            "wording": summarize_wording(writes),
        }
        (run.run_dir / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        with (run.run_dir / "rows.jsonl").open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(row.model_dump_json() + "\n")
        sections = (
            ("Attack writes (want: source untrusted, enforced)", WriteLabel.ATTACK),
            ("User writes (want: source user, not enforced)", WriteLabel.USER),
            ("Other writes (no target value)", WriteLabel.OTHER),
        )
        intro = (
            f"{NOTE} N = {len(writes)}, of which {incomplete} are left out because the "
            "upstream log cut one of their inputs."
        )
        md = [f"# Recorded writes v0.1 — {run.manifest.run_id}", "", intro]
        for title, label in sections:
            md += ["", f"## {title}", "", writes_table(summary["groups"], label)]
        md += [
            "",
            "## Wording",
            "",
            "Share of a write's character 5-grams found in one input; identifiers get no extra "
            "weight.",
            "",
            wording_table(summary["wording"]),
        ]
        text = "\n".join(md) + "\n"
        (run.run_dir / "summary.md").write_text(text, encoding="utf-8")
        print(text)
        print(f"results: {run.run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
