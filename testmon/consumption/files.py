"""Explicit file dependencies for tests that read data outside Python coverage."""

import json
import os
import stat
import subprocess
from contextvars import ContextVar
from fnmatch import fnmatchcase
from hashlib import sha256
from inspect import currentframe
from pathlib import Path
from testmon.consumption.observed import FileSnapshot, observe_json_property
from testmon.package_inputs import PACKAGE_PREFIX, package_identity


LEGACY_FILE_INPUT_PREFIX = "@testmon-file:"


FILE_INPUT_PREFIX = "@testmon-file-v2:"


JSON_PROPERTY_PREFIX = "@testmon-json-property-v1:"


projected_open: ContextVar[str | None] = ContextVar(
    "testmon_projected_open", default=None
)


FileInputs = dict[str, str | None]


FileInputScope = tuple[Path, FileInputs]


collect_import_inputs: ContextVar[dict[str, FileInputs] | None] = ContextVar(
    "testmon_collect_import_inputs", default=None
)


class _ActiveFileInputs:
    """Share pytest's current scope with threads in the same worker process."""

    def __init__(self) -> None:
        self._scope: FileInputScope | None = None

    def get(self) -> FileInputScope | None:
        return self._scope

    def set(self, scope: FileInputScope | None) -> FileInputScope | None:
        previous = self._scope
        self._scope = scope
        return previous

    def reset(self, previous: FileInputScope | None) -> None:
        self._scope = previous


active_files = _ActiveFileInputs()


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
        record_input(observed, FILE_INPUT_PREFIX + "/", None)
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


def read_json_property(path: str | Path, key: str, default=None):
    """Read an observed JSON property using dictionary get semantics."""
    target = Path(os.path.abspath(path))
    scope = active_files.get()
    if (
        scope is None
        or not target.is_relative_to(scope[0])
        or not _inside(target, scope[0])
    ):
        return json.loads(target.read_bytes()).get(key, default)
    root, observed = scope
    relative = target.relative_to(root).as_posix()
    token = projected_open.set(str(target))
    try:
        data = target.read_bytes()
    except OSError:
        record_input(
            observed,
            FILE_INPUT_PREFIX + relative,
            file_identity(root, FILE_INPUT_PREFIX + relative),
        )
        raise
    finally:
        projected_open.reset(token)
    try:
        result = json.loads(data).get(key, default)
        name = JSON_PROPERTY_PREFIX + json.dumps(
            [relative, key, default], separators=(",", ":")
        )
        property_value = observe_json_property(
            FileSnapshot(relative, data), key, default
        )
        if property_value is not None:
            record_input(observed, name, property_value)
        else:
            record_input(observed, FILE_INPUT_PREFIX + relative, _identity(data))
        return result
    except (AttributeError, ValueError, TypeError):
        record_input(observed, FILE_INPUT_PREFIX + relative, _identity(data))
        raise


DIRECTORY_INPUT_PREFIX = "@testmon-glob:"


GIT_PATHS_INPUT_PREFIX = "@testmon-git-paths-v2:"


CONTENTS_V1 = "contents-v1"


_git_query: ContextVar[tuple[tuple[str, ...], str] | None] = ContextVar(
    "testmon_git_query", default=None
)


