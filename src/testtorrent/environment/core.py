"""The shared part of every fingerprint: one hash of the machine, the packages and the configuration."""

import hashlib
import importlib.metadata
import os
import platform
import sys
from collections.abc import Iterator

# By suffix, so every test runner configuration file is included; other such files only add runs.
_CONFIG_SUFFIXES = (".ini", ".toml", ".cfg")


def environment(project_root: str) -> str:
    """Hash the interpreter, installed distributions, configuration files and conftest.py files."""
    result = hashlib.sha256()

    def add(*parts: str | bytes) -> None:
        result.update(len(parts).to_bytes(8, "big"))
        for part in parts:
            data = part.encode("utf-8", "surrogateescape") if isinstance(part, str) else part
            result.update(len(data).to_bytes(8, "big") + data)

    add(
        "interpreter",
        sys.version,  # includes the build number, date and compiler
        sys.implementation.name,
        str(sys.implementation.cache_tag),
        repr(sys.flags),
        sys.abiflags,
        sys.platform,
        platform.machine(),
    )
    found = sorted((str(d.metadata["Name"]), str(d.version)) for d in importlib.metadata.distributions())
    for name, version in found:
        add("distribution", name, version)
    for relative, path in sorted(_configuration(project_root)):
        try:
            with open(path, "rb") as stream:
                add("file", relative, stream.read())
        except OSError as error:
            add("unreadable", relative, type(error).__name__)
    return result.hexdigest()


def _configuration(root: str) -> Iterator[tuple[str, str]]:
    visited: set[str] = set()
    for directory, names, files in os.walk(root, followlinks=True):
        real = os.path.realpath(directory)
        if real in visited or (directory != root and "pyvenv.cfg" in files):
            names.clear()
            continue
        visited.add(real)
        names[:] = sorted(n for n in names if not n.startswith(".") and n != "node_modules")
        for name in files:
            if name == "conftest.py" or name.endswith(_CONFIG_SUFFIXES):
                path = os.path.join(directory, name)
                yield os.path.relpath(path, root).replace(os.sep, "/"), path
