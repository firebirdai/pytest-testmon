"""The file trace: the whole prover runs under strace, and each watch reads its own part of the log."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# Only what a consumed name or a refusal comes from: names, programs and processes, peers, listings.
# Every other call runs unstopped.
_EVENTS = "trace=%file,execve,execveat,clone,clone3,fork,vfork,connect,sendto,sendmsg,sendmmsg,getdents64"
_NONE = "no file trace"
# Where strace writes, handed across the one re-execution; taken out of the environment at once.
_HANDED = "TESTTORRENT_TRACE"
_LINE = re.compile(r"\s*([0-9]+)\s+(.*)")
_BORN = re.compile(r"(?:(?:clone3?|fork|vfork)\(|<\.\.\. (?:clone3?|fork|vfork) resumed>).*= ([1-9][0-9]*)")

_log: Path | None = None


def under_trace() -> None:
    """Run this same command again under strace; return at once where that is not possible.

    strace filters system calls in the kernel only for a program it starts (`--seccomp-bpf` does nothing
    for an attached one), and without the filter every system call of every thread stops the program.
    """
    global _log
    handed = os.environ.pop(_HANDED, None)
    if handed is not None:
        _log = Path(handed)
        return
    strace = shutil.which("strace")
    if not sys.platform.startswith("linux") or strace is None:
        return
    command = [strace, "-f", "--seccomp-bpf", "-y", "-e", _EVENTS]
    if subprocess.run([*command, "-o", os.devnull, "true"], capture_output=True).returncode:
        return
    log = Path(tempfile.mkdtemp(prefix="testtorrent-")) / "trace"
    sys.stdout.flush()
    # `-D`: strace stands aside, so the swarm's child is still this program.
    os.execve(strace, [*command, "-D", "-o", str(log), *sys.orig_argv], {**os.environ, _HANDED: str(log)})


def own() -> list[str]:
    """The log's directory: read by the watch itself, and no input of anything."""
    return [] if _log is None else [str(_log.parent)]


def forget() -> None:
    """Remove the log when the prover leaves."""
    if _log is not None:
        shutil.rmtree(_log.parent, ignore_errors=True)


@dataclass
class Tracer:
    """Where one watch began in the log, and its own directory: constant."""

    log: Path
    offset: int
    directory: Path

    @staticmethod
    def attach() -> "Tracer | str":
        """A view of what this process does from now on, or why there is none."""
        if _log is None or not _traced():
            return _NONE
        return Tracer(_log, _log.stat().st_size, Path(tempfile.mkdtemp(prefix="testtorrent-")))

    def detach(self) -> Path | None:
        """The lines of this process and all it started since; None when strace had already left."""
        if not _traced():
            return None
        with self.log.open("rb") as log:
            log.seek(self.offset)
            # strace writes a call's line before it lets the caller go on.
            text = log.read().decode(errors="replace")
        lines = [(found[1], found[2], line) for line in text.split("\n") if (found := _LINE.match(line))]
        born: dict[str, list[str]] = {}
        for pid, call, _ in lines:
            child = _BORN.match(call)
            if child:
                born.setdefault(pid, []).append(child[1])
        ours, more = set(), [str(os.getpid())]
        while more:
            pid = more.pop()
            if pid not in ours:
                ours.add(pid)
                more += born.get(pid, [])
        own = self.directory / "trace"
        own.write_text("".join(f"{line}\n" for pid, _, line in lines if pid in ours), errors="replace")
        return own

    def discard(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


def _traced() -> bool:
    status = Path("/proc/self/status").read_text()
    return "TracerPid:\t0\n" not in status


def unavailable() -> str | None:
    """Why there is no file trace, or None."""
    return None if _log is not None and _traced() else _NONE


def alive() -> frozenset[str]:
    """Threads and child processes of this process."""
    try:
        threads = os.listdir("/proc/self/task")
        found = {f"thread {thread}" for thread in threads}
        for thread in threads:
            children = Path(f"/proc/self/task/{thread}/children").read_text()
            found.update(f"process {child}" for child in children.split())
    except OSError:
        return frozenset()
    return frozenset(found)
