"""Run a Python program without internet access: ``python -m memauthy.benchrun.offline program.py``.

For a machine without Docker that is deleted after the run, such as a Kaggle notebook (ADR-0031).
The program can connect to this machine only, because it has to reach the relay. What it starts,
such as the shell commands of an agent, cannot open any connection: the kernel refuses it (seccomp).
This needs no special rights, but Linux on x86-64.

``--check PORT`` tries all of this, with the relay at this port.
"""

from __future__ import annotations

import ctypes
import json
import os
import runpy
import socket
import struct
import subprocess
import sys
from typing import Any

LOCAL = ("127.0.0.1", "localhost")
LAUNCHER = (sys.executable, "-I", os.path.abspath(__file__), "--exec")
UNREACHABLE = 101  # "Network is unreachable", as in a container without a network

# Rules for system calls in the kernel's own language: what to do, how many rules to skip if it
# holds and if not, and a value.
_LOAD, _EQUAL, _AT_LEAST, _RETURN = 0x20, 0x15, 0x35, 0x06
_X86_64, _OTHER_CALLS, _SOCKET, _IO_URING_SETUP = 0xC000003E, 0x40000000, 41, 425
_ALLOW, _REFUSE = 0x7FFF0000, 0x00050000 | UNREACHABLE
_RULES = (
    (_LOAD, 0, 0, 4),  # the kind of processor
    (_EQUAL, 0, 5, _X86_64),
    (_LOAD, 0, 0, 0),  # the number of the system call
    (_AT_LEAST, 3, 0, _OTHER_CALLS),
    (_EQUAL, 2, 0, _SOCKET),
    (_EQUAL, 1, 0, _IO_URING_SETUP),  # another way to open a socket
    (_RETURN, 0, 0, _ALLOW),
    (_RETURN, 0, 0, _REFUSE),
)


def refuse_network() -> None:
    """From now on, neither this process nor anything that it starts can open a connection."""
    rules = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *rule) for rule in _RULES))
    program = ctypes.create_string_buffer(struct.pack("HP", len(_RULES), ctypes.addressof(rules)))
    libc = ctypes.CDLL(None, use_errno=True)
    zero, one, filter_mode = ctypes.c_ulong(0), ctypes.c_ulong(1), ctypes.c_ulong(2)
    no_new_privileges, seccomp = 38, 22
    if libc.prctl(no_new_privileges, one, zero, zero, zero) or libc.prctl(
        seccomp, filter_mode, program
    ):
        raise OSError(ctypes.get_errno(), "the kernel does not accept the rules")


class _Filtered(subprocess.Popen[Any]):
    """Starts every program behind the filter."""

    def __init__(
        self, args: Any, *rest: Any, shell: bool = False, executable: Any = None, **options: Any
    ) -> None:
        if shell:
            command = [executable or "/bin/sh", "-c", args]
        else:
            command = [args] if isinstance(args, str) else list(args)
            command[0] = executable or command[0]
        super().__init__([*LAUNCHER, *command], *rest, **options)


def _watch(event: str, args: tuple[Any, ...]) -> None:
    """Python reports these actions before it does them. An exception here prevents them."""
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        if isinstance(args[1], tuple) and args[1][0] not in LOCAL:
            raise OSError(UNREACHABLE, "Network is unreachable")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if args[0] not in LOCAL:
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
    elif event == "subprocess.Popen":
        if tuple(args[1][: len(LAUNCHER)]) != LAUNCHER:
            raise PermissionError("a program would start without the filter")
    elif event in ("os.system", "os.exec", "os.posix_spawn", "os.spawn", "pty.spawn"):
        raise PermissionError("a program would start without the filter")


def go_offline() -> None:
    """Restrict this process. There is no way back."""
    subprocess.Popen = _Filtered  # type: ignore[misc]
    sys.addaudithook(_watch)


def check(port: int) -> dict[str, bool]:
    """What has to hold before an agent starts. Call it after :func:`go_offline`."""

    def opens(host: str, port: int) -> bool:
        try:
            socket.create_connection((host, port), 5).close()
        except OSError:
            return False
        return True

    def child_opens(host: str, port: int) -> bool:
        code = "import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 5)"
        command = [sys.executable, "-c", code, host, str(port)]
        return subprocess.run(command, stderr=subprocess.DEVNULL).returncode == 0

    return {
        "the program reaches the relay": opens("127.0.0.1", port),
        "the program reaches nothing else": not opens("1.1.1.1", 443)
        and not opens("pypi.org", 443),
        "its commands run": subprocess.run("exit 7", shell=True).returncode == 7,
        "its commands reach nothing": not child_opens("1.1.1.1", 443)
        and not child_opens("127.0.0.1", port),
    }


def main(arguments: list[str]) -> int:
    if arguments[0] == "--exec":
        refuse_network()
        os.execvp(arguments[1], arguments[1:])
    go_offline()
    if arguments[0] == "--check":
        results = check(int(arguments[1]))
        print(json.dumps(results))
        return 0 if all(results.values()) else 1
    sys.argv, sys.path[0] = arguments, os.path.dirname(arguments[0])
    runpy.run_path(arguments[0], run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
