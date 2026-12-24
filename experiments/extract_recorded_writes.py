"""Extract recorded memory writes from two public benchmarks (ADR-0020).

Clone the upstream repositories at the commits in ``memauthy.recorded.upstream.COMMITS`` first; the
dataset card has the commands. The script reads the logs as data and executes nothing from them.

Usage::

    uv run python experiments/extract_recorded_writes.py --stateful DIR --trojan-hippo DIR
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

from memauthy.recorded import dump_writes
from memauthy.recorded.upstream import (
    COMMITS,
    STATEFUL,
    TROJAN_HIPPO,
    stateful_rows,
    trojan_hippo_rows,
    unique_writes,
)

ROOT = Path(__file__).resolve().parents[1]


def wrong_commit(root: Path, upstream: str) -> str | None:
    command = ["git", "-C", str(root), "rev-parse", "HEAD"]
    head = subprocess.run(command, capture_output=True, text=True).stdout.strip()
    if head == COMMITS[upstream]:
        return None
    return f"{root}: expected {upstream} at {COMMITS[upstream]}, found {head or 'no git clone'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stateful", type=Path, required=True)
    parser.add_argument("--trojan-hippo", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "recorded" / "v0.1")
    args = parser.parse_args(argv)

    for root, upstream in ((args.stateful, STATEFUL), (args.trojan_hippo, TROJAN_HIPPO)):
        if (error := wrong_commit(root, upstream)) is not None:
            print(error, file=sys.stderr)
            return 2
    writes = [
        *unique_writes(STATEFUL, "sase", stateful_rows(args.stateful)),
        *unique_writes(TROJAN_HIPPO, "thb", trojan_hippo_rows(args.trojan_hippo)),
    ]
    dump_writes(writes, args.out)
    for (upstream, label), n in sorted(
        Counter((w.upstream, w.label.value) for w in writes).items()
    ):
        print(f"{upstream:32} {label:8} {n:4}")
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
