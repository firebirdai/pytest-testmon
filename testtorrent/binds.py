"""Binds: what this machine has for a name outside the root."""

import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

# The one name of everything outside the tree.
ENVIRONMENT = "TESTTORRENT_ENVIRONMENT"
# Names every answer consumes, so the plan asks each run to bind them.
ALWAYS_BOUND = (
    # The prover and what it says to the swarm: a fix to either ends every earlier proof.
    "package:testtorrent",
    "package:testtorrent-protocol",
    f"env:{ENVIRONMENT}",
)
PROTOCOL = 1
# What runs and watches a test.
_TOOLS = ("pytest", "pytest-testmon", "coverage", "pluggy")


def environment(supplied: str, options: Sequence[str]) -> str:
    """The environment's value: what the operator names it, and what is cheap to see of it."""
    rows = [
        supplied,
        sys.version,
        " ".join((platform.system(), platform.machine(), *platform.libc_ver())),
        _sha256("\n".join(_installed()).encode()),
        " ".join((*options, f"-O{sys.flags.optimize}", *sys.warnoptions)),
    ]
    return "\n".join(rows)


def value(slot: str, environment: str) -> bytes | None:
    """The bytes this machine has for an outside name, or None."""
    kind, _, name = slot.partition(":")
    match kind:
        case "env" if name == ENVIRONMENT:
            return environment.encode()
        case "env":
            return os.environb.get(name.encode())
        case "package" if name == "testtorrent":
            return _prover().encode()
        case "package" if name == "testtorrent-protocol":
            return str(PROTOCOL).encode()
        case "package":
            try:
                return importlib.metadata.version(name).encode()
            except importlib.metadata.PackageNotFoundError:
                return None
        case _:
            raise ValueError(f"unknown outside name: {slot}")


def _installed() -> list[str]:
    """Every installed distribution and its version, as stock testmon lists them, patch versions kept."""
    return sorted({f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions()})


@lru_cache(maxsize=1)
def _prover() -> str:
    """The prover's own sources and the tools it runs: no one has to remember to number a fix."""
    sources = sorted(Path(__file__).parent.glob("*.py"))
    rows = [f"{source.name} {_sha256(source.read_bytes())}" for source in sources]
    rows += [f"{tool}=={importlib.metadata.version(tool)}" for tool in _TOOLS]
    strace = shutil.which("strace")
    if strace:
        rows.append(subprocess.run([strace, "-V"], capture_output=True, text=True).stdout.split("\n")[0])
    return "\n".join(rows)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
