"""Explicit file dependencies for tests that read data outside Python coverage."""

import json
import os
import stat
import subprocess
from contextvars import ContextVar
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path

LEGACY_FILE_INPUT_PREFIX = "@testmon-file:"
FILE_INPUT_PREFIX = "@testmon-file-v2:"
active_files: ContextVar[tuple[Path, dict[str, str | None]] | None] = ContextVar(
    "testmon_active_files", default=None
)


def _identity(data: bytes | None) -> str:
    # Absence is different from an empty file.
    return sha256(b"missing" if data is None else b"file\0" + data).hexdigest()


def _inside(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root)
    except (OSError, RuntimeError):
        return False


def file_identity(root: Path, name: str) -> str | None:
    relative = Path(
        name.removeprefix(FILE_INPUT_PREFIX).removeprefix(LEGACY_FILE_INPUT_PREFIX)
    )
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or not _inside(path, root):
        return None
    try:
        return _identity(path.read_bytes())
    except FileNotFoundError:
        return _identity(None)
    except OSError:
        return None


def read_text(path: str | Path, *, encoding: str = "utf-8") -> str:
    """Read text and record the read or missing file for the current test."""
    target = Path(path)
    scope = active_files.get()
    if scope is None:
        return target.read_text(encoding=encoding)
    root, observed = scope
    lexical = Path(os.path.abspath(target))
    if lexical.is_relative_to(root) and _inside(lexical, root):
        name = FILE_INPUT_PREFIX + lexical.relative_to(root).as_posix()
    else:
        # An input outside the checkout can never authorize a skip.
        observed[FILE_INPUT_PREFIX + "/"] = None
        return target.read_text(encoding=encoding)
    identity = None
    try:
        data = target.read_bytes()
        identity = _identity(data)
        return data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except FileNotFoundError:
        identity = _identity(None)
        raise
    finally:
        record_input(observed, name, identity)


DIRECTORY_INPUT_PREFIX = "@testmon-glob:"
GIT_PATHS_INPUT_PREFIX = "@testmon-git-paths-v1:"
CONTENTS_V1 = "contents-v1"


def is_explicit_input(name: str) -> bool:
    return name.startswith(
        (
            FILE_INPUT_PREFIX,
            LEGACY_FILE_INPUT_PREFIX,
            DIRECTORY_INPUT_PREFIX,
            GIT_PATHS_INPUT_PREFIX,
        )
    )


def _check_pattern(pattern: str) -> None:
    if (
        not pattern
        or any(separator in pattern for separator in ("/", "\\"))
        or "**" in pattern
    ):
        raise ValueError("Use a non-recursive filename pattern for tracked glob inputs")


def _matches(
    directory: Path, pattern: str, *, contents: bool = False
) -> tuple[list[Path], str | None]:
    try:
        paths = sorted(
            path for path in directory.iterdir() if fnmatchcase(path.name, pattern)
        )
    except (FileNotFoundError, NotADirectoryError):
        return [], _identity(None)

    entries = []
    for path in paths:
        try:
            kind = stat.S_IFMT(path.lstat().st_mode)
            if contents:
                if kind != stat.S_IFREG:
                    return paths, None
                entry = (path.name, kind, _identity(path.read_bytes()))
            else:
                target_kind = (
                    stat.S_IFMT(path.stat().st_mode) if stat.S_ISLNK(kind) else kind
                )
                entry = (path.name, kind, target_kind)
        except OSError:
            # The listing and lookup did not describe a single stable snapshot.
            return paths, None
        entries.append(entry)
    return paths, sha256(
        json.dumps(entries, separators=(",", ":")).encode()
    ).hexdigest()


def record_input(
    observed: dict[str, str | None], name: str, identity: str | None
) -> None:
    if observed.setdefault(name, identity) != identity:
        # No single input identity describes both reads.
        observed[name] = None


def glob_paths(directory: str | Path, pattern: str) -> list[Path]:
    """List matching direct children and record their names and kinds for selection."""
    return _tracked_glob(directory, pattern, contents=False)


