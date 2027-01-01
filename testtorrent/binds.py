"""Binds: what this machine has for a name outside the root."""

import hashlib
import importlib.metadata
import os
import platform
import shutil
import site
import subprocess
import sys
import sysconfig
from functools import lru_cache
from pathlib import Path

from testtorrent.packages import site_directories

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
    # Every installed distribution, as testmon binds them: an import that fails or a version
    # asked for reads no file of the package that is not there.
    "package:installed",
    # Read by native code of the interpreter and the C library, which asks no mapping.
    "env:OPENSSL_CONF",
    "env:SSL_CERT_FILE",
    "env:SSL_CERT_DIR",
    "env:LD_LIBRARY_PATH",
    "env:LD_PRELOAD",
    "env:GCONV_PATH",
    "env:LOCPATH",
    "env:TZDIR",
    "env:LANGUAGE",
)
# The name of the whole environment, for native code that may have read any of it.
ENVIRONMENT = "*"
PROTOCOL = 1
# What runs and watches a test, some of it imported before anything watches.
_TOOLS = ("pytest", "pytest-testmon", "coverage", "pluggy")
# The name under which the installed pytest plugins are bound.
PLUGINS = "pytest11-plugins"


def value(slot: str, root: Path) -> bytes | None:
    """The bytes this machine has for an outside name, or None."""
    kind, _, name = slot.partition(":")
    match kind:
        case "env" if name == "TESTTORRENT_PLATFORM":
            return _platform().encode()
        case "env" if name == ENVIRONMENT:
            rows = sorted(k + b"=" + v for k, v in os.environb.items() if k != b"PYTEST_CURRENT_TEST")
            return b"\0".join(rows)
        case "env":
            return os.environb.get(name.encode())
        case "package" if name == "cpython":
            return _interpreter().encode()
        case "package" if name == "installed":
            return _installed(root).encode()
        case "package" if name.startswith("system:"):
            return _content(Path(name.removeprefix("system:")))
        case "package" if name.startswith("there:"):
            path = Path(name.removeprefix("there:"))
            return b"directory" if path.is_dir() else b"file" if path.exists() else None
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


def _content(path: Path) -> bytes | None:
    """The digest of a file outside every root, or of the names of a directory there."""
    try:
        if path.is_dir():
            names = sorted(n for n in os.listdir(path) if n != "__pycache__")
            return _sha256(os.fsencode("\0".join(names))).encode()
        return _sha256(path.read_bytes()).encode()
    except OSError:
        return None


@lru_cache(maxsize=1)
def _interpreter() -> str:
    """The version, the executable, its library and every file of the standard library."""
    built = Path(sysconfig.get_config_var("LIBDIR") or "", sysconfig.get_config_var("INSTSONAME") or "")
    rows = [sys.version, *(str(_content(p)) for p in (Path(sys.executable).resolve(), built) if p.is_file())]
    paths = sysconfig.get_paths()
    for top in sorted({paths["stdlib"], paths["platstdlib"]}):
        for directory, names, files in os.walk(top):
            names[:] = sorted(n for n in names if n not in ("__pycache__", "site-packages", "dist-packages"))
            for name in sorted(files):
                path = Path(directory, name)
                rows.append(f"{path.relative_to(top)} {_content(path)}")
    return _sha256("\n".join(rows).encode())


@lru_cache(maxsize=1)
def _installed(root: Path) -> str:
    """Distributions, the names on the package path, and the files there that run before any watch."""
    rows = [f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions()]
    for top in (*site_directories(), site.getusersitepackages()):
        if not os.path.isdir(top):
            continue
        for name in os.listdir(top):
            if name == "__pycache__":
                continue
            rows.append(name)
            if name.endswith(".pth") or name in ("sitecustomize.py", "usercustomize.py"):
                # An editable install names the checkout, which is another path on another machine.
                text = Path(top, name).read_bytes().replace(os.fsencode(str(root)), b"<root>")
                rows.append(f"{name} {_sha256(text)}")
    return _sha256("\n".join(sorted(rows)).encode())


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
