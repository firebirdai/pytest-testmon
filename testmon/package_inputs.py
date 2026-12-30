"""Installed Python inputs for live sessions, keyed independently of checkout paths."""

import ast
from collections.abc import Iterator, Mapping
from functools import lru_cache
from hashlib import file_digest, sha256
from importlib import metadata
from importlib.machinery import PathFinder
import os
from pathlib import Path
import re
import sys

from packaging.requirements import Requirement

from testmon.process_code import GLOBAL, Module

PACKAGE_PREFIX = "@testmon-package-v1:"
# Earlier observations omitted imports used only during collection.
PACKAGE_POLICY = "testmon-package-inputs-v2:"


def imports_by_checksum(module: Module) -> dict[int, set[str]]:
    """Use the same name and function blocks that own the project's source dependencies."""
    imports: dict[int, set[str]] = {}
    dynamic = {"__import__", "import_module", "find_spec"}
    dynamic.update(
        alias
        for alias, bindings in module.import_aliases.items()
        if any(
            target.startswith("importlib") and name in dynamic
            for target, _, name in bindings
        )
    )
    for block in module.blocks:
        reads = block.reads
        if not reads:
            continue
        for alias, target, level, imported in reads.imports:
            if not level and target:
                # A global import can make the module unimportable if the package disappears.
                prefix = (
                    "?"
                    if block.kind == GLOBAL
                    and imported is None
                    and alias not in reads.names
                    else ""
                )
                imports.setdefault(block.crc, set()).add(
                    prefix + target.partition(".")[0]
                )
        for target, level, _ in reads.needs:
            if not level and target:
                imports.setdefault(block.crc, set()).add(target.partition(".")[0])
        for alias in reads.names:
            for target, level, _ in module.import_aliases.get(alias, ()):
                if not level and target:
                    imports.setdefault(block.crc, set()).add(target.partition(".")[0])
    # A dynamic import can come straight from sys.modules without a loader read.
    source = module.source_code
    if (
        module.ext == "py"
        and isinstance(source, str)
        and any(name in source for name in dynamic)
    ):
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            return {block.crc: {"*"} for block in module.blocks}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if not (
                (isinstance(function, ast.Name) and function.id in dynamic)
                or (isinstance(function, ast.Attribute) and function.attr in dynamic)
            ):
                continue
            first = node.args[0] if node.args else None
            target = first.value if isinstance(first, ast.Constant) else None
            # Unresolved names cannot authorize reuse.
            package = target.partition(".")[0] if isinstance(target, str) else "*"
            for index in module.blocks_by_line.get(node.lineno, module.around):
                imports.setdefault(module.blocks[index].crc, set()).add(package)
    return imports


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@lru_cache(maxsize=1)
def package_owners() -> Mapping[str, list[str]]:
    return metadata.packages_distributions()


def package_scope(ignore: list[str]) -> str:
    """Runner extensions affect collection itself, before there is a test context."""
    package_owners.cache_clear()
    requirements.cache_clear()
    ignored = {normalized(name) for name in ignore or ["pytest-testmon"]}
    runners = {"pytest", "pluggy", "coverage", "execnet"}
    runners.update(
        normalized(entry.dist.name)
        for entry in metadata.entry_points(group="pytest11")
        if entry.dist is not None
    )
    versions = sorted(
        (normalized(dist.name), dist.version)
        for dist in metadata.distributions()
        if dist.name and normalized(dist.name) in runners - ignored
    )
    return (
        PACKAGE_POLICY + sha256(repr((sorted(ignored), versions)).encode()).hexdigest()
    )


@lru_cache(maxsize=None)
def requirements(name: str) -> tuple[str, tuple[str, ...]]:
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return "missing", ()
    dependencies = []
    for requirement in dist.requires or ():
        parsed = Requirement(requirement)
        if parsed.marker is None or parsed.marker.evaluate():
            dependencies.append(normalized(parsed.name))
    return dist.version, tuple(dependencies)


def _contents(root: Path) -> Iterator[tuple[str, Path]]:
    if root.is_file():
        yield root.name, root
        return
    for entry in sorted(root.iterdir()):
        if entry.name == "__pycache__" or entry.suffix in (".pyc", ".pyo"):
            continue
        if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
            raise OSError("Ambiguous installed package contents")
        if entry.is_dir():
            for name, path in _contents(entry):
                yield entry.name + "/" + name, path
        else:
            yield entry.name, entry


def package_identity(name: str) -> str | None:
    """Hash the effective import, including native code and data, even on a same-version reinstall."""
    presence_only = name.startswith("?")
    name = name.removeprefix("?")
    if not name.isidentifier() or name in sys.stdlib_module_names:
        return None
    try:
        spec = PathFinder.find_spec(name)
        if spec is None:
            return sha256(b"missing").hexdigest()
        if presence_only:
            return sha256(b"installed").hexdigest()
        if spec.submodule_search_locations is not None:
            roots = list(spec.submodule_search_locations)
        elif spec.origin:
            roots = [spec.origin]
        else:
            return None
        digest = sha256(b"installed")
        pending = [normalized(owner) for owner in package_owners().get(name, ())]
        versions = {}
        while pending:
            owner = pending.pop()
            if owner not in versions:
                versions[owner], dependencies = requirements(owner)
                pending.extend(dependencies)
        for owner, version in sorted(versions.items()):
            digest.update(f"{owner}={version}\0".encode())
        for root in roots:
            digest.update(b"\0root\0")
            for relative, path in _contents(Path(root).resolve(strict=True)):
                digest.update(os.fsencode(relative) + b"\0")
                with path.open("rb") as stream:
                    digest.update(file_digest(stream, "sha256").digest())
        return digest.hexdigest()
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
