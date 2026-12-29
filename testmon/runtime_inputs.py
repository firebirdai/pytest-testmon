"""Record file reads and flag inputs not represented by a Testmon graph."""

import os
import re
import sys
from collections.abc import Callable
from contextvars import ContextVar
from functools import lru_cache
from inspect import currentframe
from pathlib import Path

from testmon.file_inputs import (
    FILE_INPUT_PREFIX,
    active_files,
    collect_import_inputs,
    file_identity,
    record_directory_scan,
    record_input,
)

OPAQUE = FILE_INPUT_PREFIX + "/"
IMPORT_LOADERS = ("importlib._bootstrap_external", "_frozen_importlib_external")
RUNTIME_ROOTS = tuple(
    Path(prefix).resolve() for prefix in {sys.prefix, sys.base_prefix}
)
OPAQUE_EVENTS = frozenset(
    (
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
        "os.fork",
        "os.forkpty",
        "socket.connect",
        "sqlite3.connect",
    )
)
ALWAYS_RUN = re.compile(rb"^\s*#\s*testmon:\s*always-run\b", re.MULTILINE)
reading_input = ContextVar("testmon_reading_input", default=False)
audit_installed = False
audit_enabled = False


@lru_cache(maxsize=4096)
def test_requires_execution(root: Path, name: str) -> bool:
    try:
        return ALWAYS_RUN.search((root / name).read_bytes()) is not None
    except OSError:
        return True


def _pytest_discovery_scan(event: str) -> bool:
    frame = currentframe()
    audit_frame = frame.f_back if frame is not None else None
    caller = audit_frame.f_back if audit_frame is not None else None
    del frame, audit_frame
    if caller is None:
        return False
    module = caller.f_globals.get("__name__")
    if event == "os.scandir":
        return module == "_pytest.pathlib" and caller.f_code.co_name == "scandir"
    if module not in IMPORT_LOADERS or caller.f_code.co_name != "_fill_cache":
        return False
    # Pytest's import of a test module can also trigger FileFinder's directory scan.
    while caller is not None and caller.f_code.co_name != "<module>":
        if (
            caller.f_code.co_name == "import_path"
            and caller.f_globals.get("__name__") == "_pytest.pathlib"
        ):
            return True
        caller = caller.f_back
    return False


def _python_source_loader_read() -> bool:
    frame = currentframe()
    audit_frame = frame.f_back if frame is not None else None
    caller = audit_frame.f_back if audit_frame is not None else None
    del frame, audit_frame
    while caller is not None:
        module = caller.f_globals.get("__name__")
        function = caller.f_code.co_name
        if module in IMPORT_LOADERS and function == "get_data":
            loader = caller.f_back
            return (
                collect_import_inputs.get() is not None
                and loader is not None
                and loader.f_code.co_name == "get_code"
                and loader.f_globals.get("__name__") in IMPORT_LOADERS
            )
        if module == "_pytest.assertion.rewrite" and function == "_rewrite_test":
            return True
        if module == "testmon.process_code" and function == "read_bytes":
            return True
        if not isinstance(module, str) or module.split(".", 1)[0] != "pathlib":
            return False
        caller = caller.f_back
    return False


def audit(event: str, args: tuple[object, ...]) -> None:
    if not audit_enabled:
        return
    if event not in OPAQUE_EVENTS and event not in ("open", "os.listdir", "os.scandir"):
        return
    scope = active_files.get()
    if scope is None or reading_input.get():
        return
    root, observed = scope
    if event in OPAQUE_EVENTS:
        record_input(observed, OPAQUE, None)
        return
    if event in ("os.listdir", "os.scandir") and _pytest_discovery_scan(event):
        return
    if event == "open":
        flags = args[2]
        if isinstance(flags, int) and flags & os.O_ACCMODE == os.O_WRONLY:
            return
    source = args[0]
    if not isinstance(source, (bytes, str, os.PathLike)):
        record_input(observed, OPAQUE, None)
        return
    path = Path(os.path.abspath(os.fsdecode(source)))
    if event == "open":
        if path.suffix == ".pyc" or (
            path.suffix == ".py" and _python_source_loader_read()
        ):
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
            record_directory_scan(path, scope)
    except OSError:
        record_input(observed, OPAQUE, None)
    finally:
        reading_input.reset(token)


def enable_runtime_audit() -> Callable[[], None]:
    """Python keeps audit hooks for process life. Scope recording to this pytest run."""
    global audit_installed, audit_enabled
    if not audit_installed:
        sys.addaudithook(audit)
        audit_installed = True
    previous = audit_enabled
    audit_enabled = True

    def restore() -> None:
        global audit_enabled
        audit_enabled = previous

    return restore
