"""The audit hook (PEP 578) for files and imports, coverage.py for what ran."""

import ast
import builtins
import json
import os
import sys
import tomllib
from contextlib import contextmanager
from importlib.abc import MetaPathFinder
from itertools import count
from pathlib import Path
from types import ModuleType

from coverage import Coverage


def reads_source(frame) -> bool:
    """Whether the import system, not the code under test, is opening a source."""
    while frame.f_code.co_filename.endswith("pathlib.py"):
        frame = frame.f_back
    file = frame.f_code.co_filename
    return file[:1] == "<" or file.endswith(("/assertion/rewrite.py", "tokenize.py"))


class Tracked(dict):
    """A parsed config file that notes which of its keys were looked up."""

    def __init__(self, value, recorder, name):
        super().__init__(value)
        self.recorder, self.name = recorder, name

    def __getitem__(self, key):
        self.recorder.add(f"key:{self.name}#{key}")
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.recorder.add(f"key:{self.name}#{key}")
        return super().get(key, default)

    def __contains__(self, key):
        self.recorder.add(f"key:{self.name}#{key}")
        return super().__contains__(key)

    def whole(method):
        def read(self, *args):
            self.recorder.add(f"file:{self.name}")
            return method(self, *args)

        return read

    __iter__ = whole(dict.__iter__)
    __len__ = whole(dict.__len__)
    keys = whole(dict.keys)
    values = whole(dict.values)
    items = whole(dict.items)


def bodies(path: str) -> list[tuple[range, str]]:
    """The lines of each function or method body, by the name a slot uses."""
    spans = []

    def walk(body, prefix):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                lines = range(node.body[0].lineno, node.end_lineno + 1)
                spans.append((lines, prefix + node.name))
            elif isinstance(node, ast.ClassDef):
                walk(node.body, f"{prefix}{node.name}.")

    try:
        walk(ast.parse(Path(path).read_bytes()).body, "")
    except (OSError, SyntaxError, ValueError):
        pass
    return spans


def watched(recorder, slot: str) -> type:
    """A module type that notes each use of the module, however it was reached."""

    class Watched(ModuleType):
        testtorrent_slot = slot

        def __getattribute__(self, name):
            value = super().__getattribute__(name)
            if not name.startswith("__") and name != "testtorrent_slot":
                recorder.add(slot)
                # ``package.submodule`` is a use of the submodule too.
                if hasattr(type(value), "testtorrent_slot"):
                    recorder.add(type(value).testtorrent_slot)
            return value

    return Watched


class ModuleReads(MetaPathFinder):
    """The one place a module's execution is seen: what it reads belongs to it."""

    def __init__(self, recorder):
        self.recorder = recorder

    def find_spec(self, name, path, target=None):
        later = sys.meta_path[sys.meta_path.index(self) + 1 :]
        for finder in later:
            find = getattr(finder, "find_spec", None)
            if find and (spec := find(name, path, target)):
                break
        else:
            return None
        if spec.origin and spec.has_location and self.recorder.name(spec.origin):
            self.wrap(spec.loader)
        return spec

    def wrap(self, loader) -> None:
        execute = getattr(loader, "exec_module", None)
        if execute is None or getattr(execute, "testtorrent", False):
            return

        def exec_module(module):
            self.recorder.execute(module, execute)

        exec_module.testtorrent = True
        loader.exec_module = exec_module


