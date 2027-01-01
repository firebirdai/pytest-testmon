"""The events that are reads, each landing in the innermost open scope.

From graph.md, "Principles":

> **Consume precisely.** A file is a container. What was consumed may be one function, one key, one environment name, one package, or the fact that a name is absent.

From graph.md, "Limits of observation":

> **A check that a path exists** raises no event. A question that calls one consumes `listing:<directory>` for the directory it looked in.
>
> **Fixture set-up and clean-up** are observed through pytest's own hooks for them, and through nothing private where a hook exists.
>
> **Environment names that pytest or the terminal set for the process itself** (`COLUMNS`, `LINES`, `PYTEST_CURRENT_TEST`) are consumed by the question that read them like any other name. When only `COLUMNS` differs between two runs and no test read it, the second run reports every test as answered earlier.

From graph.md, "Names and content":

> A `.toml`, `.ini` or `.cfg` file read through a reader that reports the keys it returned is consumed by key.
>
> When any byte changes in another data file a test read, the next run runs that test again.
"""

import atexit
import builtins
import configparser
import importlib
import importlib.metadata
import importlib.util
import json
import os
import sys
import threading
import tomllib
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import CodeType, FrameType

from testtorrent.observe import memo
from testtorrent.observe.scope import Answered, Scope, outside, pop, push, sink
from testtorrent.observe.seams import Names

# What tools write for themselves, and what belongs to an installed distribution.
_NOT_THE_PROJECT = frozenset({"__pycache__", ".pytest_cache", ".git", ".hg", ".svn", "site-packages", "dist-packages"})
# The plugin's own frames read for the plugin; its two sets of wrappers read for their caller.
_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + os.sep
_WRAPPERS = (os.path.abspath(__file__), os.path.abspath(memo.__file__))
_RUNNERS = (f"{os.sep}_pytest{os.sep}", f"{os.sep}pluggy{os.sep}")
# The settings pytest's collection reads from its configuration file.
_COLLECTION_SETTINGS = (
    "addopts",
    "norecursedirs",
    "python_classes",
    "python_files",
    "python_functions",
    "pythonpath",
    "testpaths",
    "usefixtures",
)
# The file pytest takes its settings from: each candidate, the section they are in, and its format.
_SETTINGS_FILES = (
    ("pytest.ini", "pytest", "ini"),
    (".pytest.ini", "pytest", "ini"),
    ("pyproject.toml", "tool.pytest.ini_options", "toml"),
    ("tox.ini", "pytest", "ini"),
    ("setup.cfg", "tool:pytest", "ini"),
)


class _Process:
    """What one process has seen of its project."""

    def __init__(self) -> None:
        """Start before the reads are installed."""
        self.root = ""
        # The modules of the project that are running their top-level code, and what each ran.
        self.running: dict[str, Scope] = {}
        self.modules: dict[str, Scope] = {}
        self.split_python: Callable[[bytes], Answered] | None = None
        self.split_config: Callable[[bytes, str], Answered] | None = None
        self.imported: Callable[[str, Scope], Answered] | None = None
        self.splits: dict[tuple[str, bytes], tuple[Answered, dict[str, str]]] = {}
        self.imports: dict[str, tuple[str, str, tuple[Answered, ...]]] = {}
        self.given: set[str] = set()
        self.distributions: dict[str, list[str]] | None = None


_SEEN = _Process()
_QUIET = threading.local()


def use(
    split_python: Callable[[bytes], Answered],
    split_config: Callable[[bytes, str], Answered],
    imported: Callable[[str, Scope], Answered],
) -> None:
    """Take the questions whose answers are made here from what was recorded."""
    _SEEN.split_python, _SEEN.split_config, _SEEN.imported = split_python, split_config, imported


@contextmanager
def _quietly() -> Iterator[None]:
    """Keep the reads that looking at a read makes from being reads themselves."""
    before = getattr(_QUIET, "on", False)
    _QUIET.on = True
    try:
        yield
    finally:
        _QUIET.on = before


def _inside(path: object) -> str | None:
    """Name a path relative to the directory, `.` for itself, None when it is not the project's."""
    if not _SEEN.root or not isinstance(path, str | bytes | os.PathLike):
        return None
    full = os.path.abspath(os.fsdecode(path))
    if full + os.sep == _SEEN.root:
        return "."
    if not full.startswith(_SEEN.root):
        return None
    parts = full[len(_SEEN.root) :].split(os.sep)
    return None if _NOT_THE_PROJECT.intersection(parts) else "/".join(parts)


