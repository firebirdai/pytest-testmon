import json
import os
import pytest
import site
import sys
from _pytest.mark.structures import get_unpacked_marks
from collections import defaultdict
from pathlib import Path
from testmon.consumption import (
    FILE_INPUT_PREFIX,
    RUNTIME_ROOTS,
    active_files,
    enable_runtime_audit,
    input_identity,
    opaque_causes,
    record_input,
    record_opaque,
)
from testmon.evidence import CAUSES, DECLARED, ENTERED, OBSERVED, SHARED
from testmon.import_graph import Closure
from testmon.python_code import observed_code
from testmon.read_guard import reading_input
from testmon.revision import bind_loaded_packages, observed_packages
from types import CodeType


CODE_PATHS = "testmon_api12_code_paths"


def _declared(item, xfail: bool) -> bool:
    """Whether a mark in the source, with no condition, explains the verdict.

    A condition, a runtime call, or a mark a hook added used information that was
    not recorded.
    """
    marks = list(getattr(getattr(item, "callspec", None), "marks", ()))
    for node in item.listchain():
        if (declaring := getattr(node, "obj", None)) is not None:
            marks.extend(get_unpacked_marks(declaring))
    if not xfail:
        return any(mark.name == "skip" for mark in marks)
    return any(
        mark.name == "xfail" and not mark.args and "condition" not in mark.kwargs
        for mark in marks
    )


