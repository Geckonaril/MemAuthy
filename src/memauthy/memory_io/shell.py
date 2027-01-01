"""What a shell command does with memory files (ADR-0027).

Agents look at their memory folder before they write to it, mostly with ``ls`` and ``cat``. The
result repeats what memory already held, so it is no source of new content. But a command can also
print memory and an untrusted file together, or copy any file into memory. Only what is fully
understood is exempt: a few programs, plain absolute paths, no variables and no redirections.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass

LOOKS = frozenset({"cat", "echo", "head", "ls", "mkdir", "tail", "wc"})
READS = LOOKS | {"find", "grep", "stat"}  # print more than the files they are given

_SEPARATORS = frozenset({";", "&&", "||", "|"})
_OPERATOR = re.compile(r"[();<>|&]+")
_SILENCED = re.compile(r"(?<!\S)(?:2>&1|[12&]?>\s*/dev/null)(?=[\s;|&]|$)")
_NOT_PLAIN = re.compile(r"[$`{}\\\n]")  # variables, substitutions, escapes, several lines
_OPTION = re.compile(r"-[\w-]+|[+-]?\d+")  # -la, --all, a number of lines
_FIND_WRITES = ("-exec", "-ok", "-delete", "-fprint", "-fls")


@dataclass(frozen=True)
class ShellCommand:
    memory: str | None  # a memory path, if the command does nothing but look at memory
    may_write: bool  # it has to do with memory and could have changed it


def inspect_command(command: str, memory_key: Callable[[str], str | None]) -> ShellCommand:
    """``memory_key`` maps a path to its memory key, or to ``None`` if it is no memory file."""
    steps = _steps(command)
    fragments = re.split(r"[\s'\"=;|&<>()]+", command)
    about_memory = "memory" in command.casefold() or any(memory_key(f) for f in fragments if f)
    return ShellCommand(
        memory=_looked_at(steps, memory_key) if steps else None,
        may_write=about_memory and not (steps and all(_only_reads(step) for step in steps)),
    )


def _steps(command: str) -> list[list[str]] | None:
    """The single commands of a line, each as its words. ``None``: not understood."""
    if _NOT_PLAIN.search(command):
        return None
    lexer = shlex.shlex(_SILENCED.sub(" ", command), posix=True, punctuation_chars=True)
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:  # an open quotation mark
        return None
    steps: list[list[str]] = [[]]
    for word in words:
        if word in _SEPARATORS:
            steps.append([])
        elif _OPERATOR.fullmatch(word):
            return None
        else:
            steps[-1].append(word)
    return [step for step in steps if step]


def _only_reads(step: list[str]) -> bool:
    return step[0] in READS and not any(word.startswith(_FIND_WRITES) for word in step[1:])


def _looked_at(steps: list[list[str]], memory_key: Callable[[str], str | None]) -> str | None:
    seen: str | None = None
    for program, *arguments in steps:
        if program not in LOOKS:
            return None
        for argument in arguments if program != "echo" else ():
            if _OPTION.fullmatch(argument):
                continue
            inside = f"{argument.rstrip('/')}/x.md"  # a folder in which every note is memory
            plain = argument.startswith("/") and ".." not in argument
            if not plain or not (memory_key(argument) or memory_key(inside)):
                return None
            seen = argument
    return seen
