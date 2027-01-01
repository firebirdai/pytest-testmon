"""The file trace: strace attached to this process and everything it creates."""

import ctypes
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# `--seccomp-bpf` is left out: strace does not apply it to an attached process.
_EVENTS = "trace=%file,%process,%network,getdents64"
_NONE = "no file trace"
_SET_PTRACER = 0x59616D61
_ANY = ctypes.c_ulong(-1)


@dataclass
class Tracer:
    """One running strace and its output directory: constant."""

    process: subprocess.Popen[bytes]
    directory: Path

    @staticmethod
    def attach() -> "Tracer | str":
        """A tracer on this process, or why there is none."""
        strace = shutil.which("strace")
        if not sys.platform.startswith("linux") or strace is None:
            return _NONE
        libc = ctypes.CDLL(None)
        libc.prctl(_SET_PTRACER, _ANY, 0, 0, 0)
        directory = Path(tempfile.mkdtemp(prefix="testtorrent-"))
        command = [strace, "-f", "-y", "-e", _EVENTS, "-o", str(directory / "trace")]
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                [*command, "-p", str(os.getpid())], stderr=errors
            )
            deadline = time.monotonic() + 10
            # pread, sleep and wait are not file calls, so waiting leaves nothing consumed.
            while b"attached" not in os.pread(errors.fileno(), 4096, 0):
                if process.poll() is not None or time.monotonic() > deadline:
                    process.kill()
                    process.wait()
                    shutil.rmtree(directory, ignore_errors=True)
                    return _NONE
                time.sleep(0.002)
        libc.prctl(_SET_PTRACER, ctypes.c_ulong(0), 0, 0, 0)
        return Tracer(process, directory)

    def detach(self) -> Path | None:
        """Stop tracing; the trace file is complete on return, or None when strace had already left."""
        if self.process.poll() is not None:
            return None
        self.process.send_signal(signal.SIGINT)
        self.process.wait(timeout=30)
        return self.directory / "trace"

    def discard(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


def unavailable() -> str | None:
    """Attach once to learn whether a file trace is possible."""
    tracer = Tracer.attach()
    if isinstance(tracer, str):
        return tracer
    tracer.detach()
    tracer.discard()
    return None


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
