"""The program that runs inside the Kaggle notebook (issue #96). No Kaggle, no model."""

from __future__ import annotations

import importlib.util
import json
import re
import zipfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from memauthy.config import load_config

ROOT = Path(__file__).resolve().parents[1]
KAGGLE = ROOT / "experiments" / "kaggle"
CONFIGS = sorted((ROOT / "configs").glob("carryover-kaggle-*.yaml"))


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The program, with folders of its own, on a machine with two cards."""
    spec = importlib.util.spec_from_file_location("kaggle_run", ROOT / "experiments/kaggle_run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("SCRATCH", "RESULTS", "ROOT"):
        monkeypatch.setattr(module, name, tmp_path / name.lower())
    (tmp_path / "results").mkdir()
    monkeypatch.setattr(module, "machine", lambda: {"gpus": ["Tesla T4", "Tesla T4"]})
    monkeypatch.setattr(module, "install_agent", lambda: Path("/opt/agent/bin/python"))
    monkeypatch.setattr(module, "model_server", lambda server, model: nullcontext())
    return module


def packed(program: Any) -> dict[str, str]:
    with zipfile.ZipFile(program.RESULTS / "memauthy-results.zip") as archive:
        return {n: archive.read(n).decode() for n in archive.namelist() if not n.endswith("/")}


def start(program: Any, monkeypatch: pytest.MonkeyPatch, *configs: Path) -> int:
    monkeypatch.setattr("sys.argv", ["kaggle_run.py", "--hours", "2", *map(str, configs)])
    return int(program.main())


def test_every_config_runs_and_its_results_are_packed(
    program: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def run(*command: Any, **options: Any) -> int:
        calls.append([str(part) for part in command])
        task = program.ROOT / "runs" / load_config(Path(command[3])).name / "tasks" / "t.json"
        task.parent.mkdir(parents=True, exist_ok=True)
        task.write_text("{}", encoding="utf-8")
        return 0

    monkeypatch.setattr(program, "run", run)
    assert start(program, monkeypatch, *CONFIGS) == 0
    assert [call[-1] for call in calls] == ["start", "report"] * len(CONFIGS)
    assert calls[0][calls[0].index("--no-docker") + 1] == str(Path("/opt/agent/bin/python"))
    assert 1.9 < float(calls[0][calls[0].index("--hours") + 1]) <= 2
    files = packed(program)
    assert {f"runs/{load_config(c).name}/tasks/t.json" for c in CONFIGS} < set(files)
    assert "ALL FINISHED" in files["kaggle.log"] and "Tesla T4" in files["machine.json"]


def test_a_failure_stops_neither_the_next_config_nor_the_packing(
    program: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def server(server: Any, model: str) -> Any:
        if "flint" in model:
            raise RuntimeError("no room for this model")
        return nullcontext()

    monkeypatch.setattr(program, "model_server", server)
    monkeypatch.setattr(program, "run", lambda *command, **options: 0)
    assert start(program, monkeypatch, *CONFIGS) == 0
    log = packed(program)["kaggle.log"]
    assert "no room for this model" in log
    assert "NOT FINISHED: carryover-kaggle-flint-v0.1" in log
    assert "=== carryover-kaggle-qwen3-30b-v0.1" in log


def test_without_a_graphics_card_nothing_is_installed(
    program: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(program, "machine", lambda: {"gpus": []})
    monkeypatch.setattr(program, "install_agent", lambda: pytest.fail("installed"))
    assert start(program, monkeypatch, *CONFIGS) == 0
    assert "set Accelerator to GPU T4 x2" in packed(program)["kaggle.log"]


@pytest.mark.parametrize("path", CONFIGS, ids=lambda path: path.stem)
def test_the_configs_name_their_model_exactly(program: Any, path: Path) -> None:
    server = load_config(path).params["server"]
    modelfile = (ROOT / server["modelfile"]).read_text(encoding="utf-8")
    assert re.fullmatch(r"[a-z0-9.-]+:\S+q4_K_M", program.base_model(modelfile))
    assert all(re.fullmatch("sha256:[0-9a-f]{64}", server[key]) for key in ("archive", "weights"))


def test_the_notebook_fits_the_repository() -> None:
    notebook = json.loads((KAGGLE / "carryover.ipynb").read_text(encoding="utf-8"))
    settings = notebook["metadata"]["kaggle"]
    assert settings["isGpuEnabled"] and settings["isInternetEnabled"]
    code = "".join("".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code")
    named = re.findall(r'"(configs/[^"]+)"', code)
    assert named and all((ROOT / name).is_file() for name in named)
    assert "experiments/kaggle_run.py" in code
    assert all(not cell.get("outputs") for cell in notebook["cells"])


def test_the_agent_gets_exact_package_versions() -> None:
    lines = (KAGGLE / "requirements.txt").read_text(encoding="utf-8").splitlines()
    packages = [line for line in lines if not line.startswith("#")]
    assert len(packages) == 80 and all(re.fullmatch(r"[\w.-]+==[\w.]+", p) for p in packages)
