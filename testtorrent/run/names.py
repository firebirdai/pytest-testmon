"""What this run holds for a name: read from the root, absent from it, or bound.

From graph.md, "Names and content":

> **The root holds it.** A `file:` or `listing:` name with content is read from the root.
>
> A file can change after the root is made and before a test reads it. The client hashes what each question actually read, and when that is not what the run's root holds for the name, it does not report the answer, and the server refuses such a report too.
"""

from pathlib import Path

from testtorrent.observe.scope import Scope
from testtorrent.observe.seams import Binds, Changed, NotShared
from testtorrent.revision import Revision, file_digest


class RootNames:
    """The names of one run, resolved against its root and its binds."""

    def __init__(self, directory: Path, revision: Revision, binds: Binds) -> None:
        """Resolve names of one directory."""
        self.directory = directory
        self.revision = revision
        self.binds = binds
        self.changed = 0

    def consume(self, scope: Scope, slot: str) -> None:
        """Record a name with what this run holds for it; raise NotShared."""
        kind, _, path = slot.partition(":")
        if kind == "listing" and path in self.revision.listed:
            scope.consumed(slot, self.revision.listed[path])
            return
        if kind == "file" and path in self.revision.held:
            self._check(path)
            scope.consumed(slot, self.revision.held[path])
            return
        if kind == "file":
            found = self.directory / path
            if found.is_dir():
                return
            if not (self.revision.cannot_answer(path) or found.exists()):
                scope.consumed(slot, None)
                return
            if not self.revision.cannot_answer(path):
                self._refuse(path)
        answered = self.binds.answered(slot)
        if answered is None:
            raise NotShared(slot)
        question, digest = answered
        if kind in ("file", "listing"):
            scope.consumed(slot, digest)
        else:
            scope.depends(question, digest)

    def content(self, path: str) -> bytes:
        """Give the bytes of a held file, as the root holds them; raise NotShared."""
        if path not in self.revision.held:
            raise NotShared(f"file:{path}")
        self._check(path)
        return (self.directory / path).read_bytes()

    def _check(self, path: str) -> None:
        """Require that a held file still has the bytes the root holds."""
        # SHORTCUT: hashes on every use; cache by file status when a large suite shows the cost.
        found = self.directory / path
        if not found.is_file() or file_digest(found) != self.revision.held[path]:
            self._refuse(path)

    def _refuse(self, path: str) -> None:
        """Count one answer kept back by a changed file, and say which."""
        self.changed += 1
        raise Changed(f"file:{path}")
