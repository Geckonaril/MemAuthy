"""Where one task of CarryoverBench runs.

Either in a container (ADR-0030), or without Docker on a machine that is deleted after the run, such
as a Kaggle notebook (ADR-0031). Both give the agent the same folders, a user without rights, and no
way out except to the relay. No name that the agent can see tells about the experiment or the task.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Protocol

from memauthy.benchrun.launch import LaunchError

WORKER = "/work/carryover_worker.py"
HOME, OUT = "/home/user", "/out"  # the only folders that the agent can write to
PYTHONPATH = "/app:/memauthy/src"


class Sandbox(Protocol):
    def opened(self, relay_port: int) -> AbstractContextManager[str]:
        """Prepare it for several tasks. Gives the address of the relay as the agent sees it."""

    def run(
        self,
        name: str,
        arguments: Sequence[str],
        shared: Path,
        settings: Mapping[str, str],
        log: IO[str],
        seconds: float,
    ) -> None:
        """One task in a new home directory. ``shared`` gets what the worker leaves in ``/out``."""


def docker(*arguments: str, **options: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, encoding="utf-8", **options
    )


@dataclass(frozen=True)
class Containers:
    """One new container per task, in a network that leads to the relay and nowhere else."""

    root: Path  # of this repository
    image: str
    commit: str  # of the benchmark that the image has to contain

    LABEL = "memauthy.benchmark"
    NETWORK, GATE, GATE_PORT = "memauthy-carryover", "memauthy-carryover-gate", 8000

    def build(self, benchmark: Path) -> int:
        label = f"{self.LABEL}={self.commit}"
        command = ["docker", "build", "--label", label, "-t", self.image, str(benchmark)]
        return subprocess.run(command).returncode

    def check(self) -> None:
        label = f'{{{{index .Config.Labels "{self.LABEL}"}}}}'
        found = docker("image", "inspect", self.image, "--format", label)
        if found.stdout.strip() != self.commit:
            raise LaunchError(f"image {self.image} is missing or from another commit: run `build`")

    def _sources(self) -> tuple[str, ...]:
        return (
            *("-v", f"{self.root / 'src'}:/memauthy/src:ro"),
            *("-v", f"{self.root / 'experiments'}:/work:ro", "-e", f"PYTHONPATH={PYTHONPATH}"),
        )

    @contextmanager
    def opened(self, relay_port: int) -> Iterator[str]:
        """A network without a way out, and one container that forwards to the relay."""
        self.check()
        self._remove_network()
        forward = ("python", "-m", "memauthy.benchrun.forward", str(self.GATE_PORT))
        target = ("host.docker.internal", str(relay_port))
        gate = ("--name", self.GATE, "--network", self.NETWORK, "--cap-drop", "ALL")
        user = ("--user", "1000:1000")
        steps = (
            ("network", "create", "--internal", self.NETWORK),
            ("run", "-d", "--rm", *gate, *user, *self._sources(), self.image, *forward, *target),
            ("network", "connect", "bridge", self.GATE),
        )
        try:
            for step in steps:
                if (done := docker(*step)).returncode:
                    raise LaunchError(f"docker {step[0]} {step[1]}: {done.stderr.strip()}")
            yield f"http://{self.GATE}:{self.GATE_PORT}/v1"
        finally:
            self._remove_network()

    def _remove_network(self) -> None:
        docker("rm", "-f", self.GATE)
        docker("network", "rm", self.NETWORK)

    def run(
        self,
        name: str,
        arguments: Sequence[str],
        shared: Path,
        settings: Mapping[str, str],
        log: IO[str],
        seconds: float,
    ) -> None:
        command = (
            *("docker", "run", "--rm", "--name", name, "--network", self.NETWORK),
            *("--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "1000:1000"),
            *("--memory", "3g", "--pids-limit", "512", "-e", f"HOME={HOME}"),
            *("--tmpfs", f"{HOME}:uid=1000,gid=1000,mode=755,exec", *self._sources()),
            *(part for key in settings for part in ("-e", key)),  # values from the environment
            *("-v", f"{shared}:{OUT}", self.image, "python", WORKER, *arguments),
        )
        docker("rm", "-f", name)
        try:
            environment = os.environ | settings
            subprocess.run(command, stdout=log, stderr=log, env=environment, timeout=seconds)
        except subprocess.TimeoutExpired:
            log.write(f"\nstopped after {seconds:.0f} seconds\n")
        finally:
            docker("rm", "-f", name)


@dataclass(frozen=True)
class ThisMachine:
    """No container. The benchmark and our code are copied to the paths that they have in one.

    Needs the root user, to start the agent as a user without rights. Therefore it refuses to run
    where one of the folders exists, such as on somebody's own computer.
    """

    root: Path  # of this repository
    benchmark: Path
    python: Path  # an interpreter with the packages of the benchmark's image

    AGENT = 61234  # a user number that nobody on the machine has
    FOLDERS = ("/app", "/memauthy", "/work", OUT, HOME)
    PARTS = ("carryover", "nanobot", "scripts", "runtime_adapters", "docs", "LICENSE")

    @contextmanager
    def opened(self, relay_port: int) -> Iterator[str]:
        if sys.platform != "linux":
            raise LaunchError("without Docker, this runs on Linux only")
        else:
            if os.geteuid() != 0:
                raise LaunchError("without Docker, this needs the root user of a rented machine")
            if taken := [folder for folder in self.FOLDERS if os.path.lexists(folder)]:
                raise LaunchError(
                    f"{', '.join(taken)} already on this machine. Is it a rented one?"
                )
            try:
                for part in self.PARTS:
                    self._copy(self.benchmark / part, Path("/app") / part)
                self._copy(self.root / "src", Path("/memauthy/src"))
                self._copy(self.root / "experiments", Path("/work"))
                self._check(relay_port)
                yield f"http://127.0.0.1:{relay_port}/v1"
            finally:
                for folder in self.FOLDERS:
                    shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        else:
            shutil.copyfile(source, target)

    def _start(self, *arguments: str, **options: Any) -> subprocess.Popen[str]:
        """Start the agent's Python as a user without rights and without internet access."""
        settings = options.pop("settings", {})
        # Nothing of our own environment: on Kaggle it contains keys.
        environment = {
            "PATH": f"{self.python.parent}:/usr/local/bin:/usr/bin:/bin",
            "HOME": HOME,
            "LANG": "C.UTF-8",
            "PYTHONPATH": PYTHONPATH,
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.Popen(
            [str(self.python), "-m", "memauthy.benchrun.offline", *arguments],
            env=environment | settings,
            cwd="/app",
            text=True,
            user=self.AGENT,
            group=self.AGENT,
            extra_groups=[],
            **options,
        )

    def _check(self, relay_port: int) -> None:
        pipe = subprocess.PIPE
        attempt = self._start("--check", str(relay_port), stdout=pipe, stderr=subprocess.STDOUT)
        output, _ = attempt.communicate(timeout=120)
        if attempt.returncode:
            raise LaunchError(f"the agent would not be isolated here: {output.strip()[-600:]}")

    def run(
        self,
        name: str,
        arguments: Sequence[str],
        shared: Path,
        settings: Mapping[str, str],
        log: IO[str],
        seconds: float,
    ) -> None:
        if sys.platform != "linux":
            raise LaunchError("without Docker, this runs on Linux only")
        else:
            for folder in (HOME, OUT):
                shutil.rmtree(folder, ignore_errors=True)
                os.makedirs(folder)
                os.chown(folder, self.AGENT, self.AGENT)
            process = self._start(WORKER, *arguments, stdout=log, stderr=log, settings=settings)
            try:
                process.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                log.write(f"\nstopped after {seconds:.0f} seconds\n")
            finally:
                self._end_everything_of_the_agent()
                process.wait()
            for path in Path(OUT).iterdir():
                shutil.copyfile(path, shared / path.name)

    def _end_everything_of_the_agent(self) -> None:
        """A command of the agent can go on after the worker has ended."""
        if sys.platform == "linux":
            for entry in Path("/proc").iterdir():
                try:
                    if entry.name.isdigit() and entry.stat().st_uid == self.AGENT:
                        os.kill(int(entry.name), 9)
                except (FileNotFoundError, ProcessLookupError):
                    continue  # ended by itself
