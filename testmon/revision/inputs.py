"""Pin checkout inputs and resolve actual runtime reads against that snapshot."""

import json
import os
import pkgutil
import stat
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from hashlib import sha256
from importlib import metadata
from pathlib import Path
from testmon.consumption import (
    CONTENTS_V1,
    DIRECTORY_INPUT_PREFIX,
    FILE_INPUT_PREFIX,
    FileSnapshot,
    JSON_PROPERTY_PREFIX,
    MISSING,
    file_identity,
    observe_json_property,
)
from testmon.graph import Node, paged_group
from testmon.package_inputs import normalized
from testmon.revision.packages import PACKAGE_RECORD_PREFIX, distribution_record
from typing import BinaryIO


IGNORED = {".git", ".pytest_cache", ".venv", ".tox", "__pycache__"}


@dataclass(slots=True)
class PinnedInputs:
    """One immutable Git-backed inventory, owned only by the controller."""

    directory: Path
    root: Node
    files: dict[str, Node]
    catalog: dict[str, Node]
    indexed: dict[str, str]
    raw_digests: dict[str, str] = field(default_factory=dict)
    projections: dict[str, str | None] = field(default_factory=dict)
    file_reads: int = 0
    object_reads: int = 0
    runtime_context: Node | None = None
    initial_checkout: str | None = None
    packages: dict[str, Node] = field(default_factory=dict)
    directories: dict[str, dict[str, int]] = field(default_factory=dict)
    directory_witness: Node | None = None
    checkout_witness: Node | None = None
    absence_witnesses: list[Node] = field(default_factory=list)
    ignored_paths: dict[str, bool] = field(default_factory=dict)

    def seal(
        self,
        environment: str,
        runtime_scope: str,
        *,
        configuration: Node | None = None,
        code_inputs: Iterable[Node] = (),
    ) -> None:
        """Include declared negative bindings before publishing the immutable input root."""
        env = Node.create(
            "input",
            {
                "slot": "pytest.environment",
                "type": "runtime",
                "presence": "present",
                "digest": sha256(environment.encode()).hexdigest(),
            },
        )
        groups = paged_group(
            "inputs", [(f"file:{path}", node.id) for path, node in self.files.items()]
        )
        packages = {}
        for dist in metadata.distributions():
            if not dist.name or (identity := distribution_record(dist)) is None:
                continue
            slot = PACKAGE_RECORD_PREFIX + normalized(dist.name)
            packages[slot] = Node.create(
                "input",
                {
                    "slot": slot,
                    "type": "installed-package-record",
                    "presence": "present",
                    "digest": identity,
                },
            )
        self.packages = packages
        package_groups = paged_group(
            "inputs", [(slot, node.id) for slot, node in packages.items()]
        )
        for path, node in self.files.items():
            value = node.object["value"]
            if value["presence"] != "present":
                continue
            relative = Path(path)
            kind = (
                -1 if value["type"] in {"symlink", "git-blob:120000"} else stat.S_IFREG
            )
            self.directories.setdefault(relative.parent.as_posix(), {})[
                relative.name
            ] = kind
            for directory in relative.parents:
                if directory != Path("."):
                    self.directories.setdefault(directory.parent.as_posix(), {})[
                        directory.name
                    ] = stat.S_IFDIR
        index = json.dumps(
            self.directories, sort_keys=True, separators=(",", ":")
        ).encode()
        self.directory_witness = Node.create(
            "input",
            {
                "slot": "checkout:directory-membership",
                "type": "directory-index",
                "presence": "present",
                "digest": sha256(index).hexdigest(),
            },
        )
        self.checkout_witness = groups[-1]
        self.absence_witnesses = _absence_witnesses(self.directory, self.directories)
        absent_groups = paged_group(
            "inputs",
            [
                (f"absent:{number}", node.id)
                for number, node in enumerate(self.absence_witnesses)
            ],
        )
        self.runtime_context = Node.create(
            "input",
            {
                "slot": "pytest.opaque-runtime",
                "type": "run-local-execution-context",
                "presence": "present",
                "digest": sha256(runtime_scope.encode("ascii")).hexdigest(),
            },
        )
        scopes = [
            ("checkout", groups[-1].id),
            ("runtime", env.id),
            ("runtime:opaque", self.runtime_context.id),
            ("runtime:packages", package_groups[-1].id),
            ("directory-membership", self.directory_witness.id),
            ("absence", absent_groups[-1].id),
        ]
        if configuration is not None:
            scopes.append(("configuration", configuration.id))
        code = {node.object["value"]["slot"]: node for node in code_inputs}
        code_groups = ()
        if code:
            code_groups = paged_group(
                "inputs", [(slot, node.id) for slot, node in code.items()]
            )
            scopes.append(("python-code", code_groups[-1].id))
        self.root = Node.create(
            "group", {"purpose": "inputs", "count": len(scopes)}, scopes
        )
        self.catalog = {
            node.id: node
            for node in (
                *self.files.values(),
                *groups,
                *packages.values(),
                *package_groups,
                *code.values(),
                *code_groups,
                self.directory_witness,
                *self.absence_witnesses,
                *absent_groups,
                env,
                self.runtime_context,
                self.root,
            )
        }
        if configuration is not None:
            self.catalog[configuration.id] = configuration

    @classmethod
    def read(cls, directory: Path, environment: str) -> "PinnedInputs":
        directory = directory.resolve()
        indexed, dirty = _inventory(directory)
        raw_blobs = {
            path: oid
            for path, (oid, mode) in indexed.items()
            if mode in {"100644", "100755"}
        }
        files = {
            path: Node.create(
                "input",
                {
                    "slot": FILE_INPUT_PREFIX + path,
                    "type": f"git-blob:{mode}",
                    "presence": "present",
                    "digest": sha256(
                        b"testmon.git-blob-id-v1\0"
                        + mode.encode("ascii")
                        + b"\0"
                        + oid.encode("ascii")
                    ).hexdigest(),
                },
            )
            for path, (oid, mode) in indexed.items()
        }
        reads = 0
        for path in sorted(dirty):
            name = FILE_INPUT_PREFIX + path
            candidate = directory / path
            try:
                mode = candidate.lstat().st_mode
            except FileNotFoundError:
                files[path] = file_binding(path, MISSING)
                continue
            if stat.S_ISLNK(mode):
                identity = sha256(
                    b"testmon.symlink-v1\0" + os.fsencode(os.readlink(candidate))
                ).hexdigest()
                files[path] = file_binding(path, identity, "symlink")
                continue
            identity = file_identity(directory, name)
            reads += 1
            if identity is not None:
                kind = "file:executable" if mode & stat.S_IXUSR else "file"
                files[path] = file_binding(path, identity, kind)
        env = Node.create(
            "input",
            {
                "slot": "pytest.environment",
                "type": "runtime",
                "presence": "present",
                "digest": sha256(environment.encode()).hexdigest(),
            },
        )
        groups = paged_group(
            "inputs", [(f"file:{path}", node.id) for path, node in files.items()]
        )
        root = Node.create(
            "group",
            {"purpose": "inputs", "count": 2},
            [("checkout", groups[-1].id), ("runtime", env.id)],
        )
        return cls(
            directory,
            root,
            files,
            {node.id: node for node in (*files.values(), *groups, env, root)},
            raw_blobs,
            initial_checkout=groups[-1].id,
            file_reads=reads,
        )

    def _blob(self, oid: str) -> bytes | None:
        try:
            result = subprocess.run(
                ["git", "cat-file", "blob", oid],
                cwd=self.directory,
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.CalledProcessError):
            return None
        self.object_reads += 1
        return result.stdout

    def _raw_file_digest(self, path: str) -> str | None:
        oid = self.indexed.get(path)
        if oid is not None:
            if oid not in self.raw_digests and (content := self._blob(oid)) is not None:
                self.raw_digests[oid] = sha256(b"file\0" + content).hexdigest()
            return self.raw_digests.get(oid)
        original = self.files.get(path)
        if original is None:
            return None
        value = original.object["value"]
        if value["type"] in {"file", "file:executable"}:
            return value.get("digest")
        return None

    def _resolve_directory(
        self, slot: str, observed: str
    ) -> tuple[Node | None, Node | None]:
        try:
            relative, pattern, *mode = json.loads(
                slot.removeprefix(DIRECTORY_INPUT_PREFIX)
            )
        except (ValueError, TypeError):
            return None, None
        if (
            not isinstance(relative, str)
            or not isinstance(pattern, str)
            or mode not in ([], [CONTENTS_V1])
        ):
            return None, None
        known = self.directories.get(relative)
        if known is None:
            return None, None
        entries = []
        for name, kind in sorted(known.items()):
            if not fnmatchcase(name, pattern):
                continue
            if mode:
                digest = self._raw_file_digest((Path(relative) / name).as_posix())
                if kind != stat.S_IFREG or digest is None:
                    return None, None
                entries.append((name, kind, digest))
            elif kind < 0:
                # The pin does not model this symlink's resolved target mode.
                return None, None
            else:
                entries.append((name, kind, kind))
        identity = sha256(
            json.dumps(entries, separators=(",", ":")).encode()
        ).hexdigest()
        if observed != identity:
            return None, None
        return Node.create(
            "input",
            {
                "slot": slot,
                "type": "directory-projection",
                "presence": "present",
                "digest": identity,
            },
        ), self.checkout_witness if mode else self.directory_witness

    def _ignored(self, relative: str) -> bool:
        if (known := self.ignored_paths.get(relative)) is None:
            known = not IGNORED.isdisjoint(Path(relative).parts)
            if not known:
                try:
                    answered = subprocess.run(
                        ["git", "check-ignore", "--quiet", "--", relative],
                        cwd=self.directory,
                        capture_output=True,
                    ).returncode
                except OSError:
                    answered = 0
                # 1 is Git's answer that the path is not ignored.
                known = answered != 1
            self.ignored_paths[relative] = known
        return known

    def resolve(
        self, slot: str, observed: str | None
    ) -> tuple[Node | None, Node | None]:
        """Return the observed semantic node and a separate pinned source witness."""
        if observed is None:
            return None, None
        if slot.startswith(DIRECTORY_INPUT_PREFIX):
            return self._resolve_directory(slot, observed)
        if slot.startswith(PACKAGE_RECORD_PREFIX):
            binding = self.packages.get(slot)
            if (
                binding is not None
                and binding.object["value"].get("digest") == observed
            ):
                return binding, None
            return None, None
        if slot.startswith(FILE_INPUT_PREFIX):
            relative = slot.removeprefix(FILE_INPUT_PREFIX)
            original = self.files.get(relative)
            oid = self.indexed.get(relative)
            if oid is not None:
                if (
                    oid not in self.raw_digests
                    and (content := self._blob(oid)) is not None
                ):
                    self.raw_digests[oid] = sha256(b"file\0" + content).hexdigest()
                return (
                    (original, None)
                    if self.raw_digests.get(oid) == observed
                    else (None, None)
                )
            if (
                original is not None
                and original.object["value"].get("digest") == observed
            ):
                return original, None
            if observed == MISSING and (
                original is None or original.object["value"]["presence"] == "absent"
            ):
                if original is not None:
                    return file_binding(relative, observed), None
                # An ignored file can appear without changing what Git lists, so
                # its absence holds only for this run.
                witness = (
                    self.root
                    if self._ignored(relative)
                    else self.absence_witnesses[_absence_bucket(relative)]
                )
                return file_binding(relative, observed), witness
            return None, None
        if slot.startswith(JSON_PROPERTY_PREFIX):
            try:
                relative, key, default = json.loads(
                    slot.removeprefix(JSON_PROPERTY_PREFIX)
                )
            except (ValueError, TypeError):
                return None, None
            source = self.files.get(relative)
            if source is None:
                return None, None
            if slot not in self.projections:
                oid = self.indexed.get(relative)
                content = (
                    self._blob(oid)
                    if oid is not None
                    else self._read_dirty(relative, source)
                )
                projection = observe_json_property(
                    FileSnapshot(relative, content), key, default
                )
                self.projections[slot] = projection
            if self.projections[slot] == observed:
                return Node.create(
                    "input",
                    {
                        "slot": slot,
                        "type": "json-property",
                        "presence": "present",
                        "digest": observed,
                    },
                ), source
        return None, None

    def _read_dirty(self, relative: str, source: Node) -> bytes | None:
        path = self.directory / relative
        if not path.resolve().is_relative_to(self.directory):
            return None
        try:
            content = path.read_bytes()
        except OSError:
            return None
        self.file_reads += 1
        if sha256(b"file\0" + content).hexdigest() == source.object["value"].get(
            "digest"
        ):
            return content
        return None

    @contextmanager
    def python_blobs(self) -> Iterator[subprocess.Popen[bytes] | None]:
        """Read scoped clean sources from one bounded Git object stream."""
        if not self.indexed:
            yield None
            return
        with subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=self.directory,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                yield process
            finally:
                assert process.stdin is not None
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass

    def python_source(
        self, path: str, blobs: subprocess.Popen[bytes] | None = None
    ) -> bytes | None:
        """Load only a scoped Python unit selected for compiler projection."""
        source = self.files.get(path)
        if source is None or source.object["value"]["type"] in {
            "symlink",
            "git-blob:120000",
        }:
            return None
        if oid := self.indexed.get(path):
            if blobs is None:
                content = self._blob(oid)
            else:
                assert blobs.stdin is not None and blobs.stdout is not None
                try:
                    content = self._python_blob(blobs.stdin, blobs.stdout, oid)
                except (OSError, ValueError):
                    return None
            if content is not None:
                self.raw_digests[oid] = sha256(b"file\0" + content).hexdigest()
            return content
        return self._read_dirty(path, source)

    def _python_blob(
        self, request: BinaryIO, response: BinaryIO, oid: str
    ) -> bytes | None:
        request.write(oid.encode("ascii") + b"\n")
        request.flush()
        self.object_reads += 1
        header = response.readline().split()
        if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
            return None
        size = int(header[2])
        if size > 2 * 1024 * 1024:
            while size and (part := response.read(min(size, 64 * 1024))):
                size -= len(part)
            response.read(1)
            return None
        content = response.read(size)
        return content if response.read(1) == b"\n" and len(content) == size else None