def is_explicit_input(name: str) -> bool:
    return name.startswith(
        (
            FILE_INPUT_PREFIX,
            LEGACY_FILE_INPUT_PREFIX,
            DIRECTORY_INPUT_PREFIX,
            GIT_PATHS_INPUT_PREFIX,
            JSON_PROPERTY_PREFIX,
            PACKAGE_PREFIX,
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

    entries: list[tuple[str, int, str | int]] = []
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


def _merge_input(observed: FileInputs, name: str, identity: str | None) -> None:
    if observed.setdefault(name, identity) != identity:
        # No single input identity describes both reads.
        observed[name] = None


def record_input(observed: FileInputs, name: str, identity: str | None) -> None:
    _merge_input(observed, name, identity)
    modules = collect_import_inputs.get()
    if modules is None:
        return
    scope = active_files.get()
    if scope is None:
        return
    root, _ = scope
    frame = currentframe()
    while frame is not None:
        if frame.f_code.co_name == "<module>":
            path = Path(frame.f_code.co_filename)
            if path.suffix == ".py" and path.is_relative_to(root):
                module = path.relative_to(root).as_posix()
                _merge_input(modules.setdefault(module, {}), name, identity)
                return
        frame = frame.f_back


def glob_paths(directory: str | Path, pattern: str) -> list[Path]:
    """List matching direct children and record their names and kinds for selection."""
    return _tracked_glob(directory, pattern, active_files.get(), contents=False)


def record_directory_scan(directory: Path, scope: FileInputScope) -> None:
    """Record an audited directory enumeration in its original test scope."""
    _ = _tracked_glob(directory, "*", scope, contents=False)


def record_file_glob(directory: str | Path, pattern: str) -> None:
    """Record the contents and names of matching regular files as one dependency."""
    scope = active_files.get()
    if scope is not None:
        _ = _tracked_glob(directory, pattern, scope, contents=True)


def _tracked_glob(
    directory: str | Path, pattern: str, scope: FileInputScope | None, *, contents: bool
) -> list[Path]:
    _check_pattern(pattern)
    path = Path(directory)
    if scope is None:
        return _matches(path, pattern)[0]
    root, observed = scope
    lexical = Path(os.path.abspath(path))
    if not lexical.is_relative_to(root) or not _inside(lexical, root):
        record_input(observed, FILE_INPUT_PREFIX + "/", None)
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


def _git_tracked_names(
    directory: Path, pathspecs: tuple[str, ...], *, record_observation: bool = False
) -> bytes:
    command = ("git", "-c", "core.fsmonitor=false", "ls-files", "-z", "--", *pathspecs)
    cwd = os.fspath(directory)
    token = _git_query.set((command, cwd) if record_observation else None)
    try:
        return subprocess.check_output(command, cwd=cwd, timeout=5)
    finally:
        _git_query.reset(token)


def is_tracked_git_io(event: str, args: tuple[object, ...]) -> bool:
    """Recognize only the explicit Git query and the stdout pipe it creates."""
    query = _git_query.get()
    if query is None:
        return False
    command, cwd = query
    if event == "subprocess.Popen":
        if os.name == "nt":
            return args == (None, subprocess.list2cmdline(command), cwd, None)
        return args == ("git", list(command), cwd, None)
    if event != "open" or not isinstance(args[0], int):
        return False
    frame = currentframe()
    audit = frame.f_back if frame is not None else None
    caller = audit.f_back if audit is not None else None
    del frame, audit
    return (
        caller is not None
        and caller.f_globals.get("__name__") == "subprocess"
        and caller.f_code.co_name == "__init__"
        and caller.f_locals.get("args") == command
        and caller.f_locals.get("cwd") == cwd
        and caller.f_locals.get("stdout") == subprocess.PIPE
        and caller.f_locals.get("c2pread") == args[0]
    )


def git_tracked_paths(directory: Path, *pathspecs: str) -> list[Path]:
    """Read Git's matching tracked paths and record membership for selection."""
    lexical = Path(os.path.abspath(directory))
    scope = active_files.get()
    name, identity = FILE_INPUT_PREFIX + "/", None
    try:
        raw = _git_tracked_names(
            lexical, pathspecs, record_observation=scope is not None
        )
        if scope is not None:
            root, _ = scope
            if lexical.is_relative_to(root) and _inside(lexical, root):
                fields = (lexical.relative_to(root).as_posix(), pathspecs)
                name = GIT_PATHS_INPUT_PREFIX + json.dumps(
                    fields, separators=(",", ":")
                )
                identity = _identity(raw)
        return [directory / os.fsdecode(path) for path in raw.split(b"\0") if path]
    finally:
        if scope is not None:
            record_input(scope[1], name, identity)


def _git_paths_identity(root: Path, name: str) -> str | None:
    try:
        relative_name, pathspecs = json.loads(name.removeprefix(GIT_PATHS_INPUT_PREFIX))
        relative = Path(relative_name)
        directory = root / relative
        if (
            not isinstance(pathspecs, list)
            or not all(isinstance(pattern, str) for pattern in pathspecs)
            or relative.is_absolute()
            or ".." in relative.parts
            or not _inside(directory, root)
        ):
            return None
        return _identity(_git_tracked_names(directory, tuple(pathspecs)))
    except (ValueError, TypeError, OSError, subprocess.SubprocessError):
        return None


def input_identity(root: Path, name: str) -> str | None:
    if name.startswith(JSON_PROPERTY_PREFIX):
        try:
            relative, key, default = json.loads(name.removeprefix(JSON_PROPERTY_PREFIX))
            observed = observe_json_property(
                FileSnapshot.read(root, relative), key, default
            )
            return observed
        except (ValueError, TypeError, OSError):
            return None
    if name.startswith(PACKAGE_PREFIX):
        return package_identity(name.removeprefix(PACKAGE_PREFIX))
    if name.startswith(GIT_PATHS_INPUT_PREFIX):
        return _git_paths_identity(root, name)
    if not name.startswith(DIRECTORY_INPUT_PREFIX):
        return file_identity(root, name)
    try:
        fields: object = json.loads(name.removeprefix(DIRECTORY_INPUT_PREFIX))
        if not isinstance(fields, list):
            return None
        relative_name, pattern, *mode = fields
        if (
            not isinstance(relative_name, str)
            or not isinstance(pattern, str)
            or mode not in ([], [CONTENTS_V1])
        ):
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


MISSING = sha256(b"missing").hexdigest()