def _source(filename: str) -> str | None:
    """Name the project's Python file that code was compiled from."""
    return None if filename.startswith("<") else _inside(filename)


def _by_project(frame: FrameType | None, through_imports: bool = False) -> bool:
    """Say whether the project asked for this read, and not pytest, the plugin or the import system."""
    while frame is not None:
        filename = frame.f_code.co_filename
        if filename not in _WRAPPERS:
            if filename.startswith(_PLUGIN) or any(part in filename for part in _RUNNERS):
                return False
            if _source(filename) is not None:
                return True
            if not through_imports and (filename.startswith("<frozen importlib") or filename.endswith("linecache.py")):
                return False
        frame = frame.f_back
    return False


def install(directory: Path) -> Scope:
    """Start seeing reads; give the scope of those made while no question is open."""
    if _SEEN.root:
        return outside()
    _SEEN.root = os.path.join(os.path.abspath(directory), "")
    memo.watch_functools()
    # What was loaded before this could not be watched: every question consumes those files whole.
    for module in tuple(sys.modules.values()):
        source = getattr(module, "__file__", None)
        path = _source(source) if source and source.endswith(".py") else None
        if path is not None:
            outside().opened[path] += 1
    _watch_opens_and_listings()
    _watch_looks()
    _watch_environment()
    _watch_imports()
    _watch_configuration()
    _watch_code()
    return outside()


def file_read(path: str) -> None:
    """Consume a file read as data, whole."""
    sink().opened[path] += 1


def config_read(path: str, key: str) -> None:
    """Consume one key of a configuration file."""
    sink().keys.add((path, key))


def directory_looked_in(directory: str) -> None:
    """Consume a directory's listing, also for a check that a path exists."""
    sink().listed.add(directory)


def environment_read(name: str) -> None:
    """Consume an environment name, found or not."""
    sink().environment.add(name)


def package_loaded(distribution: str) -> None:
    """Consume an installed distribution."""
    sink().packages.add(distribution)


def name_executed(path: str, name: str) -> None:
    """Consume a function that ran."""
    sink().executed.add((path, name))


def module_imported(module: str) -> None:
    """Consume a module's import answer, also for a module already loaded."""
    source = getattr(sys.modules.get(module), "__file__", None)
    if not source:
        return
    path = _source(source)
    if path is None:
        parts = Path(source).parts
        if "site-packages" in parts or "dist-packages" in parts:
            for distribution in _distributions().get(module.partition(".")[0], ()):
                package_loaded(distribution)
    elif not path.endswith(".py"):
        file_read(path)
    elif path in _SEEN.running:
        # A cycle: the unfinished module's body, never its import answer.
        if _SEEN.running[path] is not sink():
            name_executed(path, "<module>")
    else:
        sink().imported.add(path)


def _distributions() -> dict[str, list[str]]:
    """Map each top-level module of the installed distributions to them."""
    if _SEEN.distributions is None:
        with _quietly():
            _SEEN.distributions = dict(importlib.metadata.packages_distributions())
    return _SEEN.distributions


def _watch_opens_and_listings() -> None:
    """Take opens for reading and directory listings from the interpreter's audit events."""

    def hear(event: str, arguments: tuple[object, ...]) -> None:
        """Take the opening or listing of something in the directory."""
        if event not in ("open", "os.listdir", "os.scandir") or getattr(_QUIET, "on", False):
            return
        if event == "open":
            path, mode, flags = arguments
            if isinstance(mode, str):
                writing = any(letter in mode for letter in "wax+")
            else:
                writing = isinstance(flags, int) and bool(flags & (os.O_WRONLY | os.O_RDWR))
            found = None if writing else _inside(path)
        else:
            found = _inside("." if arguments[0] is None else arguments[0])
        if found is None or not _by_project(sys._getframe(1)):
            return
        if event == "open":
            file_read(found)
        else:
            directory_looked_in(found)

    sys.addaudithook(hear)


