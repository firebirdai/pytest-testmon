"""Watch what one question consumed: its file trace, the functions it ran and the names it asked for."""

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from testtorrent.monitor import PRECISE, Monitor, Seen
from testtorrent.outside import ALWAYS_BOUND, MODULE, split_python
from testtorrent.packages import package_slots, site_directories
from testtorrent.trace import Tracer, alive, unavailable
from testtorrent.types import JSON, Consumption

_ALIVE = "thread or process still alive"
# What pytest reads before anything can be watched.
_CONFIGURATION = ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")


class Consumed(Protocol):
    """`testtorrent._native.consumed`."""

    def __call__(self, directory: str, trace: str, bound: str) -> str: ...


class Watching(Protocol):
    def close(self) -> Consumption: ...


class Observing(Protocol):
    def watch(self, inherited: Consumption) -> Watching: ...


class Observer:
    """Holds the root, the trace reader and what was loaded from the root before any watch."""

    def __init__(self, root: Path, consumed: Consumed) -> None:
        self._root = root.resolve()
        self._consumed = consumed
        # Loaded before any watch (conftest files and what they import): every answer consumed them.
        self._loaded = (
            *_loaded(self._root),
            *(str(self._root / n) for n in _CONFIGURATION),
        )

    def unavailable(self) -> str | None:
        """Why there is no file trace here, or None; without one nothing is shared."""
        return unavailable()

    def watch(self, inherited: Consumption) -> Watching:
        """Watch this process until closed; one watch at a time in a process."""
        before = alive()
        tracer = Tracer.attach()
        if isinstance(tracer, Tracer):
            # Opened again under the trace, so each is consumed whole, or as absent.
            for path in self._loaded:
                _touch(path)
        monitor = Monitor.start(self._root, site_directories())
        return _Watch(self._root, self._consumed, inherited, before, tracer, monitor)


@dataclass
class _Watch:
    """Holds one question's inherited and seen names."""

    root: Path
    consumed: Consumed
    inherited: Consumption
    before: frozenset[str]
    tracer: Tracer | str
    monitor: Monitor | None

    def close(self) -> Consumption:
        seen = self.monitor.stop() if self.monitor else None
        if isinstance(self.tracer, str):
            return Consumption(not_shared=self.inherited.not_shared or self.tracer)
        try:
            trace = self.tracer.detach()
            if self.inherited.not_shared:
                return Consumption(not_shared=self.inherited.not_shared)
            if alive() - self.before:
                return Consumption(not_shared=_ALIVE)
            if seen is None:
                return Consumption(not_shared="no function monitoring")
            if not PRECISE:
                if seen.interfered or trace.read_text(errors="replace").count("CLONE_THREAD") > seen.threads:
                    return Consumption(not_shared="environment reads of a thread unseen")
            bound = "\n".join(_bound())
            read = json.loads(self.consumed(str(self.root), str(trace), bound))
        finally:
            self.tracer.discard()
        if "not_shared" in read:
            return Consumption(not_shared=str(read["not_shared"]))
        return self._consumption(read["consumed"], read["installed"], seen)

    def _consumption(
        self, files: list[Mapping[str, JSON]], installed: list[str], seen: Seen
    ) -> Consumption:
        packages = package_slots(installed)
        if packages is None:
            return Consumption(not_shared="a file of no package")
        parts, whole = self._parts(seen)
        facts = [*self.inherited.consumed]
        # Compiled files are made from a source that is consumed itself.
        read = [f for f in files if not _compiled(str(f["slot"]))]
        facts += [f for f in read if str(f["slot"]) not in whole]
        facts += parts
        names = [*packages, *ALWAYS_BOUND]
        names += [f"env:{name}" for name in seen.environment]
        names += [f"listing:{directory}" for directory in seen.listed]
        facts += [{"slot": name} for name in names]
        unique = {json.dumps(e, sort_keys=True): e for e in facts}
        if seen.whole_environment:
            return Consumption(not_shared="whole environment listed")
        return Consumption(tuple(unique[key] for key in sorted(unique)))

    def _parts(self, seen: Seen) -> tuple[list[dict[str, JSON]], set[str]]:
        """Each part that ran with its content, and the file slots those parts stand in for."""
        parts: list[dict[str, JSON]] = []
        replaced: set[str] = set()
        for file, names in seen.functions.items():
            relative = Path(file).relative_to(self.root).as_posix()
            try:
                known = split_python(Path(file).read_bytes())
            except (OSError, SyntaxError, ValueError):
                continue
            for name in names:
                slot = f"python-function:{name.split('.<locals>')[0]}"
                if slot in known:
                    parts.append(_part(relative, slot, known[slot]))
            # Only an import seen here, and no read of its text, narrows a whole file.
            if file in seen.imported and file not in seen.read:
                parts.append(_part(relative, MODULE, known[MODULE]))
                replaced.add(f"file:{relative}")
        return parts, replaced


def _part(file: str, slot: str, digest: str) -> dict[str, JSON]:
    """`python-function:<file>:<name>`, as the server looks a part up."""
    kind, _, name = slot.partition(":")
    return {"slot": f"{kind}:{file}:{name}", "digest": digest}


def _loaded(root: Path) -> list[str]:
    """Files under the root of the modules already imported."""
    installed = (*site_directories(), os.path.realpath(sys.prefix) + os.sep)
    files = (getattr(m, "__file__", None) for m in list(sys.modules.values()))
    real = (os.path.realpath(f) for f in files if f)
    inside = f"{root}{os.sep}"
    return sorted(
        f for f in real if f.startswith(inside) and not f.startswith(installed)
    )


def _touch(path: str) -> None:
    try:
        os.close(os.open(path, os.O_RDONLY))
    except OSError:
        pass


def _compiled(slot: str) -> bool:
    return "__pycache__/" in slot and slot.endswith(".pyc")


def _bound() -> list[str]:
    """Directories whose files every answer binds: the interpreter and the system."""
    system = ["/usr", "/lib", "/lib64", "/etc/ld.so.cache", "/etc/localtime"]
    devices = ["/etc/locale.alias", "/dev/null", "/dev/urandom"]
    # `os.fork` reads this process's own status to count its threads.
    own = f"/proc/{os.getpid()}/stat"
    # An editable install of this client puts its own directory on the import path.
    client = str(Path(__file__).resolve().parents[1])
    interpreter = {sys.base_prefix, sys.prefix, sys.exec_prefix}
    return sorted({*interpreter, client, *system, *devices, own})
