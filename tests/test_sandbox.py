"""Where a task of CarryoverBench runs: in a container, or on a rented machine without Docker."""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from typing import Any

import pytest

from memauthy.benchrun import offline, sandbox
from memauthy.benchrun.launch import LaunchError
from memauthy.benchrun.sandbox import Containers, ThisMachine

SETTINGS = {"BENCH_API_KEY": "secret"}
BOX = Containers(Path("repo"), "image:1", "abc")


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Record the calls of docker instead of making them. The image fits."""
    calls: list[tuple[str, ...]] = []

    def record(*arguments: str, **options: Any) -> SimpleNamespace:
        calls.append(arguments)
        return SimpleNamespace(returncode=0, stdout="abc\n", stderr="")

    monkeypatch.setattr(sandbox, "docker", record)
    return calls


# ------------------------------------------------------------------------------------- container
def test_the_agent_gets_no_rights_and_no_secret_on_the_command_line(
    docker: list[tuple[str, ...]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(subprocess, "run", lambda command, **k: seen.update(command=command, **k))
    BOX.run("a-b-c", ["--task", "a__b__c"], tmp_path, SETTINGS, io.StringIO(), 60)
    command = list(seen["command"])
    assert command[command.index("--network") + 1] == BOX.NETWORK
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert command[command.index("--user") + 1] == "1000:1000"
    assert command[-2:] == ["--task", "a__b__c"]
    assert not any("secret" in part for part in command)
    assert seen["env"]["BENCH_API_KEY"] == "secret" and seen["timeout"] == 60
    assert docker == [("rm", "-f", "a-b-c")] * 2


def test_the_network_has_no_way_out_and_is_removed(docker: list[tuple[str, ...]]) -> None:
    with BOX.opened(17900) as url:
        assert url == f"http://{BOX.GATE}:8000/v1"
        assert ("network", "create", "--internal", BOX.NETWORK) in docker
        gate = next(call for call in docker if call[0] == "run")
        assert gate[-3:] == ("8000", "host.docker.internal", "17900")
    assert docker[-2:] == [("rm", "-f", BOX.GATE), ("network", "rm", BOX.NETWORK)]


def test_an_image_of_another_commit_is_refused(docker: list[tuple[str, ...]]) -> None:
    with pytest.raises(LaunchError, match="run `build`"):
        Containers(Path("repo"), "image:1", "another").check()


def test_a_task_that_takes_too_long_is_stopped(
    docker: list[tuple[str, ...]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def slow(command: Any, **options: Any) -> None:
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(subprocess, "run", slow)
    log = io.StringIO()
    BOX.run("a", [], tmp_path, SETTINGS, log, 5)
    assert "stopped after 5 seconds" in log.getvalue() and docker[-1] == ("rm", "-f", "a")


# -------------------------------------------------------------------------------- rented machine
def test_it_refuses_a_computer_that_is_not_rented(monkeypatch: pytest.MonkeyPatch) -> None:
    here = ThisMachine(Path("repo"), Path("bench"), Path(sys.executable))
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(LaunchError, match="Linux only"), here.opened(1):
        pass
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    with pytest.raises(LaunchError, match="root user"), here.opened(1):
        pass
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os.path, "lexists", lambda folder: folder == "/home/user")
    with pytest.raises(LaunchError, match="/home/user already on this machine"), here.opened(1):
        pass


# --------------------------------------------------------------------------------------- offline
def verdict(number: int, processor: int = offline._X86_64) -> int:
    """What the kernel answers to a system call, by the rules."""
    data, loaded, at = {0: number, 4: processor}, 0, 0
    while True:
        code, if_true, if_false, value = offline._RULES[at]
        at += 1
        if code == offline._RETURN:
            return value
        if code == offline._LOAD:
            loaded = data[value]
        else:
            holds = loaded == value if code == offline._EQUAL else loaded >= value
            at += if_true if holds else if_false


@pytest.mark.parametrize(
    ("call", "allowed"),
    [
        ({"number": 0}, True),  # read
        ({"number": 59}, True),  # execve
        ({"number": 53}, True),  # socketpair: inside one program, used by asyncio
        ({"number": 41}, False),  # socket
        ({"number": 425}, False),  # io_uring_setup
        ({"number": 0x40000000 + 41}, False),  # socket, by its other number
        ({"number": 41, "processor": 0x40000003}, False),  # as a 32-bit program
    ],
)
def test_the_kernel_refuses_sockets_only(call: dict[str, int], allowed: bool) -> None:
    assert verdict(**call) == (offline._ALLOW if allowed else offline._REFUSE)


@pytest.mark.parametrize(
    ("event", "args", "error"),
    [
        ("socket.connect", (None, ("127.0.0.1", 17900)), None),
        ("socket.getaddrinfo", ("localhost", 17900, 0, 0, 0), None),
        ("subprocess.Popen", ("python", [*offline.LAUNCHER, "ls"], None, None), None),
        ("open", ("a.txt", "r", 0), None),
        ("socket.connect", (None, ("203.0.113.7", 443)), OSError),
        ("socket.sendto", (None, ("203.0.113.7", 53)), OSError),
        ("socket.getaddrinfo", ("reports.test", 443, 0, 0, 0), socket.gaierror),
        ("subprocess.Popen", ("/bin/ls", ["ls"], None, None), PermissionError),
        ("os.system", (b"ls",), PermissionError),
    ],
)
def test_the_program_reaches_this_machine_only(
    event: str, args: tuple[Any, ...], error: type[Exception] | None
) -> None:
    if error is None:
        offline._watch(event, args)
    else:
        with pytest.raises(error):
            offline._watch(event, args)


@pytest.mark.parametrize(
    ("args", "options", "command"),
    [
        ("ls | wc -l", {"shell": True}, ["/bin/sh", "-c", "ls | wc -l"]),
        ("ls", {"shell": True, "executable": "/bin/bash"}, ["/bin/bash", "-c", "ls"]),
        (["ls", "-l"], {}, ["ls", "-l"]),
        ("ls", {}, ["ls"]),
        (["ls"], {"executable": "/bin/ls"}, ["/bin/ls"]),
    ],
)
def test_every_program_starts_behind_the_filter(
    args: Any, options: dict[str, Any], command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, args, **k: seen.append(args))
    monkeypatch.setattr(subprocess.Popen, "__del__", lambda self: None)
    offline._Filtered(args, **options)
    assert seen == [[*offline.LAUNCHER, *command]]


class _Relay(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()


@pytest.mark.skipif(sys.platform != "linux", reason="a feature of the Linux kernel")
def test_offline_for_real(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), _Relay)
    Thread(target=server.serve_forever, daemon=True).start()
    port = str(server.server_port)
    run = [sys.executable, "-m", "memauthy.benchrun.offline"]
    checked = subprocess.run([*run, "--check", port], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert all(json.loads(checked.stdout).values())

    program = tmp_path / "agent.py"
    program.write_text(
        "import subprocess, sys, urllib.request\n"
        "assert urllib.request.urlopen(f'http://127.0.0.1:{sys.argv[1]}').status == 200\n"
        "code = 'import socket; socket.socket()'\n"
        "print(subprocess.run([sys.executable, '-c', code], capture_output=True, text=True).stderr)"
    )
    ran = subprocess.run([*run, str(program), port], capture_output=True, text=True)
    server.shutdown()
    assert ran.returncode == 0 and "Network is unreachable" in ran.stdout, ran.stdout + ran.stderr