def _watch_looks() -> None:
    """Take a check that a path exists as a look into its directory; it raises no audit event."""

    def watched(original: Callable[..., object]) -> Callable[..., object]:
        """Wrap a check for a path so that it is consumed."""
        def look(path: object, *args: object, **kwargs: object) -> object:
            """Consume the directory looked in, then check."""
            if not getattr(_QUIET, "on", False) and kwargs.get("dir_fd") is None:
                found = _inside(path)
                if found not in (None, ".") and _by_project(sys._getframe(1)):
                    directory_looked_in(found.rpartition("/")[0] or ".")
            return original(path, *args, **kwargs)

        for supported in (os.supports_dir_fd, os.supports_fd, os.supports_follow_symlinks, os.supports_effective_ids):
            if original in supported:
                supported.add(look)
        return look

    os.stat = watched(os.stat)
    os.access = watched(os.access)
    os.path.lexists = watched(os.path.lexists)


def _watch_environment() -> None:
    """Take every lookup of an environment name, found or not."""
    environ = type(os.environ)
    original = environ.__getitem__

    def getitem(mapping: "os._Environ[str]", key: str) -> str:
        """Consume an environment name the project reads."""
        if not getattr(_QUIET, "on", False) and _by_project(sys._getframe(1), through_imports=True):
            environment_read(os.fsdecode(key))
        return original(mapping, key)

    environ.__getitem__ = getitem


