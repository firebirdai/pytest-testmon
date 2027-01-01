"""Independent Python definition and function inputs for ordinary module collection.

The pinned source is compiled with CPython and pytest's assertion rewrite.
Runtime code observations
must match that index. Dynamic definition-time execution, nonstandard
collection, and code introspection keep the enclosing file binding.
"""

from __future__ import annotations
import ast
import dis
import json
import marshal
import sys
from _pytest.assertion.rewrite import rewrite_asserts
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from pathlib import Path
from pytest import Config
from testmon.graph import Node, canonical_json
from types import CodeType


FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


COLLECTION_HOOKS = (
    "pytest_collect_file",
    "pytest_make_collect_report",
    "pytest_pycollect_makemodule",
    "pytest_pycollect_makeitem",
    "pytest_generate_tests",
    "pytest_collection_modifyitems",
    "pytest_itemcollected",
    "pytest_collection_finish",
)


REFLECTION_NAMES = frozenset(
    {
        "__code__",
        "__closure__",
        "__globals__",
        "__dict__",
        "__getattribute__",
        "getattr",
        "setattr",
        "delattr",
        "getsource",
        "getsourcefile",
        "getsourcelines",
        "globals",
        "locals",
        "vars",
        "eval",
        "exec",
        "compile",
        "__import__",
    }
)


def ordinary_collection(config: Config) -> bool:
    """Reject custom collectors that can observe non-executed function bodies."""
    return all(
        implementation.function.__module__.startswith(
            ("_pytest.", "xdist.", "testmon.")
        )
        for name in COLLECTION_HOOKS
        for implementation in getattr(config.pluginmanager.hook, name).get_hookimpls()
    ) and not config.getoption("doctestmodules", default=False)


