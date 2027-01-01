"""Binds: what this machine has for a name outside the root."""

import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

# Names every answer consumes, so the plan asks each run to bind them.
ALWAYS_BOUND = (
    "package:cpython",
    # The prover and what it says to the swarm: a fix to either ends every earlier proof.
    "package:testtorrent",
    "package:testtorrent-protocol",
    # Which plugins are installed: one installed later changes no file a test read.
    "package:pytest11-plugins",
    "env:TESTTORRENT_PLATFORM",
    "env:LANG",
    "env:LC_ALL",
    "env:LC_CTYPE",
    "env:TZ",
)
PROTOCOL = 1
# What runs and watches a test, some of it imported before anything watches.
_TOOLS = ("pytest", "pytest-testmon", "coverage", "pluggy")
# The name under which the installed pytest plugins are bound.
PLUGINS = "pytest11-plugins"


def value(slot: str) -> bytes | None:
    """The bytes this machine has for an outside name, or None."""
    kind, _, name = slot.partition(":")
    match kind:
        case "env" if name == "TESTTORRENT_PLATFORM":
            return _platform().encode()
        case "env":
            return os.environb.get(name.encode())
        case "package" if name == "cpython":
            return sys.version.encode()
        case "package" if name == "testtorrent":
            return _prover().encode()
        case "package" if name == "testtorrent-protocol":
            return str(PROTOCOL).encode()
        case "package" if name == PLUGINS:
            found = importlib.metadata.entry_points(group="pytest11")
            rows = sorted(f"{p.name}={p.value} {p.dist.name}=={p.dist.version}" for p in found if p.dist)
            return "\n".join(rows).encode()
        case "package":
            try:
                return importlib.metadata.version(name).encode()
            except importlib.metadata.PackageNotFoundError:
                return None
        case _:
            raise ValueError(f"unknown outside name: {slot}")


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


def _platform() -> str:
    zone = Path("/etc/localtime")
    return " ".join(
        (
            platform.system(),
            platform.machine(),
            *platform.libc_ver(),
            _sha256(zone.read_bytes()) if zone.is_file() else "",
        )
    )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
