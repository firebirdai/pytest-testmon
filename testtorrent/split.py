"""Binds and splits: what this machine has for a name outside the root, and the names inside a file."""

import ast
import configparser
import hashlib
import importlib.metadata
import json
import os
import platform
import sys
import tomllib
from pathlib import Path

# Names every answer consumes, so the plan asks each run to bind them.
ALWAYS_BOUND = (
    "package:cpython",
    # Which plugins are installed: one installed later changes no file a test read.
    "package:pytest11-plugins",
    "env:TESTTORRENT_PLATFORM",
    "env:LANG",
    "env:LC_ALL",
    "env:LC_CTYPE",
    "env:TZ",
)
# The name under which the installed pytest plugins are bound.
PLUGINS = "pytest11-plugins"
# A module without its function bodies is a part of its file like a function, under CPython's name for it.
MODULE = "python-function:<module>"

def split_python(content: bytes) -> dict[str, str]:
    """One digest per function and one for the module without function bodies."""
    lines = content.splitlines(keepends=True)
    slots: dict[str, str] = {}
    bodies: set[int] = set()

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
                slot = f"python-function:{prefix}{node.name}"
                # A name defined twice digests both definitions.
                source = slots.get(slot, "").encode() + b"".join(
                    lines[first : node.end_lineno]
                )
                slots[slot] = _sha256(source)
                # A one-line function keeps its line, so another one changes the module.
                if node.body[0].lineno > node.lineno:
                    bodies.update(
                        range(node.body[0].lineno - 1, node.end_lineno or node.lineno)
                    )
            elif isinstance(node, ast.ClassDef):
                walk(node.body, f"{prefix}{node.name}.")

    walk(ast.parse(content).body, "")
    rest = b"".join(line for i, line in enumerate(lines) if i not in bodies)
    slots[MODULE] = _sha256(rest)
    return slots


def split_config(content: bytes, format: str) -> dict[str, str]:
    """One digest per key, `config:<section>.<key>`."""
    values: dict[str, object] = {}
    if format == "toml":
        pending: list[tuple[str, object]] = [("", tomllib.loads(content.decode()))]
        while pending:
            key, value = pending.pop()
            if isinstance(value, dict):
                pending.extend(
                    (f"{key}.{k}" if key else k, v) for k, v in value.items()
                )
            else:
                values[key] = value
    else:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(content.decode())
        for section in parser.sections():
            values.update({f"{section}.{k}": v for k, v in parser.items(section)})
    return {
        f"config:{k}": _sha256(json.dumps(v, sort_keys=True, default=str).encode())
        for k, v in values.items()
    }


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
