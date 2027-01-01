"""Record file reads and flag inputs not represented by a TestTorrent graph."""

import os
import re
import sys
from collections.abc import Callable
from contextvars import ContextVar
from functools import lru_cache
from inspect import currentframe
from pathlib import Path
from testmon.consumption.files import (
    FILE_INPUT_PREFIX,
    active_files,
    collect_import_inputs,
    file_identity,
    is_tracked_git_io,
    projected_open,
    record_directory_scan,
    record_input,
)
from testmon.package_inputs import PACKAGE_PREFIX
from testmon.read_guard import reading_input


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


opaque_causes: ContextVar[set[str] | None] = ContextVar(
    "testmon_opaque_causes", default=None
)


audit_installed = False


audit_enabled = False


@lru_cache(maxsize=4096)
def test_requires_execution(root: Path, name: str) -> bool:
    try:
        return ALWAYS_RUN.search((root / name).read_bytes()) is not None
    except OSError:
        return True


# Set while the import recorder loads a module.
recording_imports: ContextVar[bool] = ContextVar("testmon_imports", default=False)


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
    # FileFinder lists entire sys.path entries. The resolved import is the input.
    if recording_imports.get():
        return True
    entry = getattr(caller.f_locals.get("self"), "path", None)
    scope = active_files.get()
    if scope and entry in sys.path and not Path(entry).is_relative_to(scope[0]):
        return True
    # Pytest's import of a test module can also trigger FileFinder's directory scan.
    while caller is not None and caller.f_code.co_name != "<module>":
        if (
            caller.f_code.co_name == "import_path"
            and caller.f_globals.get("__name__") == "_pytest.pathlib"
        ):
            return True
        caller = caller.f_back
    return False


def _python_source_loader_read(path: Path) -> bool:
    frame = currentframe()
    audit_frame = frame.f_back if frame is not None else None
    caller = audit_frame.f_back if audit_frame is not None else None
    del frame, audit_frame
    while caller is not None:
        module = caller.f_globals.get("__name__")
        function = caller.f_code.co_name
        if module in IMPORT_LOADERS and function == "get_data":
            loader = caller.f_back
            if (
                loader is None
                or loader.f_code.co_name != "get_code"
                or loader.f_globals.get("__name__") not in IMPORT_LOADERS
            ):
                return False
            if collect_import_inputs.get() is not None:
                return True
            scope = active_files.get()
            name = loader.f_locals.get("fullname")
            if scope and isinstance(name, str) and not path.is_relative_to(scope[0]):
                target = name.partition(".")[0]
                if target not in sys.stdlib_module_names:
                    record_input(scope[1], PACKAGE_PREFIX + target, None)
                return True
            return False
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
        if not is_tracked_git_io(event, args):
            record_opaque(observed, event)
        return
    if event in ("os.listdir", "os.scandir") and _pytest_discovery_scan(event):
        return
    if event == "open":
        flags = args[2]
        if isinstance(flags, int) and flags & os.O_ACCMODE == os.O_WRONLY:
            return
    source = args[0]
    if not isinstance(source, (bytes, str, os.PathLike)):
        if not is_tracked_git_io(event, args):
            record_opaque(observed, f"{event}/descriptor")
        return
    path = Path(os.path.abspath(os.fsdecode(source)))
    if event == "open" and str(path) == projected_open.get():
        return
    if event == "open":
        if path.suffix in (".py", ".pyc") and _python_source_loader_read(path):
            return
        if path.suffix == ".pyc":
            return
    try:
        resolved = path.resolve()
        # The session keys on Python. Installed imports are fingerprinted separately.
        if any(resolved.is_relative_to(runtime) for runtime in RUNTIME_ROOTS):
            return
        if not resolved.is_relative_to(root) or not path.is_relative_to(root):
            record_opaque(observed, f"{event}/outside-checkout")
            return
    except (OSError, RuntimeError, ValueError):
        record_opaque(observed, f"{event}/resolution")
        return

    token = reading_input.set(True)
    try:
        if event == "open":
            name = FILE_INPUT_PREFIX + path.relative_to(root).as_posix()
            record_input(observed, name, file_identity(root, name))
        else:
            record_directory_scan(path, scope)
    except OSError:
        record_opaque(observed, f"{event}/read-error")
    finally:
        reading_input.reset(token)


def record_opaque(observed, cause: str) -> None:
    """Record a scoped unresolved dependency and a path-free diagnostic category."""
    reasons = opaque_causes.get()
    if reasons is not None:
        reasons.add(cause)
    record_input(observed, OPAQUE, None)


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