def _local_excludes(directory: Path) -> bytes:
    """The ignore rules Git keeps outside the checkout's own files."""
    try:
        located = subprocess.run(
            ["git", "rev-parse", "--git-path", "info/exclude"],
            cwd=directory,
            check=True,
            capture_output=True,
        ).stdout.rstrip(b"\n")
        return (directory / os.fsdecode(located)).read_bytes()
    except (OSError, subprocess.CalledProcessError):
        return b""


# Absent paths are witnessed by name, hashed so every name has a witness before
# any lookup is known. An unrelated new name shares one in ABSENCE_BUCKETS.
ABSENCE_BUCKETS = 256


def _name_bucket(name: str) -> int:
    stem = name.split(".", 1)[0]
    return sha256(stem.encode("utf-8", "surrogateescape")).digest()[0]


def _absence_bucket(relative: str) -> int:
    path = Path(relative)
    # `name/__init__.py` is one of the things a lookup of `name` consumes.
    if path.name.startswith("__init__."):
        return _name_bucket(path.parent.name)
    return _name_bucket(path.name)


def _absence_witnesses(
    directory: Path, directories: dict[str, dict[str, int]]
) -> list[Node]:
    """What proves a path absent: the entries and importable modules of its name."""
    entries: list[list[str]] = [[] for _ in range(ABSENCE_BUCKETS)]
    for parent, names in directories.items():
        for name, kind in names.items():
            entry = f"{parent}/{name}{'/' if stat.S_ISDIR(kind) else ''}"
            entries[_name_bucket(name)].append(entry)
            if name.startswith("__init__."):
                entries[_name_bucket(Path(parent).name)].append(entry)
    for name in _importable_names(directory):
        entries[_name_bucket(name)].append("import " + name)
    # The ignore rules decide which files the entries above can show.
    rules = sha256(_local_excludes(directory))
    for parent, names in sorted(directories.items()):
        if ".gitignore" in names:
            rules.update((directory / parent / ".gitignore").read_bytes())
    witnesses = []
    for number, members in enumerate(entries):
        digest = sha256(b"testmon.absent-names-v1\0" + rules.digest())
        for member in sorted(members):
            digest.update(member.encode("utf-8", "surrogateescape") + b"\0")
        witnesses.append(
            Node.create(
                "input",
                {
                    "slot": f"checkout:absent-names:{number}",
                    "type": "directory-index",
                    "presence": "present",
                    "digest": digest.hexdigest(),
                },
            )
        )
    return witnesses


