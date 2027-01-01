"""strace output to consumed names, or "not shared" with its reason."""

import os
import re
import stat as modes
from collections import Counter
from dataclasses import dataclass, field

_PROBES = (".git", ".git/pyvenv.cfg", ".git/conda-meta/history")
_BUILTIN = ("/dev/null", "/dev/random", "/dev/urandom", "/proc/self", "/etc/ld.so.preload")
_CREATE = ("mkdir", "mkdirat", "mknod", "mknodat")
_MOVE = ("rename", "renameat", "renameat2", "link", "linkat", "symlink", "symlinkat")
_CHANGE = ("unlink", "unlinkat", "rmdir", "chmod", "fchmodat", "chown", "fchownat", "utimensat", "chdir")
# These learn only whether a name is there.
_EXISTS = ("stat", "lstat", "newfstatat", "fstatat64", "statx", "access", "faccessat", "faccessat2")
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"(\.\.\.)?')
_NOT_A_READ = re.compile("O_WRONLY|O_PATH|O_DIRECTORY")
_ANNOTATION = re.compile(r"<(/[^>]*)>")
_ESCAPE = re.compile(rb"\\([0-7]{1,3}|.)")
_LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"v": b"\x0b", b"f": b"\x0c"}


class _Refused(Exception):
    """Something the trace shows cannot be named; the message is the reason."""


@dataclass
class Read:
    """Files by slot ("file:x" or "listing:x", True when present) and installed paths read."""

    slots: dict[str, bool] = field(default_factory=dict)
    installed: dict[str, None] = field(default_factory=dict)
    # How often each file of the root was opened for reading.
    opens: Counter[str] = field(default_factory=Counter)
    not_shared: str | None = None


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
    """The names one question touched."""

    def __init__(self, root: str, bound: tuple[str, ...]) -> None:
        self.root = root
        self.bound = bound
        self.read_ = Read()
        self.created: set[str] = set()
        self.alive: set[str] = set()
        self.half: dict[str, str] = {}
        self.first: str | None = None

    def line(self, text: str) -> None:
        rest = text.lstrip(" ")
        pid = rest[: len(rest) - len(rest.lstrip("0123456789"))]
        rest = rest[len(pid) :].lstrip(" ")
        if self.first is None:
            self.first = pid
        if rest.startswith("+++"):
            self.alive.discard(pid)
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
        args, returns, returned = rest.rpartition(" = ")
        if not opened or not returns:
            return
        failed = returned.startswith("-1")
        absent = failed and ("ENOENT" in returned or "ENOTDIR" in returned)
        if name in ("clone", "clone3", "fork", "vfork"):
            child = re.match(r"[0-9]+", returned)
            if child and child[0] != "0":
                self.alive.add(child[0])
            return
        if name == "connect":
            if "AF_INET" in args:
                raise _Refused("network")
            if "AF_UNIX" in args and "/nscd/socket" not in args:
                raise _Refused("service")
            return
        if name in ("sendto", "sendmsg", "sendmmsg"):
            if "sa_family=AF_INET" in args:
                raise _Refused("network")
            return
        if name == "getdents64":
            found = _ANNOTATION.search(args)
            if found and not failed:
                self.listing(found[1])
            return
        # The first process may start the question; another program reads its environment unseen.
        if name in ("execve", "execveat") and not failed and pid != self.first:
            raise _Refused("subprocess environment")
        first = self.quoted(args)
        if first is None or not first[0]:
            return
        path = self.resolve(args[: first[1]], first[0])
        if "/.pytest_cache/v/" in path:
            raise _Refused("another question's answer")
        if name in _CREATE:
            if not failed:
                self.created.add(path)
            return
        if name in _MOVE:
            tail = args[first[2] :]
            to = self.quoted(tail)
            if to is None:
                return
            if not failed:
                self.created.add(self.resolve(tail[: to[1]], to[0]))
            if not name.startswith("symlink"):
                self.read(path, absent)
            return
        if name in _CHANGE:
            return
        flags = args[first[2] :]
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
            if relative is not None and path not in self.created:
                self.read_.opens[relative] += 1
        self.read(path, absent, name in _EXISTS)

    def quoted(self, args: str) -> tuple[str, int, int] | None:
        """The first C string among `args`, with where it starts and ends."""
        found = _STRING.search(args)
        if found is None:
            return None
        if found[2]:
            raise _Refused("a path cut short in the trace")
        return _unescape(found[1]), found.start(), found.end()

    def resolve(self, before: str, path: str) -> str:
        found = _ANNOTATION.search(before)
        joined = os.path.join(found[1] if found else self.root, path)
        return os.path.normpath(joined)

    def read(self, path: str, absent: bool, exists: bool = False) -> None:
        if path in self.created or _cache(path):
            return
        if any(_under(path, prefix) is not None for prefix in _BUILTIN):
            return
        if _installed(path):
            if not absent:
                self.read_.installed[path] = None
            return
        # A prefix holding the root binds nothing inside it; one inside the root, such as its venv, does.
        for prefix in self.bound:
            if _under(path, prefix) is not None and _under(self.root, prefix) is None:
                return
        relative = _under(path, self.root)
        if relative is not None:
            if relative == ".git" or relative.startswith(".git/"):
                if relative in _PROBES:
                    return
                raise _Refused("a file outside the root")
            if absent:
                return self.note("file", relative, False)
            if exists:
                return self.note("exists", relative, True)
            try:
                mode = os.stat(path).st_mode
            except OSError:
                raise _Refused("a file gone before it was read") from None
            if modes.S_ISDIR(mode):
                return self.listing(path)
            return self.note("file", relative, True)
        for prefix in self.bound:
            if _under(path, prefix) is not None or _under(prefix, path) is not None:
                return
        # pytest looks for its configuration above the root; nothing there is nothing read.
        if absent and _under(self.root, os.path.dirname(path)) is not None:
            return
        if _under(self.root, path) is None:
            raise _Refused("a file outside the root")

    def listing(self, path: str) -> None:
        if path in self.created or _cache(path):
            return
        if _installed(path):
            self.read_.installed[path] = None
            return
        relative = _under(path, self.root)
        if relative is None:
            return self.read(path, False)
        self.note("listing", relative, True)

    def note(self, kind: str, relative: str, present: bool) -> None:
        """The first sighting of a name stands: a later one may follow the question's own change."""
        self.read_.slots.setdefault(f"{kind}:{relative or '.'}", present)


def _cache(path: str) -> bool:
    return "/__pycache__" in path or "/.pytest_cache" in path


def _installed(path: str) -> bool:
    return "/site-packages" in path or "/dist-packages" in path


def from_trace(root: str, trace: str, bound: tuple[str, ...]) -> Read:
    reading = _Reading(root.rstrip("/"), bound)
    try:
        for text in trace.split("\n"):
            if text:
                reading.line(text)
        if reading.alive:
            raise _Refused("a thread or process still alive")
        if reading.first is None:
            raise _Refused("no file trace")
    except _Refused as refused:
        return Read(not_shared=str(refused))
    return reading.read_