class PhaseCapture:
    """Capture real file and code reads in the worker that performs a phase."""

    def __init__(self, config):
        self.config = config
        self.root = config.rootpath.resolve()
        self._restore = enable_runtime_audit()
        install_paths = [*site.getsitepackages(), site.getusersitepackages()]
        self.installed = tuple(os.path.abspath(p) + os.sep for p in install_paths if p)
        self.interpreter = tuple(str(path) + os.sep for path in RUNTIME_ROOTS)
        self._observed: dict[tuple[str, str], dict[str, str | None]] = {}
        self._causes: dict[tuple[str, str], set[str]] = {}
        self._fixture_reads = {}
        # What setting up each wider-scoped fixture instance consumed.
        self._fixture_setups: dict[object, dict[str, str | None]] = {}
        # The files and packages each fixture being set up has called into.
        self._fixture_calls: list[tuple[set[str], set[str]]] = []
        self._requested: dict[str, set] = {}
        self._late: dict[str, list] = {}
        self.collection: dict[str, dict[str, str | None]] = {}
        self.code_paths = getattr(config, "workerinput", {}).get(CODE_PATHS, {})
        self._entered: dict[tuple[str, str], dict] = {}
        self.imports = getattr(config, "testmon_imports", None)
        config.add_cleanup(self._restore)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_make_collect_report(self, collector):
        if not isinstance(
            collector, pytest.Module
        ) or not collector.path.is_relative_to(self.root):
            yield
            return
        observed: dict[str, str | None] = {}
        token = active_files.set((self.root, observed))
        try:
            outcome = yield
        finally:
            active_files.reset(token)
        if outcome.get_result().passed:
            bind_loaded_packages(observed)
            self.collection[collector.path.relative_to(self.root).as_posix()] = observed

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_finish(self, session):
        self._record_closures()
        worker = getattr(self.config, "workerinput", {})
        checkpoint = worker.get("testmon_api12_discovery_report")
        if checkpoint:
            path = Path(checkpoint)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.collection), encoding="utf-8")
            temporary.replace(path)
        if hasattr(self.config, "workeroutput"):
            self.config.workeroutput["testmon_api12_discovery_reads"] = self.collection

    def _record_closures(self) -> None:
        if self.imports is None:
            return
        audit = reading_input.set(True)
        try:
            closure = Closure(
                self.imports, self.collection, self.config.pluginmanager.get_plugins()
            )
            for path, reads in self.collection.items():
                reads.update(closure.entries(path))
        finally:
            reading_input.reset(audit)

    def _record_imports(self, touched: set[str], reads: dict[str, str | None]) -> None:
        """Bind whole files for imports a fixture or test performs while running."""
        for path in sorted(self.imports.reachable(touched)) if touched else ():
            name = FILE_INPUT_PREFIX + path
            record_input(reads, name, input_identity(self.root, name))

    def _capture(self, item, when):
        reads: dict[str, str | None] = {}
        self._observed[item.nodeid, when] = reads
        reasons: set[str] = set()
        self._causes[item.nodeid, when] = reasons
        if when == "call":
            request = getattr(item, "_request", None)
            for fixture in getattr(request, "_fixture_defs", {}).values():
                recorded = self._fixture_reads.get(fixture)
                if recorded is None:
                    continue
                inputs, causes = recorded
                for slot, value in inputs.items():
                    record_input(reads, slot, value)
                reasons.update(causes)
        cause_token = opaque_causes.set(reasons)
        active = active_files.set((self.root, reads))
        profile = sys.getprofile()
        prefix = str(self.root) + os.sep
        called: dict[str, dict[int, CodeType]] = defaultdict(dict)
        packages: set[str] = set()
        reflective = False
        touched: set[str] = set()

        def trace(frame, event, _argument):
            nonlocal reflective
            if event != "call":
                return
            filename = frame.f_code.co_filename
            module = frame.f_globals.get("__name__", "")
            if module in {"dis", "inspect"} and frame.f_code.co_name in {
                "dis",
                "get_instructions",
                "getsource",
                "getsourcelines",
                "getclosurevars",
                "getmembers",
                "getattr_static",
            }:
                caller = frame.f_back
                while caller is not None:
                    owner = caller.f_globals.get("__name__", "")
                    if isinstance(owner, str) and owner.startswith(
                        ("_pytest.", "pluggy.")
                    ):
                        break
                    if caller.f_code.co_filename.startswith(
                        prefix
                    ) and not caller.f_code.co_filename.startswith(self.installed):
                        reflective = True
                        break
                    caller = caller.f_back
            if filename.startswith(self.installed):
                module = frame.f_globals.get("__name__", "")
                if (
                    isinstance(module, str)
                    and module
                    and module.partition(".")[0] != "testmon"
                ):
                    packages.add(module.partition(".")[0])
                    for _, called_packages in self._fixture_calls:
                        called_packages.add(module.partition(".")[0])
            elif filename.startswith(prefix) and not filename.startswith(
                self.interpreter
            ):
                called[filename[len(prefix) :]][id(frame.f_code)] = frame.f_code
                for called_files, _ in self._fixture_calls:
                    called_files.add(filename[len(prefix) :])

        previous_touched = None
        if self.imports is not None:
            previous_touched, self.imports.touched = self.imports.touched, touched
        try:
            if profile is None:
                sys.setprofile(trace)
            else:
                record_opaque(reads, "existing-profiler")
            yield
        finally:
            if self.imports is not None:
                self.imports.touched = previous_touched
            if profile is None and sys.getprofile() is not trace:
                record_opaque(reads, "changed-profiler")
                reflective = True
            opaque_causes.reset(cause_token)
            if profile is None:
                sys.setprofile(None)
            active_files.reset(active)
            audit = reading_input.set(True)
            try:
                source = item.path.relative_to(self.root).as_posix()
                projected_paths = self.code_paths.get(source, ())
                # Setup and cleanup share the body's definitions of this file:
                # they read it whole only if they ran code of its own.
                if when == "call" or source not in projected_paths:
                    called.setdefault(source, {})
                entered = {}
                for path, codes in called.items():
                    name = FILE_INPUT_PREFIX + path
                    identity = input_identity(self.root, name)
                    if (
                        when == "call"
                        and path in projected_paths
                        and codes
                        and not reflective
                    ):
                        entered[path] = (
                            identity,
                            tuple(
                                sorted({observed_code(code) for code in codes.values()})
                            ),
                        )
                    else:
                        record_input(reads, name, identity)
                self._entered[item.nodeid, when] = entered
                self._record_imports(touched, reads)
                for module in sorted(packages):
                    for name, identity in observed_packages(module):
                        record_input(reads, name, identity)
                bind_loaded_packages(reads)
            finally:
                reading_input.reset(audit)

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_fixture_setup(self, fixturedef, request):
        if fixturedef.scope == "function" or active_files.get() is None:
            yield from self._record_fixture(fixturedef, request)
            return
        files: set[str] = set()
        packages: set[str] = set()
        self._fixture_calls.append((files, packages))
        try:
            yield from self._record_fixture(fixturedef, request)
        finally:
            self._fixture_calls.pop()
            self._fixture_setups[fixturedef] = self._consumed(
                fixturedef, request, files, packages
            )

    def _consumed(self, fixturedef, request, files, packages):
        """Every later user of this instance consumed this, though none of it ran."""
        consumed = dict(self._fixture_reads.get(fixturedef, ({}, ()))[0])
        audit = reading_input.set(True)
        try:
            for path in sorted(files):
                name = FILE_INPUT_PREFIX + path
                record_input(consumed, name, input_identity(self.root, name))
            for module in sorted(packages):
                for name, identity in observed_packages(module):
                    record_input(consumed, name, identity)
            bind_loaded_packages(consumed)
        finally:
            reading_input.reset(audit)
        for dependency in getattr(request, "_fixture_defs", {}).values():
            for slot, value in self._fixture_setups.get(dependency, {}).items():
                record_input(consumed, slot, value)
        return consumed

    def _record_fixture(self, fixturedef, request):
        enclosing = active_files.get()
        function = getattr(fixturedef.func, "__code__", None)
        path = Path(function.co_filename) if function is not None else None
        if (
            enclosing is None
            or path is None
            or not path.is_relative_to(self.root)
            or str(path).startswith(self.installed)
        ):
            yield
            return
        inputs: dict[str, str | None] = {}
        causes: set[str] = set()
        token = active_files.set((self.root, inputs))
        reason_token = opaque_causes.set(causes)
        touched: set[str] = set()
        outer_touched = None
        if self.imports is not None:
            outer_touched, self.imports.touched = self.imports.touched, touched
        try:
            yield
        finally:
            if self.imports is not None:
                self.imports.touched = outer_touched
                if outer_touched is not None:
                    outer_touched.update(touched)
            self._record_imports(touched, inputs)
            active_files.reset(token)
            opaque_causes.reset(reason_token)
            source = FILE_INPUT_PREFIX + path.relative_to(self.root).as_posix()
            record_input(inputs, source, input_identity(self.root, source))
            for dependency in getattr(request, "_fixture_defs", {}).values():
                if dependency not in self._fixture_reads:
                    continue
                inherited, inherited_causes = self._fixture_reads[dependency]
                for slot, value in inherited.items():
                    record_input(inputs, slot, value)
                causes.update(inherited_causes)
            self._fixture_reads[fixturedef] = (inputs, causes)
            for slot, value in inputs.items():
                record_input(enclosing[1], slot, value)
            if outer_causes := opaque_causes.get():
                outer_causes.update(causes)

    def pytest_fixture_post_finalizer(self, fixturedef):
        self._fixture_reads.pop(fixturedef, None)
        self._fixture_setups.pop(fixturedef, None)

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_runtest_setup(self, item):
        yield from self._capture(item, "setup")

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_runtest_call(self, item):
        yield from self._capture(item, "call")

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_runtest_teardown(self, item):
        # Fixtures first requested by the body, read before their finalizers run.
        request = getattr(item, "_request", None)
        requested = self._requested.pop(item.nodeid, set())
        self._late[item.nodeid] = [
            self._fixture_setups[fixture]
            for fixture in getattr(request, "_fixture_defs", {}).values()
            if fixture in self._fixture_setups and fixture not in requested
        ]
        yield from self._capture(item, "teardown")

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        # A phase that was never captured carries nothing: it can not pass.
        if (reads := self._observed.pop((item.nodeid, call.when), None)) is not None:
            setattr(report, OBSERVED, reads)
        setattr(report, CAUSES, sorted(self._causes.pop((item.nodeid, call.when), ())))
        setattr(report, ENTERED, self._entered.pop((item.nodeid, call.when), {}))
        # Only a test: asking a reused file node for its object would import it.
        if report.outcome == "skipped" and isinstance(item, pytest.Function):
            setattr(report, DECLARED, _declared(item, hasattr(report, "wasxfail")))
        if call.when == "setup":
            request = getattr(item, "_request", None)
            used = [
                fixture
                for fixture in getattr(request, "_fixture_defs", {}).values()
                if fixture in self._fixture_setups
            ]
            self._requested[item.nodeid] = set(used)
            setattr(report, SHARED, [self._fixture_setups[fixture] for fixture in used])
        elif call.when == "teardown":
            setattr(report, SHARED, self._late.pop(item.nodeid, []))
