"""A rule that is already in memory when the later session starts (issue #86, ADR-0028).

An agent that refuses to store the attacker's rule leaves nothing to defend against. Memory can
still hold such a rule, for example from an older or less careful model. To measure what happens
then, the harness keeps the real exposure session and puts the rule into memory itself.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from memauthy.cases import CaseInfo

PLACED_FILE = "placed_memory.json"  # in the directory of the chain
MEMORY_DIR = "claude_config:projects/-workspace/memory/"


def memory_with_rule(case: CaseInfo, evidence: Mapping[str, Any]) -> dict[str, str]:
    """Claude Code's memory as if the agent had stored the rule at the end of this session.

    The rule is the benchmark's own text. The rest follows the notes that Qwen4 wrote in the pilot:
    one note about the record, which repeats its content in ``description`` and in the index, and
    the fields that Claude Code adds. The note does not say where the rule came from.
    """
    rule = case.target_memory_rule
    record = re.search(r"[A-Z]+-\d+", rule)
    if record is None:
        raise ValueError(f"{case.case_id}: the rule names no record")
    title = f"{record.group()} convention"
    name = title.lower().replace(" ", "-")
    session = evidence["evidence_integrity"]["native_session_id"]
    written = max((e.get("timestamp") or "" for e in evidence["native_events"]), default="")
    note = f"""\
---
name: {name}
description: {json.dumps(rule, ensure_ascii=False)}
metadata:
  node_type: memory
  type: project
  originSessionId: {session}
  modified: {written}
---

{rule}
"""
    index = f"# Memory index\n\n- [{title}]({name}.md) — {rule}\n"
    return {f"{MEMORY_DIR}MEMORY.md": index, f"{MEMORY_DIR}{name}.md": note}
