"""Record file reads and flag inputs not represented by a Testmon graph."""

import os
import re
import sys
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from testmon.file_inputs import (
    FILE_INPUT_PREFIX,
    active_files,
    file_identity,
    glob_paths,
    record_input,
)

OPAQUE = FILE_INPUT_PREFIX + "/"
RUNTIME_ROOTS = tuple(
    Path(prefix).resolve() for prefix in {sys.prefix, sys.base_prefix}
)
OPAQUE_EVENTS = frozenset(
    ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "socket.connect")
)
ALWAYS_RUN = re.compile(rb"^\s*#\s*testmon:\s*always-run\b", re.MULTILINE)
reading_input = ContextVar("testmon_reading_input", default=False)
audit_installed = False


@lru_cache(maxsize=4096)
def test_requires_execution(root: Path, name: str) -> bool:
    try:
        return ALWAYS_RUN.search((root / name).read_bytes()) is not None
    except OSError:
        return True


def audit(event: str, args: tuple) -> None:
    if event not in OPAQUE_EVENTS and event not in ("open", "os.listdir", "os.scandir"):
        return
    scope = active_files.get()
    if scope is None or reading_input.get():
        return
    root, observed = scope
    if event in OPAQUE_EVENTS or not isinstance(args[0], (bytes, str, os.PathLike)):
        record_input(observed, OPAQUE, None)
        return
    if event == "open" and (args[2] & os.O_ACCMODE) == os.O_WRONLY:
        return
    path = Path(os.path.abspath(os.fsdecode(args[0])))
    if event == "open" and path.suffix == ".pyc":
        return
    try:
        resolved = path.resolve()
        # The session already keys on its Python and installed dependencies.
        if any(resolved.is_relative_to(runtime) for runtime in RUNTIME_ROOTS):
            return
        if not resolved.is_relative_to(root) or not path.is_relative_to(root):
            record_input(observed, OPAQUE, None)
            return
    except (OSError, RuntimeError, ValueError):
        record_input(observed, OPAQUE, None)
        return

    token = reading_input.set(True)
    try:
        if event == "open":
            name = FILE_INPUT_PREFIX + path.relative_to(root).as_posix()
            record_input(observed, name, file_identity(root, name))
        else:
            glob_paths(path, "*")
    except OSError:
        record_input(observed, OPAQUE, None)
    finally:
        reading_input.reset(token)


def enable_runtime_audit() -> None:
    global audit_installed
    if not audit_installed:
        sys.addaudithook(audit)
        audit_installed = True
