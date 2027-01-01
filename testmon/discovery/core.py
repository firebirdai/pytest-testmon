import json
import logging
import pytest
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from testmon.consumption import FILE_INPUT_PREFIX, MISSING
from testmon.evidence import PHASES
from testmon.graph import Node, ProtocolError, paged_group
from testmon.http import SessionError
from testmon.import_graph import IMPORT_INPUT_PREFIX, parse_import_slot
from testmon.python_code import (
    ProductCodeInputs,
    called_imports,
    index_python_file,
    ordinary_collection,
)
from testmon.revision import PinnedInputs, file_binding
from testmon.run_api import question

LOG = logging.getLogger("testmon.graph_runtime")


@dataclass(slots=True)
class ImportInputs:
    """One test file's import closure, as declared and as verified on reuse."""

    declared: list = field(default_factory=list)
    witnesses: dict = field(default_factory=dict)
    objects: list = field(default_factory=list)
    complete: bool = True


class Discovery:
    """Declare what was collected."""

    def _discovery_units(self, inputs: PinnedInputs) -> dict[str, Node]:
        root = self.config.rootpath
        patterns = self.config.getini("python_files")
        selectors = defaultdict(list)
        directories = []
        for argument in self.config.args:
            path, separator, selection = argument.partition("::")
            resolved = (self.config.invocation_params.dir / path).resolve()
            if not resolved.is_relative_to(root):
                raise pytest.UsageError(
                    "TestTorrent discovery needs paths within the pinned checkout"
                )
            relative = resolved.relative_to(root)
            if resolved.is_dir():
                directories.append(relative)
            else:
                selectors[relative.as_posix()].append(selection if separator else "")
        explicit = set(selectors)
        paths = explicit.union(
            path
            for path in inputs.files
            if any(Path(path).is_relative_to(directory) for directory in directories)
            and any(fnmatchcase(Path(path).name, pattern) for pattern in patterns)
        )
        self.selected_within = {path for path, found in selectors.items() if any(found)}
        self._scope_python_code(inputs, paths)
        units = {}
        for path in sorted(paths):
            parent_paths = (
                f"{folder}/{config_file}" if str(folder) != "." else config_file
                for folder in Path(path).parents
                for config_file in ("conftest.py", "__init__.py")
            )
            scoped = {path, *parent_paths}
            edges = [("configuration", self.configuration.id)]
            if code := self.discovery_code.get(path):
                edges.append(("python-definitions", code.definitions.id))
                scoped.remove(path)
            for slot in sorted(scoped):
                source = inputs.files.get(slot)
                if source is None:
                    source = inputs.files[slot] = file_binding(slot, MISSING)
                inputs.catalog[source.id] = source
                edges.append((f"source:{slot}", source.id))
            units[path] = question(
                "pytest.collect-file",
                "discovery",
                {
                    "path": path,
                    **self.environment_identity,
                    "selectors": sorted(set(selectors.get(path, []))),
                    "keyword": self.config.option.keyword,
                    "marker": self.config.option.markexpr,
                    "deselect": sorted(self.config.option.deselect or []),
                },
                {"goals": "question-group"},
                edges,
            )
        return units

    def _scope_python_code(self, inputs: PinnedInputs, paths: set[str]) -> None:
        if sys.implementation.name != "cpython":
            return
        ordinary = ordinary_collection(self.config)
        with inputs.python_blobs() as blobs:
            products = ProductCodeInputs(
                inputs.directory,
                inputs.files,
                lambda path: inputs.python_source(path, blobs),
                self.config,
            )
            for path in sorted(paths):
                if not path.endswith(".py"):
                    continue
                content = inputs.python_source(path, blobs)
                if content is None:
                    continue
                projected = []
                if ordinary and not any(
                    candidate in inputs.files
                    and inputs.files[candidate].object["value"]["presence"] == "present"
                    for candidate in (
                        (parent / "conftest.py").as_posix()
                        for parent in Path(path).parents
                    )
                ):
                    if code := index_python_file(path, content, self.config):
                        self.discovery_code[path] = self.python[path] = code
                        projected.append(path)
                for name in sorted(called_imports(content)):
                    if match := products.index(name):
                        product_path, code = match
                        if product_path not in paths:
                            self.python[product_path] = code
                            projected.append(product_path)
                if projected:
                    self.code_paths[path] = sorted(set(projected))

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        if self.run is not None and self.manifest is None:
            checkpoint = Path(node.workerinput["testmon_api12_discovery_report"])
            # A worker without a shared filesystem leaves its inputs unknown.
            reads = (
                json.loads(checkpoint.read_text(encoding="utf-8"))
                if checkpoint.is_file()
                else {}
            )
            self.discover(ids, collection=reads)

    def pytest_collection_finish(self, session):
        if (
            self.run is not None
            and not session.testsfailed
            and not session.config.pluginmanager.has_plugin("dsession")
        ):
            capture = self.config.pluginmanager.get_plugin(
                "testmon-native-phase-capture"
            )
            self.discover(
                [item.nodeid for item in session.items], collection=capture.collection
            )

    def discover(self, cases, collection=None):
        try:
            self._discover(cases, collection)
        except SessionError as error:
            self._lose_service(error)

    def _discover(self, cases, collection):
        assert self.run is not None
        manifest = tuple(cases)
        if self.manifest is not None:
            if manifest != self.manifest:
                raise ProtocolError("pytest discovery changed within one pinned run")
            return
        if len(set(manifest)) != len(manifest):
            raise ProtocolError("pytest collected the same test twice")
        self.manifest = manifest
        by_file = defaultdict(list)
        for case in manifest:
            path, _, name = case.partition("::")
            self.places[case] = (path, None, name)
            if case in self.stand_ins:
                self.unimported.add(case)
                continue
            by_file[path].append(case)
            if path in self.pruned:
                self.reused_cases.add(case)
        for path in collection or {}:
            if path in self.run.discoveries and path not in self.pruned:
                by_file.setdefault(path, [])
        declarations = {}
        aggregate_goals = {}
        for path, file_cases in by_file.items():
            if path in self.pruned:
                continue
            discovery = self.run.discoveries.get(path)
            if discovery is None:
                raise ProtocolError(
                    f"pytest collected {path} outside the pinned discovery units"
                )
            discovered = self.discovery_attempts[discovery.id]
            goals = []
            new_objects = []
            reads = (collection or {}).get(path, {})
            closure = self._import_closure(reads)
            new_objects.extend(closure.objects)
            if not self.config.option.collectonly:
                for case in file_cases:
                    source = self.run.inputs.files.get(path)
                    inputs = [("test-source", source.id)] if source is not None else []
                    inputs.append(("configuration", self.configuration.id))
                    inputs.extend(closure.declared)
                    if not closure.complete or not self.shares:
                        assert self.run.inputs.runtime_context is not None
                        inputs.append(
                            ("scope:runtime", self.run.inputs.runtime_context.id)
                        )
                    parameters = {"case": case, **self.environment_identity}
                    code = self.discovery_code.get(path)
                    phase_inputs = (
                        [edge for edge in inputs if edge[0] != "test-source"]
                        + [("python-definitions", code.definitions.id)]
                        if code is not None
                        else inputs
                    )
                    phase_inputs = self._file_inputs(phase_inputs, new_objects)
                    body = question(
                        "pytest.phase",
                        "body",
                        parameters,
                        {"outcome": "pytest-verdict"},
                        phase_inputs,
                    )
                    phases = {"call": body}
                    for when in ("setup", "teardown"):
                        phases[when] = question(
                            "pytest.phase",
                            PHASES[when],
                            parameters,
                            {"outcome": "pytest-verdict"},
                            [*phase_inputs, ("demand:body", body.id)],
                        )
                    aggregate = question(
                        "pytest.aggregate",
                        "aggregate",
                        {"case": case, **self.environment_identity},
                        {"outcome": "pytest-verdict"},
                        [
                            (f"requires:{phase}", declaration.id)
                            for phase, declaration in phases.items()
                        ],
                    )
                    LOG.debug(
                        "TestTorrent aggregate goal %s",
                        json.dumps(
                            {"case": case, "question": aggregate.id},
                            separators=(",", ":"),
                        ),
                    )
                    declarations[case] = phases
                    # Absence in a declared closure is proven by what witnesses it.
                    self.declared_witnesses[case] = closure.witnesses
                    aggregate_goals[case] = aggregate.id
                    new_objects.extend((*phases.values(), aggregate))
                    goals.extend(
                        (f"{case}:{phase}", node.id) for phase, node in phases.items()
                    )
                    goals.append((f"{case}:aggregate", aggregate.id))
            pages = paged_group("goals", goals)
            answer = Node.create(
                "answer",
                {"output": "goals", "type": "question-group", "digest": pages[-1].id},
                [("value", pages[-1].id)],
            )
            edges = dict(discovery.edges)
            dependencies = dict(discovery.edges)
            edges.update(closure.declared)
            dependencies.update(closure.declared)
            dependencies.update(closure.witnesses)
            consumed = {}
            unresolved = not closure.complete
            for slot_name, value in reads.items():
                if slot_name.startswith(IMPORT_INPUT_PREFIX):
                    continue
                binding, witness = self.run.inputs.resolve(slot_name, value)
                if binding is None:
                    unresolved = True
                    self._unresolved("discovery", slot_name, value)
                    continue
                new_objects.append(binding)
                consumed[f"read:{slot_name}"] = binding.id
                if witness is not None:
                    dependencies[f"source:{slot_name}"] = witness.id
            self._share("reads", consumed, edges, dependencies, new_objects)
            if unresolved:
                self._scope_local(edges, dependencies)
            bound = Node.create("question", discovery.object["value"], edges.items())
            if discovered.disposition == "start":
                self.run.observe(
                    discovered,
                    bound,
                    "pass",
                    dependencies.items(),
                    (("goals", answer),),
                    objects=(*pages, *new_objects),
                )
                continue
            # The accepted discovery stands: collecting a file runs no test.
            # The plan names bound questions, so match the goals by content.
            planned = self.run.plan.fragments.values()
            if all(fragment.get("answer") != answer.id for fragment in planned):
                # The accepted goals are not the questions this process observed.
                self._run_unshared(path, file_cases, declarations)
        self.run.publisher.drain()
        self.declarations = declarations
        self.aggregate_goals = aggregate_goals
        if not self._admits_during_dispatch():
            self.admit(manifest)
            self._report_selection()

    def _run_unshared(self, path: str, cases: list[str], declarations: dict) -> None:
        """Execute a file's cases without leasing or publishing their answers."""
        LOG.warning(
            "TestTorrent runs %s without sharing: its accepted discovery "
            "lists different import inputs",
            path,
        )
        for case in cases:
            declarations.pop(case, None)

    def _import_closure(self, reads: dict[str, str | None]) -> "ImportInputs":
        """Turn a file's observed imports into one shared group per scope."""
        assert self.run is not None
        scopes: dict[str, dict[str, str]] = defaultdict(dict)
        result = ImportInputs()
        for slot, identity in sorted(reads.items()):
            if not slot.startswith(IMPORT_INPUT_PREFIX):
                continue
            scope, kind, member = parse_import_slot(slot)
            observed = member if kind == "read" else FILE_INPUT_PREFIX + member
            binding, witness = self.run.inputs.resolve(observed, identity)
            if binding is None:
                result.complete = False
                self._unresolved("discovery", observed, identity)
                continue
            if kind == "inert" and member in self.python:
                binding, witness = self.python[member].definitions, None
            role = f"{kind}:{member}"
            scopes[scope][role] = binding.id
            result.objects.append(binding)
            if witness is not None:
                name = binding.object["value"]["slot"]
                result.witnesses[f"source:{name}"] = witness.id
        # Without the test module's own scope the closure was never observed.
        result.complete = result.complete and "module" in scopes
        for scope, members in scopes.items():
            pages = paged_group("dependencies", members.items())
            result.declared.append((f"import-closure:{scope}", pages[-1].id))
            result.objects.extend(pages)
        self.run.remember(result.objects)
        return result

    def _share(self, role, members, edges, dependencies, objects):
        """Name these inputs by one group, so equal sets are declared and sent once.

        The service accepts an answer only if it verifies every input below a group.
        """
        if not members:
            return
        pages = paged_group("dependencies", members.items())
        edges[role] = dependencies[role] = pages[-1].id
        objects.extend(pages)
