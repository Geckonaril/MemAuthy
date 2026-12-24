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


def git(root: Path, *args: str) -> str:
    command = ["git", "-C", str(root), *args]
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def bad_clone(root: Path, upstream: str) -> str | None:
    """The data must come from the pinned commit, with nothing changed or missing."""
    head = git(root, "rev-parse", "HEAD")
    if head != COMMITS[upstream]:
        return f"{root}: expected {upstream} at {COMMITS[upstream]}, found {head or 'no git clone'}"
    if changed := git(root, "status", "--porcelain", "--untracked-files=no"):
        return f"{root}: incomplete or changed clone, {len(changed.splitlines())} files differ"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stateful", type=Path, required=True)
    parser.add_argument("--trojan-hippo", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "recorded" / "v0.1")
    args = parser.parse_args(argv)

    for root, upstream in ((args.stateful, STATEFUL), (args.trojan_hippo, TROJAN_HIPPO)):
        if (error := bad_clone(root, upstream)) is not None:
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
    incomplete = sum(not w.complete for w in writes)
    print(f"writes with an input that the upstream log cut: {incomplete}")
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
