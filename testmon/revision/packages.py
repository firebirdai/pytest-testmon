"""Observed installed-package bindings for the native pytest controller."""

import os
import site
import sys
from contextlib import contextmanager
from functools import lru_cache
from hashlib import file_digest, sha256
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from testmon.consumption import record_input
from testmon.package_inputs import PACKAGE_PREFIX, normalized, package_owners
from testmon.read_guard import reading_input


PACKAGE_RECORD_PREFIX = "@testmon-package-record-v1:"


def distribution_record(distribution: metadata.Distribution) -> str | None:
    name = distribution.name
    if not isinstance(name, str):
        return None
    record = distribution.read_text("RECORD")
    if record is None:
        return None
    value = f"{normalized(name)}\0{distribution.version}\0{record}".encode("utf-8")
    return sha256(b"installed-python-record-v1\0" + value).hexdigest()


def _site_directories() -> list[Path]:
    found = list(site.getsitepackages())
    if site.ENABLE_USER_SITE:
        found.append(site.getusersitepackages())
    # Windows also lists the prefix itself, which is not a package directory.
    return [
        Path(path)
        for path in found
        if Path(path).name in ("site-packages", "dist-packages") and os.path.isdir(path)
    ]


def _files(entry: Path) -> list[Path]:
    if entry.is_dir() and not entry.is_symlink():
        return [
            file
            for child in entry.iterdir()
            if child.name != "__pycache__"
            for file in _files(child)
        ]
    return [] if entry.suffix in (".pyc", ".pyo") else [entry]


def _content(path: Path) -> tuple[bytes, bool]:
    """The file's identity, and whether that identity is its content."""
    try:
        if path.is_symlink():
            return os.fsencode(os.readlink(path)), False
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").digest(), True
    except OSError:
        return b"unreadable", False


@lru_cache(maxsize=1)
def unowned_environment() -> tuple[str, frozenset[str]]:
    """Fingerprint what is installed but listed by no distribution.

    Returns the digest of those files, "" if there are none, and the top-level
    module names whose whole content the digest covers.
    """
    owned = {
        os.path.abspath(dist.locate_file(file.parts[0]))
        for dist in metadata.distributions()
        for file in dist.files or ()
    }
    entries = {
        (entry.name, entry)
        for directory in _site_directories()
        for entry in directory.iterdir()
        if entry.name != "__pycache__" and os.path.abspath(entry) not in owned
    }
    # A site hook can live elsewhere on the path, outside every package directory.
    for name in ("sitecustomize", "usercustomize"):
        origin = getattr(sys.modules.get(name), "__file__", None)
        if origin and Path(origin).parent not in _site_directories():
            entries.add((Path(origin).name, Path(origin)))

    digest = sha256(b"testmon.unowned-environment-v1")
    covered, partial, found = set(), set(), False
    for name, entry in sorted(entries):
        module = name.partition(".")[0]
        for file in sorted(_files(entry)):
            identity, complete = _content(file)
            relative = name + file.as_posix()[len(entry.as_posix()) :]
            digest.update(relative.encode("utf-8", "surrogateescape") + b"\0")
            digest.update(identity)
            (covered if complete else partial).add(module)
            found = True
    return digest.hexdigest() if found else "", frozenset(covered - partial)


@lru_cache(maxsize=None)
def observed_packages(module: str) -> tuple[tuple[str, str | None], ...]:
    top = module.partition(".")[0]
    # An editable install's finder runs for any name that is looked up. It is
    # import machinery, and what it resolves to is recorded as it is read.
    if top.startswith("__editable__") and top.endswith("_finder"):
        return ()
    owners = package_owners().get(top, ())
    if not owners:
        if top in unowned_environment()[1]:
            # Part of the environment's identity, which every question carries.
            return ()
        if top not in sys.modules and find_spec(top) is None:
            # The name did not resolve: the missing-path lookups and their
            # witness record that, until something provides it.
            return ()
        return ((PACKAGE_RECORD_PREFIX + "unowned:" + top, None),)
    found = []
    for name in owners:
        key = PACKAGE_RECORD_PREFIX + normalized(name)
        try:
            identity = distribution_record(metadata.distribution(name))
        except (OSError, metadata.PackageNotFoundError):
            identity = None
        found.append((key, identity))
    return tuple(found)


def _in_environment(module: str) -> bool:
    """Whether the loaded module is an installed copy, not a source tree elsewhere."""
    loaded = sys.modules.get(module)
    if loaded is None:
        return False
    locations = list(getattr(loaded, "__path__", ())) or [
        getattr(loaded, "__file__", None)
    ]
    roots = [os.path.abspath(path) + os.sep for path in _site_directories()]
    return all(
        location is not None and os.path.abspath(location).startswith(tuple(roots))
        for location in locations
    )


def imported_packages(module: str) -> tuple[tuple[str, str | None], ...]:
    """The records behind an import of an installed package, loaded earlier or not."""
    top = module.partition(".")[0]
    # Assertion rewriting adds an `_pytest` import that no one wrote.
    if top in sys.stdlib_module_names or top in ("testmon", "_pytest"):
        return ()
    if top not in sys.modules or not _in_environment(top):
        return ()
    with _own_reads():
        return observed_packages(top)


@contextmanager
def _own_reads():
    """Reading installed metadata is TestTorrent's doing, not the test's."""
    token = reading_input.set(True)
    try:
        yield
    finally:
        reading_input.reset(token)


def bind_loaded_packages(reads: dict[str, str | None]) -> None:
    """Turn "this package was loaded" markers into the installed records they name.

    A source tree outside the environment keeps its marker, which no run can
    answer: its record does not change when its files do.
    """
    for slot in [slot for slot in reads if slot.startswith(PACKAGE_PREFIX)]:
        module = slot.removeprefix(PACKAGE_PREFIX)
        with _own_reads():
            if not _in_environment(module):
                continue
            del reads[slot]
            for name, identity in observed_packages(module):
                record_input(reads, name, identity)
