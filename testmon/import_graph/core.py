"""The import closure a test depends on, as observed in the running process.

Importing a module runs its module-level code, so every checkout module reached
from a test module, its conftest files or its packages is an input. A module's
function bodies are left to call observation only when nothing that reaches it
can call them while being imported or set up. Anything less certain binds the
whole file.
"""

from __future__ import annotations
import ast
import builtins
import importlib
import json
import os
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable
from functools import cache, cached_property
from pathlib import Path
from testmon.consumption import (
    FILE_INPUT_PREFIX,
    MISSING,
    RUNTIME_ROOTS,
    active_files,
    enable_runtime_audit,
    file_identity,
    record_input,
    recording_imports,
)
from testmon.python_code import is_inert
from testmon.revision import bind_loaded_packages, imported_packages


IMPORT_INPUT_PREFIX = "@testmon-import:"


DYNAMIC_ATTRIBUTES = frozenset(
    (
        "import_module",
        "spec_from_file_location",
        "exec_module",
        "load_module",
        "run_path",
        "run_module",
        "reload",
    )
)


DYNAMIC_CALLS = frozenset(("__import__", "exec", "eval"))


def import_slot(scope: str, kind: str, member: str) -> str:
    return IMPORT_INPUT_PREFIX + json.dumps([scope, kind, member])


def parse_import_slot(slot: str) -> tuple[str, str, str]:
    scope, kind, member = json.loads(slot.removeprefix(IMPORT_INPUT_PREFIX))
    return scope, kind, member


