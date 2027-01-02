"""Run configs of CarryoverBench in a Kaggle notebook (issue #96, ADR-0031).

``experiments/kaggle/carryover.ipynb`` installs this repository and then calls::

    python experiments/kaggle_run.py --hours 10 configs/a.yaml configs/b.yaml

It installs the agent's Python packages and Ollama. Then, for every config, it loads the model, runs
the tasks and writes the report. Whatever happens, ``memauthy-results.zip`` contains what is there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from memauthy.config import load_config

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "experiments" / "carryover_pilot.py"
PACKAGES = ROOT / "experiments" / "kaggle" / "requirements.txt"
SCRATCH = Path("/tmp/memauthy")  # has room for the models, and is deleted with the machine
RESULTS = Path("/kaggle/working")  # what Kaggle keeps, at most 20 GB
OLLAMA = "https://github.com/ollama/ollama/releases/download/v{}/ollama-linux-amd64.tar.zst"
SERVER = "http://127.0.0.1:11434"


def say(text: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {text}"
    print(line, flush=True)
    with (SCRATCH / "kaggle.log").open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def run(*command: str | Path, **options: Any) -> int:
    """Show what a program prints, and keep it in the log."""
    process = subprocess.Popen(
        [str(part) for part in command],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        **options,
    )
    assert process.stdout is not None
    for line in process.stdout:
        say(line.rstrip())
    return process.wait()


def must(*command: str | Path, **options: Any) -> None:
    if code := run(*command, **options):
        raise RuntimeError(f"{command[0]} ended with code {code}")


def machine() -> dict[str, Any]:
    """What the results depend on, and what we do not know about Kaggle beforehand."""
    query = ("nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader")
    cards = (
        subprocess.run(query, capture_output=True, text=True).stdout
        if shutil.which(query[0])
        else ""
    )
    memory = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()[0]
    return {
        "gpus": cards.strip().splitlines(),
        "processors": os.cpu_count(),
        "memory_gb": round(int(memory.split()[1]) / 1e6, 1),
        "free_disk_gb": round(shutil.disk_usage(SCRATCH).free / 1e9),
        "system": platform.platform(),
        "python": platform.python_version(),
    }


def install_agent() -> Path:
    """The Python version and the packages of the benchmark's container image."""
    environment = os.environ | {"UV_PYTHON_INSTALL_DIR": "/opt/python"}  # readable for the agent
    must("uv", "venv", "-q", "--python", "3.11", "/opt/agent", env=environment)
    python = Path("/opt/agent/bin/python")
    must("uv", "pip", "install", "-q", "--python", python, "-r", PACKAGES, env=environment)
    return python


def install_ollama(version: str, digest: str) -> Path:
    home = SCRATCH / "ollama"
    if not home.is_dir():
        if shutil.which("zstd") is None:
            run("apt-get", "update", "-qq")  # the list of packages can be empty
            must("apt-get", "install", "-y", "-qq", "zstd")
        archive, found = SCRATCH / "ollama.tar.zst", hashlib.sha256()
        with urlopen(OLLAMA.format(version)) as source, archive.open("wb") as target:
            while block := source.read(1 << 22):
                found.update(block)
                target.write(block)
        if f"sha256:{found.hexdigest()}" != digest:
            raise RuntimeError("the Ollama archive is not the expected one")
        home.mkdir()
        must("tar", "--zstd", "-xf", archive, "-C", home)
        archive.unlink()
    return home / "bin" / "ollama"


def ask(path: str, body: Mapping[str, Any] | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(SERVER + path, data), timeout=1800) as answer:
        return json.loads(answer.read())