def record_file_glob(directory: str | Path, pattern: str) -> None:
    """Record the contents and names of matching regular files as one dependency."""
    if active_files.get() is not None:
        _tracked_glob(directory, pattern, contents=True)


def _tracked_glob(directory: str | Path, pattern: str, *, contents: bool) -> list[Path]:
    _check_pattern(pattern)
    path = Path(directory)
    scope = active_files.get()
    if scope is None:
        return _matches(path, pattern)[0]
    root, observed = scope
    lexical = Path(os.path.abspath(path))
    if not lexical.is_relative_to(root) or not _inside(lexical, root):
        observed[FILE_INPUT_PREFIX + "/"] = None
        return _matches(path, pattern)[0]
    fields = [lexical.relative_to(root).as_posix(), pattern]
    if contents:
        fields.append(CONTENTS_V1)
    name = DIRECTORY_INPUT_PREFIX + json.dumps(fields, separators=(",", ":"))
    identity = None
    try:
        entries, identity = _matches(path, pattern, contents=contents)
        return entries
    finally:
        record_input(observed, name, identity)


def _git_tracked_names(directory: Path, pathspecs: tuple[str, ...]) -> bytes:
    return subprocess.check_output(
        ["git", "ls-files", "-z", "--", *pathspecs], cwd=directory, timeout=5
    )


def git_tracked_paths(directory: Path, *pathspecs: str) -> list[Path]:
    """List cached Git paths and track membership in the current Testmon context."""
    paths = _git_tracked_names(directory, pathspecs)
    if scope := active_files.get():
        root, observed = scope
        lexical = Path(os.path.abspath(directory))
        if lexical.is_relative_to(root) and _inside(lexical, root):
            fields = [lexical.relative_to(root).as_posix(), list(pathspecs)]
            name = GIT_PATHS_INPUT_PREFIX + json.dumps(fields, separators=(",", ":"))
            record_input(observed, name, _identity(paths))
        else:
            observed[FILE_INPUT_PREFIX + "/"] = None
    return [directory / os.fsdecode(path) for path in paths.split(b"\0") if path]


def _git_paths_identity(root: Path, name: str) -> str | None:
    try:
        relative_name, pathspecs = json.loads(name.removeprefix(GIT_PATHS_INPUT_PREFIX))
        relative = Path(relative_name)
        if (
            not isinstance(pathspecs, list)
            or not all(isinstance(pathspec, str) for pathspec in pathspecs)
            or relative.is_absolute()
            or ".." in relative.parts
            or not _inside(root / relative, root)
        ):
            return None
        return _identity(_git_tracked_names(root / relative, tuple(pathspecs)))
    except (ValueError, TypeError, OSError, subprocess.SubprocessError):
        return None


def input_identity(root: Path, name: str) -> str | None:
    if name.startswith(GIT_PATHS_INPUT_PREFIX):
        return _git_paths_identity(root, name)
    if not name.startswith(DIRECTORY_INPUT_PREFIX):
        return file_identity(root, name)
    try:
        fields = json.loads(name.removeprefix(DIRECTORY_INPUT_PREFIX))
        if not isinstance(fields, list):
            return None
        relative_name, pattern, *mode = fields
        if mode not in ([], [CONTENTS_V1]):
            return None
        _check_pattern(pattern)
        relative = Path(relative_name)
    except (ValueError, TypeError):
        return None
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or not _inside(path, root):
        return None
    try:
        return _matches(path, pattern, contents=bool(mode))[1]
    except OSError:
        return None


def input_checksums(name: str, identity: str | None) -> list[int] | None:
    if identity is None or name.startswith(LEGACY_FILE_INPUT_PREFIX):
        return None
    # The wire compares sets of integer checksums. Including the byte position
    # preserves the entire digest even though the comparison ignores ordering.
    return [
        (position << 8) | value
        for position, value in enumerate(bytes.fromhex(identity))
    ]
