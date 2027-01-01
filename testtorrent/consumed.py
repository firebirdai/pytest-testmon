"""strace output to consumed names, or "not shared" with its reason."""

import os
import re
import stat as modes
from collections import Counter
from dataclasses import dataclass, field

_CREATE = ("mkdir", "mkdirat", "mknod", "mknodat")
_MOVE = ("rename", "renameat", "renameat2", "link", "linkat", "symlink", "symlinkat")
_CHANGE = ("unlink", "unlinkat", "rmdir", "chmod", "fchmodat", "chown", "fchownat", "utimensat", "truncate")
# These learn only whether a name is there.
_EXISTS = ("stat", "lstat", "newfstatat", "fstatat64", "statx", "access", "faccessat", "faccessat2", "statfs")
_OPENS_TO_WRITE = re.compile("O_WRONLY|O_RDWR|O_CREAT|O_TRUNC")
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"(\.\.\.)?')
_NOT_A_READ = re.compile("O_WRONLY|O_PATH|O_DIRECTORY")
_ANNOTATION = re.compile(r"<(/[^>]*)>")
_ESCAPE = re.compile(rb"\\([0-7]{1,3}|.)")
_LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"v": b"\x0b", b"f": b"\x0c"}


class _Refused(Exception):
    """Something the trace shows cannot be named; the message is the reason."""


@dataclass
class Read:
    """What was read or looked for inside the root, by slot ("file:x" or "listing:x", True when present)."""

    slots: dict[str, bool] = field(default_factory=dict)
    # How often each file of the root was opened for reading; a compiled file counts for its source.
    opens: Counter[str] = field(default_factory=Counter)
    # What the run created, wrote, renamed or removed: its outputs.
    wrote: set[str] = field(default_factory=set)
    # Of those, the names that were not there before: directories made and rename targets.
    made: set[str] = field(default_factory=set)
    not_shared: str | None = None


def source_of(path: str) -> str:
    """The source a compiled file of `__pycache__` was made from; any other path itself."""
    directory, found, name = path.rpartition("__pycache__/")
    if not found or not name.endswith(".pyc"):
        return path
    return f"{directory}{name.split('.')[0]}.py"


def _under(path: str, directory: str) -> str | None:
    """`path` from `directory`, empty for the directory itself; None when not under it."""
    top = directory.rstrip("/")
    if path == top:
        return ""
    return path[len(top) + 1 :] if path.startswith(top + "/") else None


def _unescape(text: str) -> str:
    def one(match: "re.Match[bytes]") -> bytes:
        code = match[1]
        if code[:1] in b"01234567":
            return bytes([int(code, 8) & 255])
        return _LETTERS.get(code, code)

    return os.fsdecode(_ESCAPE.sub(one, text.encode("utf-8", "surrogateescape")))


