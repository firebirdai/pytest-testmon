"""The root: the directory the suite runs in, walked and hashed.

From graph.md, "Names and content":

> The **root** is the directory the suite runs in, as it is on disk when the run starts: a tree of paths and content. A file's digest is the SHA-256 of its bytes. A directory is held as the names of all its entries, a subdirectory's name ending in `/`, and its digest is the SHA-256 of their canonical JSON; the directory the suite runs in is `listing:.`. No version control takes part.
>
> The root **leaves out** the content of paths that would make each run pay for their size. A left-out path is held by its name only:
>
> - what the `testtorrent_exclude` option of pytest's configuration names;
> - virtual environments, which are the directories that hold a `pyvenv.cfg`;
> - what a symbolic link to a directory leads to, so no link is walked. A symbolic link to a file is held with the bytes it reaches.
>
> The directories that tools write for themselves are not named at all: `__pycache__`, `.pytest_cache`, `.git`, `.hg` and `.svn`.

From conversation.md, "Pin":

> `base` is an earlier root this client knows, the last one it opened in this directory, if any: a hint that makes opening a run cost the change, and a wrong hint only costs more.
"""

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path

from testtorrent.nodes.models import GraphObject
from testtorrent.nodes.name import group, input_node, named_only

TOOL_WRITTEN = frozenset({"__pycache__", ".pytest_cache", ".git", ".hg", ".svn"})


@dataclass(frozen=True)
class Revision:
    """A directory as a root: what it holds with content and what it holds by name only."""

    root: GraphObject
    nodes: tuple[GraphObject, ...]
    held: Mapping[str, str]
    left_out: frozenset[str]
    base: str | None
    listed: Mapping[str, str]

    def cannot_answer(self, path: str) -> bool:
        """Say whether a path is left out or lies under a left-out directory."""
        parts = path.split("/")
        return any("/".join(parts[:end]) in self.left_out for end in range(1, len(parts) + 1))


@dataclass
class _Walked:
    """What walking the directory has found so far."""

    held: dict[str, str] = field(default_factory=dict)
    inputs: dict[str, GraphObject] = field(default_factory=dict)
    left_out: set[str] = field(default_factory=set)
    listed: dict[str, str] = field(default_factory=dict)


def revision(directory: Path, exclude: Sequence[str] = ()) -> Revision:
    """Walk the directory and hash every file the root holds."""
    walked = _Walked()
    _walk(walked, directory, "", exclude)
    files = group("files", {slot: node.id for slot, node in walked.inputs.items()})
    top = group("input", {"files": files[0].id})
    nodes = (*top, *files, *walked.inputs.values())
    return Revision(top[0], nodes, walked.held, frozenset(walked.left_out), None, walked.listed)


def excluded(path: str, is_directory: bool, patterns: Sequence[str]) -> bool:
    """Say whether a pattern of testtorrent_exclude names a path."""
    for pattern in patterns:
        if pattern.endswith("/") and not is_directory:
            continue
        trimmed = pattern.strip("/")
        parts = trimmed.split("/") if "/" in trimmed else ["**", trimmed]
        if _matches([part.replace("[", "[[]") for part in parts], path.split("/")):
            return True
    return False


def file_digest(path: Path) -> str:
    """Hash a file's bytes."""
    with path.open("rb") as handle:
        digest = sha256()
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def listing_digest(names: Sequence[str]) -> str:
    """Hash the canonical JSON of a directory's sorted entry names."""
    text = json.dumps(sorted(names), separators=(",", ":"), ensure_ascii=False)
    return sha256(text.encode()).hexdigest()


def earlier_root(directory: Path) -> str | None:
    """Name the last root this client opened in the directory, if it knows one."""
    raise NotImplementedError


def _walk(walked: _Walked, directory: Path, under: str, exclude: Sequence[str]) -> None:
    """Hold one directory by the names of its entries, and what is below it."""
    names: list[str] = []
    with os.scandir(directory / under) as entries:
        for entry in sorted(entries, key=lambda found: found.name):
            if entry.name in TOOL_WRITTEN:
                continue
            path = f"{under}{entry.name}"
            is_directory = entry.is_dir()
            names.append(f"{entry.name}/" if is_directory else entry.name)
            left_out = (
                excluded(path, is_directory, exclude)
                or (is_directory and (entry.is_symlink() or os.path.isfile(f"{entry.path}/pyvenv.cfg")))
                or not (is_directory or entry.is_file())
            )
            if left_out:
                slot = f"{'listing' if is_directory else 'file'}:{path}"
                walked.inputs[slot] = named_only(slot)
                walked.left_out.add(path)
            elif is_directory:
                _walk(walked, directory, f"{path}/", exclude)
            else:
                walked.held[path] = file_digest(directory / path)
                walked.inputs[f"file:{path}"] = input_node(f"file:{path}", walked.held[path])
    slot = f"listing:{under.rstrip('/') or '.'}"
    walked.listed[under.rstrip('/') or '.'] = listing_digest(names)
    walked.inputs[slot] = input_node(slot, walked.listed[under.rstrip('/') or '.'])


def _matches(pattern: list[str], parts: list[str]) -> bool:
    """Match a pattern to a path name by name, `**` taking any number of directories."""
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return any(_matches(pattern[1:], parts[start:]) for start in range(len(parts) + 1))
    return bool(parts) and fnmatchcase(parts[0], pattern[0]) and _matches(pattern[1:], parts[1:])