def called_imports(source: bytes) -> set[str]:
    """Find directly called imports worth pinning before test collection."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    calls = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    references = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            references.setdefault(node.id, []).append(id(node) in calls)
    return {
        statement.module
        for statement in tree.body
        if isinstance(statement, ast.ImportFrom)
        and statement.level == 0
        and statement.module is not None
        and all(
            (used := references.get(alias.asname or alias.name)) and all(used)
            for alias in statement.names
        )
    }


class ProductCodeInputs:
    """Resolve scoped ordinary imports without importing application code."""

    def __init__(
        self,
        root: Path,
        files: dict[str, Node],
        contents: Callable[[str], bytes | None],
        config: Config,
    ):
        self.root = root
        self.files = files
        self.contents = contents
        self.config = config
        self._spec = cache(self._find_spec)
        self._source = cache(self._find_source)
        self.index = cache(self._index)

    def _find_spec(self, name: str) -> ModuleSpec | None:
        try:
            parent, _, _ = name.rpartition(".")
            if not parent:
                return PathFinder.find_spec(name)
            found = self._spec(parent)
            if found is None or found.submodule_search_locations is None:
                return None
            return PathFinder.find_spec(name, found.submodule_search_locations)
        except (ImportError, OSError, ValueError, KeyError):
            return None

    def _find_source(self, name: str) -> str | None:
        found = self._spec(name)
        if (
            found is None
            or not isinstance(found.loader, SourceFileLoader)
            or not found.origin
        ):
            return None
        origin = Path(found.origin).absolute()
        if not origin.is_relative_to(self.root) or origin.resolve() != origin:
            return None
        relative = origin.relative_to(self.root).as_posix()
        return relative if relative in self.files else None

    def _parents(self, name: str) -> Iterable[tuple[str, str]]:
        parts = name.split(".")
        for length in range(1, len(parts)):
            parent = ".".join(parts[:length])
            if origin := self._source(parent):
                yield origin, self.files[origin].id

    def _index(self, name: str) -> tuple[str, PythonCodeInputs] | None:
        origin = self._source(name)
        if origin is None or Path(origin).name == "__init__.py":
            return None
        content = self.contents(origin)
        if content is None:
            return None
        try:
            tree = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError):
            return None
        provenance = dict(self._parents(name))
        for item in tree.body:
            if isinstance(item, ast.Import):
                names = [alias.name for alias in item.names]
            elif isinstance(item, ast.ImportFrom):
                if item.level or item.module is None:
                    return None
                names = [item.module]
            else:
                continue
            for dependency in names:
                local = self._source(dependency)
                if local is None:
                    if dependency.partition(".")[0] not in sys.stdlib_module_names:
                        return None
                    continue
                # The import supplies live globals. Bind the enclosing module.
                if Path(local).name == "__init__.py":
                    return None
                provenance.update(self._parents(dependency))
                provenance[local] = self.files[local].id
        index = index_python_file(
            origin,
            content,
            self.config,
            module_name=name,
            provenance=provenance.items(),
        )
        return (origin, index) if index is not None else None


def _digest(label: str, value: object) -> str:
    return sha256(label.encode() + b"\0" + canonical_json(value)).hexdigest()


def observed_code(code: CodeType) -> str:
    """An exact compiler-match token, ignoring only the checkout pathname."""

    def constant(value):
        if isinstance(value, CodeType):
            return ["code", observed_code(value)]
        if isinstance(value, tuple):
            return ["tuple", [constant(item) for item in value]]
        if isinstance(value, frozenset):
            return ["frozenset", sorted(map(constant, value))]
        return ["literal", marshal.dumps(value, 2).hex()]

    fields = (
        code.co_name,
        code.co_qualname,
        code.co_argcount,
        code.co_posonlyargcount,
        code.co_kwonlyargcount,
        code.co_nlocals,
        code.co_stacksize,
        code.co_flags,
        code.co_firstlineno,
        code.co_code.hex(),
        code.co_linetable.hex(),
        code.co_exceptiontable.hex(),
        code.co_names,
        code.co_varnames,
        code.co_cellvars,
        code.co_freevars,
        tuple(map(constant, code.co_consts)),
    )
    return sha256(json.dumps(fields, separators=(",", ":")).encode("ascii")).hexdigest()


def _compiled_children(code: CodeType) -> Iterable[CodeType]:
    yield code
    for value in code.co_consts:
        if isinstance(value, CodeType):
            yield from _compiled_children(value)


def inspects_code(code: CodeType) -> bool:
    return any(
        REFLECTION_NAMES.intersection(child.co_names)
        or any(name.startswith("co_") for name in child.co_names)
        or any(
            instruction.opname in {"STORE_GLOBAL", "DELETE_GLOBAL"}
            for instruction in dis.get_instructions(child)
        )
        for child in _compiled_children(code)
    )


def _literal(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) or (
        isinstance(value, ast.Tuple) and all(_literal(item) for item in value.elts)
    )


def _inert_function(
    statement: ast.FunctionDef | ast.AsyncFunctionDef, postponed: bool
) -> bool:
    """Whether defining the function runs nothing and pytest will not call it."""
    if statement.decorator_list or getattr(statement, "type_params", ()):
        return False
    # xunit setup functions and hooks run outside the test's own call.
    if statement.name.lower().startswith(("setup", "teardown", "pytest_")):
        return False
    arguments = statement.args
    annotations = (
        statement.returns,
        *(
            arg.annotation
            for arg in (
                *arguments.posonlyargs,
                *arguments.args,
                *arguments.kwonlyargs,
                arguments.vararg,
                arguments.kwarg,
            )
            if arg is not None
        ),
    )
    defaults = (*arguments.defaults, *arguments.kw_defaults)
    evaluated = defaults if postponed else (*defaults, *annotations)
    return all(value is None or _literal(value) for value in evaluated)


def _postponed(tree: ast.Module) -> bool:
    return any(
        isinstance(statement, ast.ImportFrom)
        and statement.module == "__future__"
        and any(alias.name == "annotations" for alias in statement.names)
        for statement in tree.body
    )


def is_inert(tree: ast.Module) -> bool:
    """Whether importing the module calls none of its own or another's functions."""
    postponed = _postponed(tree)
    for statement in tree.body:
        if isinstance(statement, FUNCTION):
            if not _inert_function(statement, postponed):
                return False
        elif isinstance(statement, ast.Expr):
            if not _literal(statement.value):
                return False
        elif isinstance(statement, ast.Assign):
            if not _literal(statement.value) or not all(
                isinstance(target, ast.Name) for target in statement.targets
            ):
                return False
        elif not isinstance(statement, (ast.Import, ast.ImportFrom, ast.Pass)):
            return False
    return True


