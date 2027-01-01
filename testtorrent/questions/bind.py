"""Bind: what this run sees under a name the root cannot answer.

From graph.md, "Names and content":

> **The root cannot answer it.** A left-out file that exists is named but its content is not held: it matches nothing until the run binds it, and its content is bound when it is read. When a test reads a left-out file, the run binds it and counts it in the last line, and when its content changes the next run runs the test again. A path under a left-out directory is neither held nor shown absent: it is bound when read, missing or not, unless it is a file of an installed distribution, which is consumed as its `package:` name. A name outside the directory, `env:` or `package:`, is bound too.
>
> When only `.git`, `__pycache__` or `.pytest_cache` appears in a listed directory, the next run reports the test as answered earlier.
>
> A left-out file may hold secrets: its bind has the keyed digest and it is consumed whole.
"""

import hmac
import json
import os
from hashlib import sha256
from importlib import metadata
from pathlib import Path

from testtorrent.nodes.models import GraphNode, GraphObject
from testtorrent.nodes.name import named
from testtorrent.observe.scope import Answered, Scope, Value, answer, open_scope


def question(slot: str) -> GraphObject:
    """Build the bind question of one name."""
    value = {
        "rule": "bind.process",
        "ruleVersion": "1",
        "phase": "setup",
        "parameters": {"slot": slot},
        "outputs": {"value": "digest"},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": []}))


def bind(slot: str, digest_key: bytes, directory: Path, unnamed: frozenset[str]) -> Answered:
    """Read the name's present value and answer with its keyed digest, or that of its absence."""
    asked = question(slot)
    # What reading the value touches is no dependency of anything: a bind consumes nothing.
    with open_scope(asked):
        value = present(slot, directory, unnamed)
    return answer(asked, Scope(), Value("value", "digest", keyed_digest(value, digest_key)))


def present(slot: str, directory: Path, unnamed: frozenset[str]) -> bytes | None:
    """Give the bytes of what this process has under a name, None when it has nothing."""
    kind, _, name = slot.partition(":")
    if kind == "env":
        found = os.environ.get(name)
        return None if found is None else os.fsencode(found)
    if kind == "package":
        try:
            installed = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            return None
        record = sha256((installed.read_text("RECORD") or "").encode()).hexdigest()
        return _canonical([installed.version, record])
    if kind == "listing":
        names = entries(directory / name, unnamed)
        return None if names is None else _canonical(names)
    path = directory / name
    return path.read_bytes() if path.is_file() else None


def keyed_digest(value: bytes | None, digest_key: bytes) -> str:
    """HMAC the value with the project's key, telling absence from an empty value."""
    return hmac.new(digest_key, b"\x00" if value is None else b"\x01" + value, sha256).hexdigest()


def entries(directory: Path, unnamed: frozenset[str]) -> list[str] | None:
    """List a directory's sorted entry names on disk, None when it is missing."""
    if not directory.is_dir():
        return None
    with os.scandir(directory) as found:
        return sorted(f"{entry.name}/" if entry.is_dir() else entry.name for entry in found if entry.name not in unnamed)


def _canonical(value: list[str]) -> bytes:
    """Write a list of strings as canonical JSON."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