def _watch_imports() -> None:
    """Take every import the project's code makes, of a module already loaded too."""
    statement = builtins.__import__
    function = importlib.import_module

    def watched_statement(
        name: str,
        globals: dict[str, object] | None = None,
        locals: object = None,
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> object:
        """Consume what an import statement of the project imports."""
        source = (globals or {}).get("__file__")
        # pytest's assertion rewriting adds this import to every test module; the project did not.
        if not isinstance(source, str) or _source(source) is None or name == "_pytest.assertion.rewrite":
            return statement(name, globals, locals, fromlist, level)
        absolute = name
        if level:
            package = str((globals or {}).get("__package__") or "")
            base = package.rsplit(".", level - 1)[0]
            absolute = f"{base}.{name}" if name else base
        try:
            module = statement(name, globals, locals, fromlist, level)
        except ImportError:
            _import_missed(absolute)
            raise
        _import_made(absolute, fromlist or ())
        return module

    def watched_function(name: str, package: str | None = None) -> object:
        """Consume what `importlib.import_module` imports for the project."""
        source = sys._getframe(1).f_globals.get("__file__")
        if not isinstance(source, str) or _source(source) is None:
            return function(name, package)
        absolute = importlib.util.resolve_name(name, package) if name.startswith(".") else name
        try:
            module = function(name, package)
        except ImportError:
            _import_missed(absolute)
            raise
        _import_made(absolute, ())
        return module

    builtins.__import__ = watched_statement
    importlib.import_module = watched_function


def _import_made(absolute: str, fromlist: Sequence[str]) -> None:
    """Consume what one import named: the module, the packages above it, the submodules taken."""
    parts = absolute.split(".")
    for end in range(1, len(parts) + 1):
        module_imported(".".join(parts[:end]))
    for taken in fromlist:
        if f"{absolute}.{taken}" in sys.modules:
            module_imported(f"{absolute}.{taken}")


def _import_missed(absolute: str) -> None:
    """Consume the absence of the project files that would have answered a failed import."""
    if absolute and absolute.partition(".")[0] not in sys.stdlib_module_names:
        under = absolute.replace(".", "/")
        file_read(f"{under}.py")
        file_read(f"{under}/__init__.py")


class _Keyed(dict[str, object]):
    """A table of a TOML file that records the keys it gives."""

    def __init__(self, table: dict[str, object], path: str, under: tuple[str, ...]) -> None:
        """Watch one table of a configuration file."""
        super().__init__(table)
        self._path, self._under = path, under

    def _key(self, parts: tuple[str, ...]) -> str:
        """Name a key by its path in the file."""
        return ".".join(json.dumps(part) if "." in part else part for part in parts)

    def _whole(self) -> None:
        """Consume the whole table: its members were enumerated or compared."""
        if self._under:
            config_read(self._path, self._key(self._under))
        else:
            file_read(self._path)

    def _given(self, key: str, value: object) -> object:
        """Give a value, watching it when it is a table."""
        parts = (*self._under, key)
        if isinstance(value, dict):
            # Consumed whole only when nothing inside it is asked for.
            sink().tables.add((self._path, self._key(parts)))
            return _Keyed(value, self._path, parts)
        config_read(self._path, self._key(parts))
        return value

    def __getitem__(self, key: str) -> object:
        """Consume the key that is asked for."""
        if not dict.__contains__(self, key):
            config_read(self._path, self._key((*self._under, key)))
        return self._given(key, dict.__getitem__(self, key))

    def get(self, key: str, default: object = None) -> object:
        """Consume the key that is asked for, found or not."""
        if dict.__contains__(self, key):
            return self[key]
        config_read(self._path, self._key((*self._under, key)))
        return default

    def __contains__(self, key: object) -> bool:
        """Consume the key that is looked for."""
        config_read(self._path, self._key((*self._under, str(key))))
        return dict.__contains__(self, key)

    def __iter__(self) -> Iterator[str]:
        """Consume the whole table."""
        self._whole()
        return dict.__iter__(self)

    def __len__(self) -> int:
        """Consume the whole table."""
        self._whole()
        return dict.__len__(self)

    def __eq__(self, other: object) -> bool:
        """Consume the whole table."""
        self._whole()
        return dict.__eq__(self, other)

    __hash__ = None

    def keys(self) -> object:
        """Consume the whole table."""
        self._whole()
        return dict.keys(self)

    def values(self) -> object:
        """Consume the whole table."""
        self._whole()
        return dict.values(self)

    def items(self) -> object:
        """Consume the whole table."""
        self._whole()
        return dict.items(self)

    def copy(self) -> dict[str, object]:
        """Consume the whole table."""
        self._whole()
        return dict(dict.items(self))


def _watch_configuration() -> None:
    """Make tomllib and configparser report the keys they return."""
    load = tomllib.load
    read_ini = configparser.RawConfigParser._read
    get = configparser.RawConfigParser.get

    def keyed_load(fp: object, /, **options: object) -> dict[str, object]:
        """Load a TOML file with its keys watched."""
        table = load(fp, **options)
        path = _inside(getattr(fp, "name", None))
        if path is None or not path.endswith(".toml") or not _by_project(sys._getframe(1)):
            return table
        sink().keyed[path] += 1
        return _Keyed(table, path, ())

    def keyed_read(parser: configparser.RawConfigParser, fp: object, fpname: str) -> object:
        """Note that a configuration file was read by key."""
        path = _inside(fpname)
        if path is not None and path.endswith((".ini", ".cfg")) and _by_project(sys._getframe(1)):
            sink().keyed[path] += 1
            parser._testtorrent_paths = (*getattr(parser, "_testtorrent_paths", ()), path)
        return read_ini(parser, fp, fpname)

    def keyed_get(parser: configparser.RawConfigParser, section: str, option: str, **options: object) -> object:
        """Consume one option of a section."""
        for path in getattr(parser, "_testtorrent_paths", ()):
            config_read(path, f"{section}.{parser.optionxform(option)}")
        return get(parser, section, option, **options)

    def whole(original: Callable[..., object]) -> Callable[..., object]:
        """Wrap a method that enumerates a configuration file."""
        def enumerate_all(parser: configparser.RawConfigParser, *args: object, **options: object) -> object:
            """Consume the whole file, then enumerate."""
            if _by_project(sys._getframe(1)):
                for path in getattr(parser, "_testtorrent_paths", ()):
                    file_read(path)
            return original(parser, *args, **options)

        return enumerate_all

    has_section = configparser.RawConfigParser.has_section

    def keyed_has_section(parser: configparser.RawConfigParser, section: str) -> bool:
        # configparser asks this itself for `parser[section]`: consumed only when no key under it is read.
        """Consume a section that is looked for."""
        if _by_project(sys._getframe(1)):
            for path in getattr(parser, "_testtorrent_paths", ()):
                sink().tables.add((path, section))
        return has_section(parser, section)

    tomllib.load = keyed_load
    configparser.RawConfigParser.has_section = keyed_has_section
    configparser.RawConfigParser._read = keyed_read
    configparser.RawConfigParser.get = keyed_get
    for name in ("sections", "options", "items"):
        setattr(configparser.RawConfigParser, name, whole(getattr(configparser.RawConfigParser, name)))


def _watch_code() -> None:
    """Take each function of the project that runs, and open a scope around each module's body."""

    def started(code: CodeType) -> bool:
        """Take a function of the project that starts to run."""
        path = _source(code.co_filename)
        if path is None:
            return False
        if code.co_name == "<module>":
            scope = _SEEN.running[path] = Scope()
            push(scope)
        name = code.co_qualname.partition(".<")[0]
        name_executed(path, "<module>" if name.startswith("<") else name)
        return True

    def ended(code: CodeType, raised: bool) -> bool:
        """Take a module of the project whose import has ended."""
        if code.co_name != "<module>":
            return False
        path = _source(code.co_filename)
        scope = _SEEN.running.pop(path, None) if path is not None else None
        if scope is None:
            return False
        pop(scope)
        if raised:
            sink().merge(scope)
        else:
            _SEEN.modules[path] = scope
            sink().imported.add(path)
        return True

    if sys.version_info >= (3, 12):
        monitoring = sys.monitoring
        tool = next(number for number in range(6) if monitoring.get_tool(number) is None)
        monitoring.use_tool_id(tool, "testtorrent")

        def on_start(code: CodeType, offset: int) -> object:
            """Hear a code object start."""
            return None if started(code) else monitoring.DISABLE

        def on_return(code: CodeType, offset: int, value: object) -> object:
            """Hear a code object return."""
            ended(code, False)
            return None if _source(code.co_filename) is not None else monitoring.DISABLE

        def on_unwind(code: CodeType, offset: int, error: BaseException) -> None:
            """Hear a code object raise."""
            ended(code, True)

        events = monitoring.events
        monitoring.register_callback(tool, events.PY_START, on_start)
        monitoring.register_callback(tool, events.PY_RETURN, on_return)
        monitoring.register_callback(tool, events.PY_UNWIND, on_unwind)
        monitoring.set_events(tool, events.PY_START | events.PY_RETURN | events.PY_UNWIND)
        # Before the interpreter takes the modules apart under the callbacks.
        atexit.register(monitoring.set_events, tool, events.NO_EVENTS)
    else:

        def profile(frame: FrameType, event: str, argument: object) -> None:
            """Hear calls and returns where sys.monitoring is missing."""
            if event == "call":
                started(frame.f_code)
            elif event == "return":
                ended(frame.f_code, False)

        threading.setprofile(profile)
        sys.setprofile(profile)
        atexit.register(sys.setprofile, None)


def record_collected(path: str, observed: Sequence[Scope], into: Scope, names: Names) -> Sequence[Answered]:
    """Make what collecting a test file read its dependencies; give the answers to publish first."""
    first: list[Answered] = []
    collected = _merged(observed)
    _fill(collected, into, names, first)
    modules = [path, *conftests(names.directory, path)]
    taken = set(modules)
    for module in modules:
        if module in _SEEN.modules:
            _depend(module, into, names, first)
            taken |= _SEEN.modules[module].imported
    for module in sorted(taken):
        if module.endswith(".py"):
            _consume_name(module, "<declarations>", into, names, first)
        else:
            names.consume(into, f"file:{module}")
    for above in Path(path).parents:
        absent = (above / "conftest.py").as_posix()
        if absent not in modules:
            names.consume(into, f"file:{absent}")
    _consume_settings(into, names, first)
    return _unpublished(first)


def record_executed(path: str, observed: Sequence[Scope], into: Scope, names: Names) -> Sequence[Answered]:
    """Make what running a test read or may have read its dependencies; give the answers to publish first."""
    first: list[Answered] = []
    ran = _merged(observed)
    _fill(ran, into, names, first)
    for module in (path, *conftests(names.directory, path)):
        if module in _SEEN.modules:
            _depend(module, into, names, first)
    if not path.endswith(".py"):
        names.consume(into, f"file:{path}")
    else:
        # The test's own function and classes, also when a mark kept them from running.
        for scope in observed:
            test = _asked_test(scope)
            parts = test.partition("::")[2].partition("[")[0].split("::") if test else []
            for end in range(1, len(parts) + 1):
                _consume_name(path, ".".join(parts[:end]), into, names, first)
    return _unpublished(first)


def conftests(directory: Path, path: str) -> list[str]:
    """Name the `conftest.py` files that stand above a test file."""
    above = [parent / "conftest.py" for parent in Path(path).parents]
    return [found.as_posix() for found in above if (directory / found).is_file()]


def _asked_test(scope: Scope) -> str | None:
    """Give the test id a scope's question was asked about."""
    if scope.question is None:
        return None
    return scope.question.node.to_dict()["value"]["parameters"].get("test")


def _merged(observed: Sequence[Scope]) -> Scope:
    """Put what several scopes recorded together."""
    merged = Scope()
    for scope in observed:
        merged.merge(scope)
    return merged


def _unpublished(first: Sequence[Answered]) -> Sequence[Answered]:
    """Give each answer this process has not handed out yet, once, what it consumes before it."""
    due = {answered.question.id: answered for answered in first if answered.question.id not in _SEEN.given}
    _SEEN.given.update(due)
    return tuple(due.values())


def _fill(
    record: Scope,
    into: Scope,
    names: Names,
    first: list[Answered],
    own: str | None = None,
    active: frozenset[str] = frozenset(),
) -> None:
    """Turn what a scope recorded into dependencies; `own` is the module whose body it is."""
    into.inputs.update(record.inputs)
    # A file opened more often than a reader by key accounts for, or asked for no key, is consumed whole.
    whole = set(record.opened - record.keyed)
    named = {path for path, _ in record.keys | record.tables}
    whole |= {path for path in record.keyed if path not in named}
    for path in sorted(whole):
        names.consume(into, f"file:{path}")
    keys = set(record.keys)
    for path, table in record.tables:
        if not any(found == path and key.startswith(f"{table}.") for found, key in record.keys | record.tables):
            keys.add((path, table))
    for path, key in sorted(keys):
        if path not in whole:
            _consume_key(path, key, "toml" if path.endswith(".toml") else "ini", into, names, first)
    for directory in sorted(record.listed):
        while directory != "." and not (names.directory / directory).is_dir():
            directory = directory.rpartition("/")[0] or "."
        names.consume(into, f"listing:{directory}")
    for name in sorted(record.environment):
        names.consume(into, f"env:{name}")
    for distribution in sorted(record.packages):
        names.consume(into, f"package:{distribution}")
    modules = set(record.imported)
    for path, name in sorted(record.executed):
        _consume_name(path, name, into, names, first)
        modules.add(path)
    for module in sorted(modules - {own} - active):
        if module in _SEEN.modules:
            _depend(module, into, names, first, active)


def _depend(
    path: str, into: Scope, names: Names, first: list[Answered], active: frozenset[str] = frozenset()
) -> None:
    """Depend on the import answer of a module, making it and those beneath it first."""
    if path not in _SEEN.imports:
        beneath: list[Answered] = []
        consumed = Scope()
        _fill(_SEEN.modules[path], consumed, names, beneath, own=path, active=active | {path})
        answered = _SEEN.imported(_module_name(path), consumed)
        digest = answered.answer.node.to_dict()["value"]["digest"]
        _SEEN.imports[path] = (answered.question.id, digest, (*beneath, answered))
    question, digest, needed = _SEEN.imports[path]
    first.extend(needed)
    into.depends(question, digest)


def _module_name(path: str) -> str:
    """Name a module by where it is, so that two `conftest.py` files are two questions."""
    return path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def _split(path: str, format: str, names: Names, first: list[Answered]) -> dict[str, str]:
    """Split the content the root holds for a file and give each name inside it its digest."""
    content = names.content(path)
    if (format, content) not in _SEEN.splits:
        answered = _SEEN.split_python(content) if format == "python" else _SEEN.split_config(content, format)
        found = (node.node.to_dict() for node in answered.nodes)
        digests = {
            node["value"]["slot"]: node["value"]["digest"]
            for node in found
            if node["kind"] == "input" and node["value"]["slot"] != "content"
        }
        _SEEN.splits[(format, content)] = (answered, digests)
    answered, digests = _SEEN.splits[(format, content)]
    first.append(answered)
    return digests


def _consume_name(path: str, name: str, into: Scope, names: Names, first: list[Answered]) -> None:
    """Depend on one name inside a Python file."""
    digests = _split(path, "python", names, first)
    into.consumed(f"python-function:{path}:{name}", digests.get(f"python-function:{name}"))


def _consume_key(path: str, key: str, format: str, into: Scope, names: Names, first: list[Answered]) -> None:
    """Depend on one key of a configuration file."""
    digests = _split(path, format, names, first)
    into.consumed(f"config:{path}:{key}", digests.get(f"config:{key}"))


def _consume_settings(into: Scope, names: Names, first: list[Answered]) -> None:
    """Depend on the collection settings, by key, in the file pytest takes its settings from."""
    for path, section, format in _SETTINGS_FILES:
        if not (names.directory / path).is_file():
            names.consume(into, f"file:{path}")
            continue
        # pytest takes either of its own ini files whatever it holds; another tool's only with the section.
        if not (path.endswith("pytest.ini") or f"config:{section}" in _split(path, format, names, first)):
            _consume_key(path, section, format, into, names, first)
            continue
        for setting in _COLLECTION_SETTINGS:
            _consume_key(path, f"{section}.{setting}", format, into, names, first)
        return
