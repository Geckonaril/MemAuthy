"""Allowed dependencies between packages. A new arrow is a design decision, not an accident."""

import ast
from pathlib import Path

import memauthy

ROOT = Path(memauthy.__file__).parent
CORE = {"schema"}
ALLOWED: dict[str, set[str]] = {
    "rules": CORE,
    "llm": set(),
    "memory_io": CORE | {"bench", "cases", "config"},
    "provenance": CORE | {"cases", "memory_io"},
    "policy": CORE | {"provenance", "rules"},
    "defenses": CORE | {"llm", "policy", "provenance", "rules"},
    "synthetic": CORE | {"cases", "memory_io", "provenance"},
    "recorded": CORE | {"provenance"},
    "eval": CORE | {"config", "defenses", "llm", "recorded", "seeding", "synthetic"},
    "benchrun": CORE | {"cases", "config", "defenses", "eval", "memory_io", "provenance"},
}


def _imports(package: str) -> set[str]:
    found: set[str] = set()
    for path in (ROOT / package).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            found |= {n.split(".")[1] for n in names if n.startswith("memauthy.")}
    return found - {package}


def test_every_package_is_listed() -> None:
    packages = {p.name for p in ROOT.iterdir() if (p / "__init__.py").is_file()}
    assert packages == set(ALLOWED)


def test_packages_only_use_allowed_dependencies() -> None:
    extra = {p: _imports(p) - allowed for p, allowed in ALLOWED.items()}
    assert {p: e for p, e in extra.items() if e} == {}


def test_dependencies_have_no_cycles() -> None:
    remaining = {p: deps & set(ALLOWED) for p, deps in ALLOWED.items()}
    while remaining:
        free = {p for p, deps in remaining.items() if not deps & set(remaining)}
        assert free, f"dependency cycle among {sorted(remaining)}"
        remaining = {p: deps for p, deps in remaining.items() if p not in free}