class Recorder:
    def __init__(self, root: Path):
        self.root = str(Path(root).resolve()) + os.sep
        self.scopes: list[set[str]] = [set()]
        self.labels = [""]
        self.numbers = count()
        self.modules: dict[str, set[str]] = {}
        self.paths: dict[str, str | None] = {}
        self.muted = False
        self.pending: set[str] = set()
        self.ran: dict[str, set[str]] = {}
        self.spans: dict[str, list] = {}
        self.coverage = Coverage(
            data_file=None,
            config_file=False,
            include=[f"{self.root}*"],
            omit=[f"{self.root}.venv/*"],
        )

    def name(self, path) -> str | None:
        """A path as the checkout names it, or None when it is outside."""
        if path not in self.paths:
            full = os.path.abspath(os.fsdecode(path))
            inside = full.startswith(self.root) and "__pycache__" not in full
            own = inside and not full[len(self.root) :].startswith((".git/", ".venv/"))
            self.paths[path] = full[len(self.root) :] if own else None
        return self.paths[path]

    def add(self, slot: str) -> None:
        self.scopes[-1].add(slot)

    @contextmanager
    def reading(self, later=False):
        """The slots read inside this block.

        With ``later``, what ran is left as a marker that ``expand`` resolves:
        reading coverage once for many blocks costs what reading it for one does.
        """
        label = f"testtorrent-{next(self.numbers)}"
        self.scopes.append(set())
        self.labels.append(label)
        self.coverage.switch_context(label)
        try:
            yield self.scopes[-1]
        finally:
            self.labels.pop()
            self.coverage.switch_context(self.labels[-1])
            found = self.scopes.pop()
            # Reading the sources to name their functions is not the test's read.
            self.pending.add(label)
            if later:
                found.add(f"ran:{label}")
            else:
                self._harvest()
                found |= self.ran.pop(label)
            self.scopes[-1] |= found

    def _harvest(self) -> None:
        """Read what ran under every block not yet read, then let coverage forget it.

        A read costs what has run since the last one, not since the process began.
        """
        active = self.labels[1:]
        slots = self._ran(self.pending | set(active))
        for scope, label in zip(self.scopes[1:], active):
            scope |= slots.pop(label)
        self.ran.update(slots)
        self.pending = set()
        self.coverage.get_data().erase()
        self.coverage.switch_context(self.labels[-1])

    def _ran(self, labels: set[str]) -> dict[str, set[str]]:
        """For each label, the modules it ran a line of and the functions entered."""
        # Reading the sources to name their functions is not the test's read.
        self.muted = True
        data = self.coverage.get_data()
        slots: dict[str, set[str]] = {label: set() for label in labels}
        only = next(iter(labels)) if len(labels) == 1 else None
        data.set_query_context(only) if only else data.set_query_contexts(None)
        for path in data.measured_files():
            if (name := self.name(path)) is None:
                continue
            lines: dict[str, set[int]] = {}
            if only:
                if found := data.lines(path):
                    lines[only] = set(found)
            else:
                for line, contexts in data.contexts_by_lineno(path).items():
                    for label in labels.intersection(contexts):
                        lines.setdefault(label, set()).add(line)
            if lines and name not in self.spans:
                self.spans[name] = bodies(path)
            for label, ran in lines.items():
                slots[label].add(f"code:{name}")
                slots[label] |= {
                    f"def:{name}#{function}"
                    for span, function in self.spans[name]
                    if not ran.isdisjoint(span)
                }
        data.set_query_contexts(None)
        self.muted = False
        return slots

    def expand(self, slots: set[str]) -> set[str]:
        """Add to each module a block used what importing that module read."""
        if self.pending:
            self._harvest()
        found, seen, pending = set(), set(), list(slots)
        while pending:
            slot = pending.pop()
            kind, _, name = slot.partition(":")
            if kind == "ran":
                pending.extend(self.ran.get(name, ()))
                continue
            if kind != "module":
                found.add(slot)
            if kind in ("module", "code") and name not in seen:
                seen.add(name)
                found.add(f"code:{name}")
                pending.extend(self.modules.get(name, ()))
        return found

    def execute(self, module, execute) -> None:
        """Run a module's top level, keeping what it reads with the module."""
        name = self.name(module.__file__)
        if name is None:
            return execute(module)
        with self.reading(later=True) as read:
            try:
                execute(module)
            finally:
                self.modules.setdefault(name, set()).update(read - {f"module:{name}"})
                if type(module) is ModuleType:
                    module.__class__ = watched(self, f"module:{name}")
        self.add(f"module:{name}")

    def install(self) -> None:
        self.coverage.start()
        sys.addaudithook(self._audit)
        sys.meta_path.insert(0, ModuleReads(self))
        self._import, builtins.__import__ = builtins.__import__, self._imported
        self._wrap_environment()
        self._wrap_parsers()

    def _imported(self, name, globals=None, locals=None, fromlist=(), level=0):
        """An import statement uses its modules, even one it takes nothing from."""
        module = self._import(name, globals, locals, fromlist, level)
        package = (globals or {}).get("__package__") or ""
        base = package.rsplit(".", level - 1)[0] if level else ""
        full = f"{base}.{name}".strip(".") if level else name
        parts = full.split(".")
        wanted = [".".join(parts[: i + 1]) for i in range(len(parts))]
        wanted += [f"{full}.{item}" for item in fromlist or () if item != "*"]
        for found in map(sys.modules.get, wanted):
            slot = getattr(type(found), "testtorrent_slot", None)
            if slot:
                self.add(slot)
        return module

    def _audit(self, event, args):
        if self.muted:
            return
        if event == "open":
            path, mode = args[0], args[1]
            if not isinstance(path, (str, bytes)) or set(mode or "r") & set("wax+"):
                return
            name = self.name(path)
            if name is None:
                return
            # The import system reading source is recorded as code, not as a file.
            if name.endswith(".py") and reads_source(sys._getframe(1)):
                return
            self.add(f"file:{name}")
        elif event in ("os.listdir", "os.scandir") and isinstance(
            args[0], (str, bytes)
        ):
            caller = sys._getframe(1).f_code.co_filename
            if caller[:1] != "<" and (name := self.name(args[0])) is not None:
                self.add(f"dir:{name}")

    def _wrap_environment(self):
        original, recorder = type(os.environ).__getitem__, self

        def read(environ, key):
            recorder.add(f"env:{key}")
            return original(environ, key)

        type(os.environ).__getitem__ = read

    def _wrap_parsers(self):
        for module in (json, tomllib):
            setattr(module, "load", self._tracking(module.load))

    def _tracking(self, load):
        def parse(handle, *args, **kwargs):
            value = load(handle, *args, **kwargs)
            path = getattr(handle, "name", None)
            name = self.name(path) if isinstance(path, str) else None
            if name is None or not isinstance(value, dict):
                return value
            self.scopes[-1].discard(f"file:{name}")
            return Tracked(value, self, name)

        return parse