@contextmanager
def model_server(server: Mapping[str, Any], model: str) -> Iterator[None]:
    """Ollama with this one model, loaded and ready. Afterwards the model's files are deleted."""
    ollama = install_ollama(str(server["ollama"]), server["archive"])
    models = SCRATCH / "models"
    environment = os.environ | {
        "OLLAMA_MODELS": str(models),
        "OLLAMA_NUM_PARALLEL": "1",
        "OLLAMA_KEEP_ALIVE": "-1",
    }
    with (SCRATCH / "ollama.log").open("a", encoding="utf-8") as log:
        process = subprocess.Popen([ollama, "serve"], env=environment, stdout=log, stderr=log)
    try:
        for _ in range(60):
            try:
                ask("/api/version")
                break
            except OSError:
                time.sleep(1)
        modelfile = ROOT / server["modelfile"]
        began, source = time.monotonic(), base_model(modelfile.read_text(encoding="utf-8"))
        say(f"downloading {source}")
        ask("/api/pull", {"model": source, "stream": False})
        weights = str(server["weights"]).replace(":", "-")
        if not (models / "blobs" / weights).is_file():
            raise RuntimeError(f"{source} has other weights than the config expects")
        must(ollama, "create", model, "-f", modelfile, env=environment)
        say(f"{source} is here after {time.monotonic() - began:.0f} s")
        question = {"model": model, "prompt": "Say hello.", "stream": False}
        answer = ask("/api/generate", question | {"options": {"num_predict": 20}})
        loaded = ask("/api/ps")["models"][0]
        say(
            f"loaded in {answer['load_duration'] / 1e9:.0f} s, "
            f"{100 * loaded['size_vram'] / loaded['size']:.0f}% on the graphics cards"
        )
        yield
    finally:
        process.terminate()
        process.wait(60)
        shutil.rmtree(models, ignore_errors=True)


def base_model(modelfile: str) -> str:
    return next(line.split()[1] for line in modelfile.splitlines() if line.startswith("FROM "))


def run_config(path: Path, agent: Path, hours: float) -> int:
    config = load_config(path)
    (route,) = config.params["relay"]["routes"].values()
    pilot = (sys.executable, PILOT, "--config", path)
    with model_server(config.params["server"], route["model"]):
        code = run(*pilot, "--no-docker", agent, "--hours", f"{hours:.2f}", "start")
    run(*pilot, "report")
    return code


def pack(configs: Sequence[Path]) -> Path:
    """Everything that belongs to these configs, in one file."""
    box = SCRATCH / "box"
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir()
    for path in configs:
        name = load_config(path).name
        for kind in ("runs", "results"):
            if (source := ROOT / kind / name).is_dir():
                shutil.copytree(source, box / kind / name)
    for name in ("machine.json", "kaggle.log", "ollama.log"):
        if (source := SCRATCH / name).is_file():
            shutil.copyfile(source, box / name)
    return Path(shutil.make_archive(str(RESULTS / "memauthy-results"), "zip", box))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("configs", type=Path, nargs="+")
    parser.add_argument("--hours", type=float, required=True, help="start no task after this time")
    args = parser.parse_args()
    end = time.monotonic() + args.hours * 3600
    SCRATCH.mkdir(parents=True, exist_ok=True)
    (SCRATCH / "machine.json").write_text(json.dumps(about := machine(), indent=2) + "\n")
    say(f"machine: {json.dumps(about)}")
    failed = []
    try:
        if not about["gpus"]:
            raise RuntimeError("no graphics card: set Accelerator to GPU T4 x2")
        agent = install_agent()
        for path in args.configs:
            say(f"=== {path.stem}")
            try:
                if code := run_config(path, agent, (end - time.monotonic()) / 3600):
                    failed.append(f"{path.stem} (code {code})")
            except Exception:
                failed.append(path.stem)
                say(traceback.format_exc())
            pack(args.configs)
    except Exception:
        failed.append("installation")
        say(traceback.format_exc())
    say(f"NOT FINISHED: {', '.join(failed)}" if failed else "ALL FINISHED")
    print(f"download this file: {pack(args.configs)}")
    return 0  # Kaggle keeps no files of a notebook that fails


if __name__ == "__main__":
    raise SystemExit(main())