def _dynamic(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in DYNAMIC_ATTRIBUTES:
                return True
            if node.attr == "modules" and getattr(node.value, "id", None) == "sys":
                return True
        elif isinstance(node, ast.Call):
            if getattr(node.func, "id", None) in DYNAMIC_CALLS:
                return True
    return False


class ImportRecorder:
    """Record who imports whom, and which files each module reads while loading."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self._prefix = str(self.root) + os.sep
        self._own = str(Path(__file__).resolve().parents[1]) + os.sep
        self._runtime = tuple(str(path) + os.sep for path in RUNTIME_ROOTS)
        self.edges: defaultdict[str, set[str]] = defaultdict(set)
        self.reads: defaultdict[str, dict[str, str | None]] = defaultdict(dict)
        self.external: set[str] = set()
        self.touched: set[str] | None = None
        self._path = cache(self._checkout_path)
        self.preloaded = frozenset(self.loaded())
        self._restore: list = []

    def _checkout_path(self, filename: str) -> str | None:
        path = os.path.abspath(filename)
        if (
            not path.startswith(self._prefix)
            or path.startswith(self._own)
            or path.startswith(self._runtime)
            or f"{os.sep}site-packages{os.sep}" in path
        ):
            return None
        return path[len(self._prefix) :].replace(os.sep, "/")

    def module_path(self, module: object) -> str | None:
        filename = getattr(module, "__file__", None)
        return self._path(filename) if isinstance(filename, str) else None

    def loaded(self) -> set[str]:
        return {
            path
            for module in tuple(sys.modules.values())
            if (path := self.module_path(module)) is not None
        }

    def install(self) -> None:
        restore_audit = enable_runtime_audit()
        original_import = builtins.__import__
        original_module = importlib.import_module

        def traced_import(name, globals=None, locals=None, fromlist=(), level=0):
            absolute = name
            if level and globals is not None:
                package = globals.get("__package__") or ""
                base = package.rsplit(".", level - 1)[0]
                absolute = f"{base}.{name}" if name else base
            return self._observe(
                lambda: original_import(name, globals, locals, fromlist, level),
                globals,
                absolute,
                fromlist or (),
                whole_package=not fromlist,
            )

        def traced_module(name, package=None):
            caller = sys._getframe(1).f_globals
            absolute = name
            if name.startswith(".") and package:
                level = len(name) - len(name.lstrip("."))
                absolute = f"{package.rsplit('.', level - 1)[0]}.{name[level:]}"
            return self._observe(
                lambda: original_module(name, package),
                caller,
                absolute,
                (),
                whole_package=False,
            )

        builtins.__import__ = traced_import
        importlib.import_module = traced_module

        def restore() -> None:
            builtins.__import__ = original_import
            importlib.import_module = original_module
            restore_audit()

        self._restore.append(restore)

    def restore(self) -> None:
        while self._restore:
            self._restore.pop()()

    def reachable(self, paths: Iterable[str]) -> set[str]:
        """Follow recorded imports, including the packages that contain each one."""
        pending, seen = list(paths), set()
        while pending:
            path = pending.pop()
            if path in seen:
                continue
            seen.add(path)
            pending.extend(self.edges.get(path, ()))
            for parent in Path(path).parents:
                package = (parent / "__init__.py").as_posix()
                if package != path and (self.root / package).is_file():
                    pending.append(package)
        return seen

    def _absent(self, caller, name: str) -> None:
        """Bind the checkout files that would have satisfied a failed import."""
        filename = caller.get("__file__") if caller is not None else None
        importer = self._path(filename) if isinstance(filename, str) else None
        if importer is None:
            return
        scope = active_files.get()
        stem = name.replace(".", "/")
        for entry in {str(self.root), *sys.path}:
            base = Path(entry)
            if not base.is_relative_to(self.root) or "site-packages" in base.parts:
                continue
            for candidate in (base / f"{stem}.py", base / stem / "__init__.py"):
                if candidate.exists():
                    continue
                slot = FILE_INPUT_PREFIX + candidate.relative_to(self.root).as_posix()
                record_input(self.reads[importer], slot, MISSING)
                if scope is not None:
                    record_input(scope[1], slot, MISSING)

    def _namespace(self, module) -> bool:
        if module is None or getattr(module, "__file__", None) is not None:
            return False
        return any(
            Path(entry).is_relative_to(self.root)
            for entry in getattr(module, "__path__", ())
        )

    def _depend_on_packages(self, importer: str, imported: set[str]) -> None:
        """A checkout module that imports an installed package depends on it."""
        scope = active_files.get()
        for module in sorted(imported):
            for slot, identity in imported_packages(module):
                record_input(self.reads[importer], slot, identity)
                if scope is not None:
                    record_input(scope[1], slot, identity)

    def _observe(self, load, caller, name, fromlist, *, whole_package):
        loading = name not in sys.modules
        if loading:
            outer = active_files.get()
            reads = self.reads[name]
            previous = active_files.set((self.root, reads))
            recording = recording_imports.set(True)
            try:
                result = load()
            except ModuleNotFoundError as error:
                self._absent(caller, error.name or name)
                raise
            finally:
                recording_imports.reset(recording)
                active_files.reset(previous)
                bind_loaded_packages(reads)
                if outer is not None:
                    for slot, identity in tuple(reads.items()):
                        record_input(outer[1], slot, identity)
        else:
            result = load()
        module = sys.modules.get(name)
        if hasattr(module, "__path__"):
            for item in fromlist:
                if isinstance(item, str) and item != "*" and not hasattr(module, item):
                    self._absent(caller, f"{name}.{item}")
        parts = name.split(".")
        names = [".".join(parts[:end]) for end in range(1, len(parts) + 1)]
        names += [f"{name}.{item}" for item in fromlist if isinstance(item, str)]
        # `import a.b` binds `a`, so any loaded submodule is reachable through it.
        if whole_package and hasattr(sys.modules.get(parts[0]), "__path__"):
            prefix = parts[0] + "."
            names += [item for item in tuple(sys.modules) if item.startswith(prefix)]
        for imported in names:
            # A namespace package is what is found when no module or package is.
            if self._namespace(sys.modules.get(imported)):
                self._absent(caller, imported)
        targets = set()
        external: set[str] = set()
        for imported in names:
            path = self.module_path(sys.modules.get(imported))
            if path is None:
                external.add(imported)
                continue
            targets.add(path)
            for slot, identity in self.reads.get(imported, {}).items():
                if slot != FILE_INPUT_PREFIX + path:
                    record_input(self.reads[path], slot, identity)
        filename = caller.get("__file__") if caller is not None else None
        importer = self._path(filename) if isinstance(filename, str) else None
        if importer is not None:
            self._depend_on_packages(importer, external)
        if importer is None:
            self.external.update(targets)
        else:
            self.edges[importer].update(targets - {importer})
        if self.touched is not None:
            self.touched.update(targets - {importer})
        return result


class Closure:
    """One consistent view of the recorded graph, taken after collection."""

    def __init__(
        self,
        recorder: ImportRecorder,
        test_modules: Iterable[str],
        plugins: Iterable[object] = (),
    ):
        self.recorder = recorder
        self.root = recorder.root
        self.tests = frozenset(test_modules)
        self.loaded = recorder.loaded()
        self.importers: defaultdict[str, set[str]] = defaultdict(set)
        for importer, targets in recorder.edges.items():
            for target in targets:
                self.importers[target].add(importer)
        self._parsed: dict[str, tuple[bool, bool]] = {}
        # Modules nothing in the checkout asked for can affect any test.
        unattributed = {
            path
            for path in self.loaded
            if not self._entry(path)
            and (path in recorder.external or not self.importers.get(path))
        }
        unattributed.update(recorder.preloaded)
        unattributed.update(
            path
            for plugin in plugins
            if (path := recorder.module_path(plugin)) is not None
            and path.rsplit("/", 1)[-1] != "conftest.py"
        )
        self.shared = self._reachable(unattributed)

    @cached_property
    def tree(self) -> set[str]:
        """Every Python file git would let this checkout import."""
        listed = subprocess.run(
            ["git", "ls-files", "-z", "-co", "--exclude-standard", "--", "*.py"],
            cwd=self.root,
            capture_output=True,
            check=True,
        ).stdout.decode()
        return {
            path for path in listed.split("\0") if path and (self.root / path).is_file()
        }

    def _entry(self, path: str) -> bool:
        """Pytest itself imports these, and each already has a scope of its own."""
        name = path.rsplit("/", 1)[-1]
        return path in self.tests or name in ("conftest.py", "__init__.py")

    def _source(self, path: str) -> tuple[bool, bool]:
        """Whether a module is inert at import, and whether it imports dynamically."""
        if path not in self._parsed:
            try:
                tree = ast.parse((self.root / path).read_bytes())
            except (OSError, SyntaxError, ValueError, RecursionError):
                self._parsed[path] = False, True
            else:
                self._parsed[path] = is_inert(tree), _dynamic(tree)
        return self._parsed[path]

    def _reachable(self, seeds: Iterable[str]) -> set[str]:
        seen = self.recorder.reachable(seeds)
        if any(path.endswith(".py") and self._source(path)[1] for path in seen):
            # The loaded set varies with test selection, so bind the whole tree.
            seen |= self.loaded | self.tree
        return seen

    def _narrowable(self, path: str, eager: set[str], members: set[str]) -> bool:
        """Nothing that reaches this module can call into it before the test does."""
        if path in eager:
            return False
        pending, seen = [path], set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            if not current.endswith(".py") or not self._source(current)[0]:
                return False
            pending.extend(self.importers.get(current, set()) & members)
        return True

    def entries(self, test: str) -> dict[str, str]:
        """Describe one test module's closure as observation slots and identities."""
        scopes: dict[str, set[str]] = {}
        for parent in reversed(Path(test).parents):
            for name in ("conftest.py", "__init__.py"):
                candidate = (parent / name).as_posix()
                if (self.root / candidate).is_file():
                    scopes[candidate] = self._reachable((candidate,))
        if self.shared:
            scopes["unattributed"] = self.shared
        eager = set().union(*scopes.values()) if scopes else set()
        scopes["module"] = self._reachable((test,))
        members = eager | scopes["module"]
        result = {}
        for scope, members in scopes.items():
            for path in sorted(members):
                narrow = self._narrowable(path, eager, members)
                kind = "inert" if narrow else "file"
                result[import_slot(scope, kind, path)] = file_identity(
                    self.root, FILE_INPUT_PREFIX + path
                )
                for slot, identity in sorted(self.recorder.reads.get(path, {}).items()):
                    member = slot.removeprefix(FILE_INPUT_PREFIX)
                    if member not in self.loaded:
                        result[import_slot(scope, "read", slot)] = identity
        return result