def _importable_names(directory: Path) -> set[str]:
    """Top-level names importable from outside the checkout's own files."""
    outside = []
    for entry in sys.path:
        path = Path(entry).resolve()
        if entry and (
            not path.is_relative_to(directory)
            or "site-packages" in path.parts
            or not IGNORED.isdisjoint(path.parts)
        ):
            outside.append(entry)
    return {found.name for found in pkgutil.iter_modules(outside)}


def _inventory(directory: Path) -> tuple[dict[str, tuple[str, str]], set[str]]:
    def git(*args):
        return subprocess.run(
            ["git", *args],
            cwd=directory,
            check=True,
            capture_output=True,
        ).stdout.split(b"\0")

    try:
        index = git("ls-files", "--stage", "-z")
        dirty = {
            os.fsdecode(path)
            for path in git("diff", "--relative", "--name-only", "-z")
            if path
        }
        dirty.update(
            os.fsdecode(path)
            for path in git("ls-files", "--others", "--exclude-standard", "-z")
            if path
        )
    except (OSError, subprocess.CalledProcessError):
        paths = set()
        for folder, children, names in os.walk(directory):
            children[:] = [name for name in children if name not in IGNORED]
            paths.update(
                (Path(folder) / name).relative_to(directory).as_posix()
                for name in names
                if not name.startswith(".testmondata")
            )
        return {}, paths
    indexed = {}
    for entry in index:
        if not entry:
            continue
        header, path = entry.split(b"\t", 1)
        mode, oid, stage = header.split(b" ")
        path = os.fsdecode(path)
        if (
            mode in {b"100644", b"100755", b"120000"}
            and stage == b"0"
            and path not in dirty
        ):
            indexed[path] = (oid.decode("ascii"), mode.decode("ascii"))
        else:
            dirty.add(path)
    return indexed, dirty


def file_binding(relative: str, digest: str, kind: str = "file") -> Node:
    value = {
        "slot": FILE_INPUT_PREFIX + relative,
        "type": kind,
        "presence": "absent" if digest == MISSING else "present",
    }
    if digest != MISSING:
        value["digest"] = digest
    return Node.create("input", value)