def _definition_scope(tree: ast.Module) -> list[tuple[int, str]] | None:
    """Read the executable definition scope without treating bodies as executed."""
    result = []
    definitions = False
    seen = set()
    postponed = _postponed(tree)
    for statement in tree.body:
        if isinstance(statement, FUNCTION):
            if statement.name in seen or not _inert_function(statement, postponed):
                return None
            definitions = True
            seen.add(statement.name)
            # A docstring is observable at collection, unlike a function body.
            result.append(
                (
                    statement.lineno,
                    ast.dump(statement.args)
                    + ":"
                    + type(statement).__name__
                    + ":"
                    + statement.name
                    + ":"
                    + (
                        ast.dump(statement.returns)
                        if statement.returns is not None
                        else ""
                    )
                    + ":"
                    + repr(ast.get_docstring(statement, clean=False)),
                )
            )
        elif isinstance(statement, (ast.Import, ast.ImportFrom)) and not definitions:
            if isinstance(statement, ast.ImportFrom) and any(
                alias.name == "*" for alias in statement.names
            ):
                return None
            result.append((statement.lineno, ast.dump(statement)))
        elif not definitions and (
            isinstance(statement, ast.Expr)
            and _literal(statement.value)
            or isinstance(statement, ast.Assign)
            and all(isinstance(target, ast.Name) for target in statement.targets)
            and _literal(statement.value)
        ):
            result.append((statement.lineno, ast.dump(statement)))
        else:
            return None
    calls = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    if any(
        isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Load)
        and node.id in seen
        and id(node) not in calls
        or isinstance(node, ast.Attribute)
        and node.attr in seen
        for node in ast.walk(tree)
    ):
        return None
    return result if definitions else None


@dataclass(frozen=True, slots=True)
class PythonCodeInputs:
    """Definition scope and independently-addressed function bodies."""

    definitions: Node
    entered: dict[str, Node]
    enclosing: frozenset[str]

    @property
    def nodes(self) -> Iterable[Node]:
        yield self.definitions
        yield from {node.id: node for node in self.entered.values()}.values()


def index_python_file(
    path: str,
    source: bytes,
    config: Config,
    *,
    module_name: str | None = None,
    provenance: Iterable[tuple[str, str]] = (),
) -> PythonCodeInputs | None:
    """Partition a known compiler scope or defer to the original source input."""
    try:
        tree = ast.parse(source, filename=path)
        definitions = _definition_scope(tree)
        if definitions is None:
            return None
        functions = {
            statement.name: Node.create(
                "input",
                {
                    "slot": f"python-function:{path}:{statement.name}",
                    "type": "python-function-v1",
                    "presence": "present",
                    "digest": _digest(
                        "python-function-v1",
                        ast.dump(statement, include_attributes=True),
                    ),
                },
            )
            for statement in tree.body
            if isinstance(statement, FUNCTION)
        }
        variants = [
            compile(tree, path, "exec", dont_inherit=True, optimize=sys.flags.optimize)
        ]
        observable = {
            code.co_name
            for code in variants[0].co_consts
            if isinstance(code, CodeType)
            and code.co_name in functions
            and not inspects_code(code)
        }
        if config.getoption("assertmode", default="rewrite") == "rewrite":
            rewrite_asserts(tree, source, path, config)
            variants.append(
                compile(
                    tree, path, "exec", dont_inherit=True, optimize=sys.flags.optimize
                )
            )
        entered = {}
        enclosing = set()
        for compiled in variants:
            for code in compiled.co_consts:
                if not isinstance(code, CodeType) or code.co_name not in functions:
                    continue
                for child in _compiled_children(code):
                    token = observed_code(child)
                    if code.co_name in observable:
                        entered[token] = functions[code.co_name]
                    else:
                        enclosing.add(token)
    except (SyntaxError, ValueError, TypeError, RecursionError, ImportError):
        return None
    if not entered or set(entered.values()) != {functions[name] for name in observable}:
        return None
    scope = Node.create(
        "input",
        {
            "slot": f"python-definitions:{path}",
            "type": "python-definitions-v1",
            "presence": "present",
            "digest": _digest(
                "python-definitions-v1",
                (
                    definitions,
                    [
                        (code.co_name, code.co_flags)
                        for code in variants[0].co_consts
                        if isinstance(code, CodeType)
                    ],
                    module_name,
                ),
            ),
        },
        [(f"import:{path}", target) for path, target in provenance],
    )
    return PythonCodeInputs(scope, entered, frozenset(enclosing))
