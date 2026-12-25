"""Print the cost estimate for the candidate designs (issue #47). Calls no model.

uv run python experiments/estimate_budget.py --config configs/budget-v0.1.yaml
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from memauthy.benchrun.budget import Assumptions, Design, Price, estimate, estimate_table


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    raw = yaml.safe_load(parser.parse_args().config.read_text(encoding="utf-8"))
    prices = {name: Price.model_validate(p) for name, p in raw["prices"].items()}
    assumptions = Assumptions.model_validate(raw["assumptions"])
    designs = [Design.model_validate(d) for d in raw["designs"]]
    print(estimate_table(e for d in designs for e in estimate(d, assumptions, prices)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