class _Reading:
    """The names one question touched inside the root."""

    def __init__(self, root: str, imports: frozenset[str], omitted: tuple[str, ...]) -> None:
        self.root = root
        # Directories of the tree that are the environment: interpreters and installed packages.
        self.omitted = omitted
        # Directories imports search: a new file there changes what a name means.
        self.imports = imports
        self.read_ = Read()
        self.created: set[str] = set()
        # Read, and gone when looked at after the run.
        self.gone: set[str] = set()
        self.half: dict[str, str] = {}
        self.seen = False
        # Each process's working directory, one cell shared by its threads.
        self.cwd: dict[str, list[str]] = {}

    def line(self, text: str) -> None:
        rest = text.lstrip(" ")
        pid = rest[: len(rest) - len(rest.lstrip("0123456789"))]
        rest = rest[len(pid) :].lstrip(" ")
        self.seen = True
        if rest.startswith(("+++", "---")):
            return
        elif rest.endswith("<unfinished ...>"):
            self.half[pid] = rest[: -len("<unfinished ...>")]
        elif rest.startswith("<... "):
            _, found, tail = rest.partition("resumed>")
            if found and pid in self.half:
                self.call(pid, self.half[pid] + tail)
        else:
            self.call(pid, rest)

    def call(self, pid: str, text: str) -> None:
        name, opened, rest = text.partition("(")
        if name.startswith("clone") and "CLONE_UNTRACED" in rest:
            raise _Refused("a process the trace did not follow")
        args, returns, returned = rest.rpartition(" = ")
        if not opened or not returns:
            return
        failed = returned.startswith("-1")
        absent = failed and ("ENOENT" in returned or "ENOTDIR" in returned)
        here = self.cwd.setdefault(pid, [self.root])
        if name in ("clone", "clone3", "fork", "vfork"):
            child = returned.split()[0]
            if not failed:
                self.cwd.setdefault(child, here if "CLONE_FS" in args else list(here))
            return
        if name in ("getdents64", "fchdir"):
            found = _ANNOTATION.search(args)
            if found and not failed:
                if name == "fchdir":
                    here[0] = found[1]
                else:
                    self.listing(found[1])
            return
        # `getcwd` answers with a path and takes none.
        first = None if name == "getcwd" else self.quoted(args)
        if name == "utimensat" and (first is None or not first[0]) and not failed:
            found = _ANNOTATION.search(args)
            if found:
                self.writes(found[1])
        if first is None or not first[0]:
            return
        path = self.resolve(args[: first[1]], first[0], here[0])
        if name == "chdir":
            if not failed:
                here[0] = path
            return
        if name in _CREATE:
            if not failed:
                self.created.add(path)
                self.writes(path, made=True)
            return
        if name in _MOVE:
            tail = args[first[2] :]
            to = self.quoted(tail)
            if to is None:
                return
            if not failed:
                target = self.resolve(tail[: to[1]], to[0], here[0])
                self.created.add(target)
                self.writes(target, made=name.startswith("rename"))
                if name.startswith("rename"):
                    self.writes(path)
            if not name.startswith("symlink"):
                self.read(path, absent)
            return
        if name in _CHANGE:
            if not failed:
                self.writes(path)
            return
        flags = args[first[2] :]
        if not failed and (name == "creat" or name.startswith("open") and _OPENS_TO_WRITE.search(flags)):
            self.writes(path)
        if name.startswith("open") or name == "creat":
            if not failed and ("O_TRUNC" in flags or "O_EXCL" in flags or name == "creat"):
                self.created.add(path)
                return
        if failed and not absent:
            return
        # SHORTCUT: a write-only create or append reads nothing; the old size `tell()` gives goes unseen.
        if not failed and name.startswith("open") and "O_WRONLY|O_CREAT" in flags:
            return
        if not failed and name.startswith("open") and not _NOT_A_READ.search(flags):
            relative = _under(path, self.root)
            if relative is not None and path not in self.created and not environment(relative, self.omitted):
                source = source_of(relative)
                self.read_.opens[source] += 1
                # A program whose import read the compiled file depends on the source it came from.
                if source != relative and os.path.isfile(os.path.join(self.root, source)):
                    self.note("file", source, True)
        self.read(path, absent, name in _EXISTS)

    def quoted(self, args: str) -> tuple[str, int, int] | None:
        """The first C string among `args`, with where it starts and ends."""
        found = _STRING.search(args)
        if found is None:
            return None
        if found[2]:
            raise _Refused("a path cut short in the trace")
        return _unescape(found[1]), found.start(), found.end()

    def resolve(self, before: str, path: str, cwd: str) -> str:
        found = _ANNOTATION.search(before)
        return os.path.normpath(os.path.join(found[1] if found else cwd, path))

    def writes(self, path: str, made: bool = False) -> None:
        relative = _under(path, self.root)
        # No root holds `.git` or a cache directory, so there is nothing to say about them.
        if relative and not (environment(relative, self.omitted) or _cache(relative) or relative.split("/")[0] == ".git"):
            self.read_.wrote.add(relative)
            if made:
                self.read_.made.add(relative)

    def read(self, path: str, absent: bool, exists: bool = False, listed: bool = False) -> None:
        relative = _under(path, self.root)
        # Outside the tree is the environment, which one value names; so are installed packages.
        if relative is None or path in self.created or environment(relative, self.omitted):
            return
        if relative == ".git" or relative.startswith(".git/"):
            return
        if _cache(relative):
            # No root holds a cache directory. Compiled files are made from consumed sources, and a look
            # at the directory reads nothing; a file there, or a module that could be, is in no state.
            looked = relative.endswith(("__pycache__", ".pytest_cache"))
            if listed and looked and path in self.imports:
                raise _Refused("a file in a cache directory")
            if not (looked or relative.endswith(".pyc")):
                raise _Refused("a file in a cache directory")
            return
        if listed:
            return self.note("listing", relative, True)
        if absent:
            return self.note("file", relative, False)
        if exists:
            return self.note("exists", relative, True)
        try:
            mode = os.stat(path).st_mode
        except OSError:
            self.gone.add(relative)
            return
        if modes.S_ISDIR(mode):
            return self.note("listing", relative, True)
        return self.note("file", relative, True)

    def listing(self, path: str) -> None:
        self.read(path, False, listed=True)

    def note(self, kind: str, relative: str, present: bool) -> None:
        """The first sighting of a name stands: a later one may follow the question's own change."""
        self.read_.slots.setdefault(f"{kind}:{relative or '.'}", present)


def _cache(relative: str) -> bool:
    return any(part in ("__pycache__", ".pytest_cache") for part in relative.split("/"))


def environment(relative: str, omitted: tuple[str, ...]) -> bool:
    """Whether a path of the tree is an installed package or part of an interpreter that lies in it."""
    if any(part in ("site-packages", "dist-packages") for part in relative.split("/")):
        return True
    return any(relative == top or relative.startswith(f"{top}/") for top in omitted)


def from_trace(root: str, trace: str, imports: frozenset[str], omitted: tuple[str, ...]) -> Read:
    reading = _Reading(root.rstrip("/"), imports, omitted)
    try:
        for text in trace.split("\n"):
            if text:
                reading.line(text)
        if not reading.seen:
            raise _Refused("no file trace")
        for relative in sorted(reading.gone):
            if relative not in reading.read_.wrote:
                raise _Refused(f"a file gone before it was read: {relative}")
            reading.note("file", relative, True)
    except _Refused as refused:
        return Read(not_shared=str(refused))
    return reading.read_
