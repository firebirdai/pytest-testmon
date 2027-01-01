"""The prover process: one JSON request per line on stdin, one JSON reply per line on stdout.

usage: python -m testtorrent.prover [--environment VALUE] [PYTEST OPTION ...]
"""

import base64
import hashlib
import json
import os
import site
import sys
import tempfile
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from glob import glob
from pathlib import Path
from typing import Any, BinaryIO

from testtorrent import binds, trace
from testtorrent.consumed import environment
from testtorrent.observe import CONFIGURATION, Observer

_OMIT = ["__pycache__", ".pytest_cache", ".git"]
_NO_ENVIRONMENT = f"no environment value: give --environment or {binds.ENVIRONMENT}"

# No line may be sized by the project: each stays under 1 MiB whatever a run consumed.
_SET_BYTES = 900_000
# An answer shares its line with its report, which escaping can grow sixfold.
_EXTRA_BYTES = 500_000
_REPORT_BYTES = 65_536
_END = {"type": "end"}

Reply = dict[str, Any]
Entries = list[dict[str, str]]


def _warm() -> None:
    """Load the prover's own tools once: every question's process starts with them, and their versions are
    in every answer. Nothing of the project is imported."""
    from testtorrent import blocks, run  # noqa: F401 (imported for the children)


class Prover:
    """Holds the root, the pytest options, the environment's value and why nothing can be shared."""

    def __init__(self, root: Path, options: list[str]) -> None:
        self._root = root.resolve()
        self._options = list(options)
        supplied = os.environ.get(binds.ENVIRONMENT, "")
        if self._options[:1] == ["--environment"]:
            supplied, self._options = "".join(self._options[1:2]), self._options[2:]
        self._environment = binds.environment(supplied, self._options)
        # Interpreters and installed packages lying in the tree are the environment, not the tree.
        self._omitted = _environment_directories(self._root)
        self._refusal = trace.unavailable() or (None if supplied else _NO_ENVIRONMENT)
        _warm()

    def ready(self) -> Reply:
        sharing = self._refusal or True
        always = list(binds.ALWAYS_BOUND)
        return {"type": "ready", "protocol": binds.PROTOCOL, "sharing": sharing, "omit": [*_OMIT, *_omit_entries(self._root, self._omitted)], "always": always}

    def bind(self, slot: str) -> bytes | None:
        return binds.value(slot, self._environment)

    def goals(self) -> Iterator[Reply]:
        """The files pytest's own rules take tests from; nothing is imported."""
        for file in test_files(self._root):
            yield {"type": "goal", "file": file}
        yield _END

    def ask_piece(self, piece: str, asks: list[Mapping[str, str]]) -> Iterator[Reply]:
        """The asked tests of one file, in one run: the sets their answers share, then each answer."""
        tests = [a["test"] for a in asks]
        answered = self._forked(lambda: self._answer(piece, tests))
        died = answered.get("died")
        if died:
            lost = {"outcome": "fail", "not_shared": died, "report": died}
            for a in asks:
                yield {"type": "answer", "id": a["id"], **lost}
            yield _END
            return
        outcomes = answered["tests"]
        ran = [t for t in tests if outcomes[t]["outcome"] != "not_run"]
        common, extras, refusal = self._consumed(answered["ran"], ran)
        sets = _Sets()
        shared = yield from sets.tree(common)
        own: dict[str, list[str]] = {}
        # Extras too long for an answer's line are a tree of their own, sent before any answer.
        for test, entries in extras.items():
            if _size(entries) > _EXTRA_BYTES:
                own[test] = yield from sets.tree(entries)
                extras[test] = []
        for a in asks:
            test = a["test"]
            line = {"type": "answer", "id": a["id"], **outcomes[test]}
            if test in extras and refusal:
                line["not_shared"] = refusal
            elif test in extras:
                line.update({"sets": [*shared, *own.get(test, [])], "consumed": extras[test]})
            yield line
        yield from _wrote(answered["ran"])
        yield _END

    def collect(self, files: list[str]) -> Iterator[Reply]:
        """The tests of each file, from one session: imports are paid once. Which file of the session used
        an import is not observable, so every file consumes all that the session read."""
        found = self._forked(lambda: self._watched(files))
        died = found.get("died")
        if died:
            found = {"errors": dict.fromkeys(files, died), "tests": {}, "ran": None}
        sets: list[str] = []
        refusal = died
        # Sets only for a list that will name them.
        if found["ran"] is not None and len(found["errors"]) < len(files):
            common, _, refusal = self._consumed(found["ran"], [""])
            if not refusal:
                sets = yield from _Sets().tree(common)
        for file in files:
            error = found["errors"].get(file)
            for name in found["tests"].get(file, []):
                yield {"type": "test", "name": name}
            last: Reply = {"type": "collected", "file": file}
            if error:
                last.update({"error": _capped(error), "not_shared": "the file did not collect"})
            elif refusal:
                last["not_shared"] = refusal
            else:
                last.update({"sets": sets, "consumed": []})
            yield last
        yield from _wrote(found["ran"] or {})
        yield _END

    def _consumed(self, ran: Reply, tests: list[str]) -> tuple[Entries, dict[str, Entries], str | None]:
        """What every one of these tests consumed, what each consumed besides, and why the run is not
        shared. Here and not in the run's process, so that a file is cut once, whatever the number of
        pieces that executed it."""
        from testtorrent.blocks import executed

        empty: dict[str, Entries] = {test: [] for test in tests}
        if ran["refusal"] or not tests:
            return [], empty, ran["refusal"]
        lines, shared = ran["lines"], ran["shared"]
        measured = set(shared).union(*(set(files) for files in lines.values()))
        # What ran from a file the run wrote is not what the tree held: such a file is consumed whole,
        # at the value it had when the command started.
        written = measured & set(ran["wrote"])
        whole: set[str] = set()
        # Most files a test names were run only at import: one fingerprint each, whatever the tests.
        at_import = {
            path: None if path in written else executed(self._root / path, set(run)) for path, run in shared.items()
        }
        whole.update(path for path, sums in at_import.items() if sums is None)
        differing = {path for test in tests for path in lines.get(test, {})}
        everywhere = {name for path in set(shared) - differing for name in _blocks_of(path, at_import[path])}
        each: dict[str, set[str]] = {}
        for test in tests:
            files = lines.get(test, {})
            each[test] = set()
            for path in differing:
                own = files.get(path)
                if own and path not in written:
                    sums = executed(self._root / path, {*own, *shared.get(path, ())})
                    if sums is None:
                        whole.add(path)
                else:
                    sums = at_import.get(path) if path not in written else None
                each[test].update(_blocks_of(path, sums))
        # Cut after the run: the files must still be as the run read them.
        for path in sorted(measured - written):
            if _changed(self._root / path, ran["started"]):
                return [], empty, f"a file changed while the question ran: {path}"
        in_all = set.intersection(*each.values())
        everywhere |= in_all
        # A Python file testmon gives blocks for is held by those, unless something also read it as data.
        traced = [
            e for e in ran["consumed"]
            if not (e["kind"] == "read" and e["path"] in measured - whole - set(ran["data"]))
        ]
        # Files each of the tests has a block of: that they are there is said already.
        having = set.intersection(*({_path(n) for n in names} for names in each.values()))
        having |= {_path(name) for name in everywhere}
        # A file the run wrote and had not read before: only that its name was there or not is an input.
        read = {e["path"] for e in traced if e["kind"] == "read"}
        traced += [{"kind": "absent", "path": path} for path in sorted(written - read)]
        traced = _as_the_tree_has_them(self._root, traced, having, set(ran["made"]))
        common = traced + [{"kind": "block", "name": name} for name in sorted(everywhere)]
        extras = {t: [{"kind": "block", "name": n} for n in sorted(names - in_all)] for t, names in each.items()}
        return common, extras, None

    def blocks(self, files: list[str]) -> Iterator[Reply]:
        found = self._forked(lambda: self._blocks(files))
        if "died" in found:
            found = {"files": {file: [{"kind": "read", "path": file}] for file in files}}
        for file, entries in found["files"].items():
            # A file with more names than a line holds is held whole.
            if _size(entries) > _SET_BYTES:
                entries = [{"kind": "read", "path": file}]
            yield {"type": "parts", "file": file, "entries": entries}
        yield _END

    def _pytest(self, files: list[str], run: Any, *extra: str) -> int:
        from testtorrent.run import STOCK_TESTMON

        off = [part for name in ("cacheprovider", *STOCK_TESTMON) for part in ("-p", f"no:{name}")]
        fixed = ["-q", *off, f"--rootdir={self._root}"]
        import pytest  # imported in the forked child, under its watch

        paths = [str(self._root / file) for file in files]
        return int(pytest.main([*fixed, *extra, *self._options, *paths], plugins=[run]))

    def _blocks(self, files: list[str]) -> Reply:
        from testtorrent.blocks import checksums

        found: dict[str, list[dict[str, str]]] = {}
        for file in files:
            sums = checksums(self._root / file)
            if sums is None:
                # A name that is not there has nothing; `exists` answers False for a bad name too.
                there = os.path.exists(self._root / file) or "\0" in file
                found[file] = [{"kind": "read", "path": file}] if there else []
            else:
                found[file] = _entries(file, sums)
        return {"files": found}

    def _run(self, files: list[str], asked: set[str] | None, *extra: str) -> tuple[Any, int, Reply]:
        """One pytest session under the watch: its plugin, its exit and what it ran and read."""
        watching = Observer(self._root, self._omitted).watch()
        from testtorrent.blocks import Tracking  # under the watch, as pytest is
        from testtorrent.run import Run

        tracking = Tracking(self._root)
        run = Run(tracking, asked)
        status = self._pytest(files, run, *extra)
        lines, shared = tracking.finish()
        lines = {test: self._of_tree(found) for test, found in lines.items()}
        shared = self._of_tree(shared)
        consumption = watching.close()
        # Whether the run is shared is decided first: a file is cut only for an answer that is.
        refusal = self._refusal or consumption.not_shared
        # A file that did not collect has its own error; the others of a session still have their lists.
        whole = [file for file in files if file not in run.broken]
        seen = set(shared).union(*lines.values())
        if not refusal and (tracking.lost or (whole and not seen & set(whole))):
            refusal = "coverage did not measure the whole run"
        if not refusal and status not in (0, 1, 5) and not (asked is None and status == 2 and run.broken):
            refusal = f"pytest exited {status}"
        if not refusal and asked is not None and run.failures:
            refusal = "the file did not collect"
        if refusal:
            return run, status, {"refusal": " ".join(refusal.split()), "wrote": consumption.wrote}
        return run, status, {
            "refusal": None,
            "lines": {test: {p: sorted(n) for p, n in found.items()} for test, found in lines.items()},
            "shared": {path: sorted(n) for path, n in shared.items()},
            "consumed": consumption.consumed,
            "data": sorted(consumption.data),
            "started": consumption.started,
            "wrote": consumption.wrote,
            "made": consumption.made,
        }

    def _of_tree(self, measured: dict[str, set[int]]) -> dict[str, set[int]]:
        return {path: lines for path, lines in measured.items() if not environment(path, self._omitted)}

    def _watched(self, files: list[str]) -> Reply:
        """The tests of each file, why a file has none, and what the session consumed."""
        # A name that is not there would end the whole session.
        there = [file for file in files if (self._root / file).is_file()]
        errors = {file: "no such file" for file in files if file not in there}
        tests: dict[str, list[str]] = {}
        if not there:
            return {"tests": tests, "errors": errors, "ran": None}
        run, status, ran = self._run(there, None, "--collect-only")
        for name in run.collected:
            tests.setdefault(name.split("::")[0], []).append(name)
        for file in there:
            # Its own error, or that of a directory above it.
            found = [text for at, texts in run.broken.items() if file == at or file.startswith(f"{at}/") for text in texts]
            if found:
                errors[file] = "\n".join(found)
        if status not in (0, 2, 5) or (status == 2 and not run.broken):
            errors.update({file: errors.get(file) or "\n".join(run.failures) or f"pytest exited {status}" for file in there})
            tests = {}
        return {"tests": tests, "errors": errors, "ran": ran}

    def _answer(self, file: str, tests: list[str]) -> Reply:
        run, _, ran = self._run([file], set(tests))
        answers = {test: run.outcome(test) for test in tests}
        return {"tests": answers, "unasked": [t for t in run.collected if t not in tests], "ran": ran}

    def _forked(self, work: Callable[[], Reply]) -> Reply:
        """One child does one piece of work and exits, so no question sees another's imports."""
        with tempfile.TemporaryFile() as left:
            child = os.fork()
            if child == 0:
                status = 1
                try:
                    os.chdir(self._root)
                    sys.dont_write_bytecode = True
                    left.write(json.dumps(work()).encode())
                    left.flush()
                    status = 0
                except BaseException as error:  # the parent reports it as died
                    print(f"prover: {error!r}", file=sys.stderr)
                finally:
                    sys.stdout.flush()
                    os._exit(status)
            _, status = os.waitpid(child, 0)
            code = os.waitstatus_to_exitcode(status)
            left.seek(0)
            data = left.read()
        if code or not data:
            return {"died": f"the question's process exited {code} before answering"}
        return json.loads(data)


def _environment_directories(root: Path) -> tuple[str, ...]:
    """The interpreter's prefixes and the package directories that lie in the tree, as paths from its top,
    both as named and as resolved."""
    named = [sys.prefix, sys.base_prefix, sys.exec_prefix, *site.getsitepackages(), site.getusersitepackages()]
    found: set[str] = set()
    for path in {form(p) for p in named for form in (os.path.abspath, os.path.realpath)}:
        relative = os.path.relpath(path, root)
        if relative != "." and relative.split(os.sep)[0] != "..":
            found.add(Path(relative).as_posix())
    # One inside another is said by the outer one.
    return tuple(sorted(p for p in found if not any(p.startswith(f"{other}/") for other in found)))


def _omit_entries(root: Path, omitted: tuple[str, ...]) -> list[str]:
    """How `omit` says them: by name, which leaves out every entry so named, only when nothing else in
    the tree has that name; else by path, `./` first."""
    if not omitted:
        return []
    others: set[str] = set()
    for directory, names, files in os.walk(root):
        at = Path(directory).relative_to(root)
        names[:] = [n for n in names if n not in _OMIT and (at / n).as_posix() not in omitted]
        others.update(name for name in (*names, *files) if (at / name).as_posix() not in omitted)
    return [top.split("/")[-1] if top.split("/")[-1] not in others else f"./{top}" for top in omitted]


def test_files(root: Path) -> list[str]:
    """`testpaths` and `python_files` of the root's configuration, applied as pytest does."""
    from _pytest.config.findpaths import load_config_dict_from_file
    from _pytest.pathlib import fnmatch_ex

    settings: dict[str, Any] = {}
    for name in CONFIGURATION:
        if (root / name).is_file():
            found = load_config_dict_from_file(root / name)
            if found is not None:
                settings = {k: getattr(v, "value", v) for k, v in found.items()}
                break

    def listed(key: str, default: str) -> list[str]:
        value = settings.get(key) or default
        return value.split() if isinstance(value, str) else list(value)

    patterns = listed("python_files", "test_*.py *_test.py")
    skipped = listed("norecursedirs", "*.egg .* _darcs build CVS dist node_modules venv {arch}")
    files: set[str] = set()
    tops = [root / p for t in listed("testpaths", ".") for p in sorted(glob(t, root_dir=root))]
    for top in tops:
        for directory, names, entries in os.walk(top):
            names[:] = [n for n in names if not any(fnmatch_ex(p, Path(directory, n)) for p in skipped)]
            for entry in entries:
                path = Path(directory, entry)
                if entry.endswith(".py") and any(fnmatch_ex(p, path) for p in patterns):
                    files.add(path.relative_to(root).as_posix())
    return sorted(files)


def _changed(path: Path, since: int) -> bool:
    try:
        return path.stat().st_ctime_ns >= since
    except OSError:
        return True


def _capped(text: str) -> str:
    return text.encode(errors="replace")[:_REPORT_BYTES].decode(errors="ignore")


def _size(entries: Iterable[dict[str, str]]) -> int:
    return sum(len(json.dumps(entry)) + 2 for entry in entries)


def _path(block: str) -> str:
    return block.rpartition("#")[0]


def _directory(entry: Mapping[str, str]) -> tuple[int, str]:
    """Where a set puts an entry: the directory of its path; named values, which have none, first."""
    path = entry.get("path") or (_path(entry["name"]) if entry["kind"] == "block" else None)
    return (0, "") if path is None else (1, os.path.dirname(path))


class _Sets:
    """The sets of one reply. Each holds the entries of one directory and names the sets of the directories
    under it, so one label stands for all that was consumed under a directory, and two replies that used a
    directory the same way send the same content for it."""

    def __init__(self) -> None:
        self._labels = (f"s{n}" for n in range(sys.maxsize))

    def tree(self, entries: Entries) -> Generator[Reply, None, list[str]]:
        """The set lines for these entries, children first; returns the root's label, if there are any."""
        direct: dict[str, Entries] = {}
        under: dict[str, set[str]] = {}
        for entry in sorted(entries, key=lambda e: (e["kind"], e.get("path") or e.get("name"))):
            path = _directory(entry)
            direct.setdefault(path, []).append(entry)
            while path:
                under.setdefault(os.path.dirname(path), set()).add(path)
                path = os.path.dirname(path)
        if not entries:
            return []
        return [(yield from self._node("", direct, under))]

    def _node(self, path: str, direct: dict[str, Entries], under: dict[str, set[str]]) -> Generator[Reply, None, str]:
        children: list[tuple[str, str]] = []
        for child in sorted(under.get(path, ())):
            children.append((child, (yield from self._node(child, direct, under))))
        entries = [(e.get("path") or e["name"], e) for e in direct.get(path, [])]
        return (yield from self._set(entries, children, 0))

    def _set(
        self, entries: list[tuple[str, Mapping[str, str]]], children: list[tuple[str, str]], depth: int
    ) -> Generator[Reply, None, str]:
        """One set line. Too long a one is split by a byte of the hash of each name, the same everywhere."""
        consumed = [e for _, e in entries]
        labels = [label for _, label in children]
        if _size(consumed) + _size(labels) > _SET_BYTES and depth < 32:
            buckets: dict[int, tuple[list[tuple[str, Mapping[str, str]]], list[tuple[str, str]]]] = {}
            for entry in entries:
                buckets.setdefault(_byte(entry[0], depth), ([], []))[0].append(entry)
            for child in children:
                buckets.setdefault(_byte(child[0], depth), ([], []))[1].append(child)
            consumed, labels = [], []
            for byte in sorted(buckets):
                labels.append((yield from self._set(*buckets[byte], depth + 1)))
        label = next(self._labels)
        yield {"type": "set", "id": label, "consumed": consumed, **({"sets": labels} if labels else {})}
        return label


def _byte(name: str, depth: int) -> int:
    return hashlib.sha256(os.fsencode(name)).digest()[depth]


def _directory(entry: Mapping[str, str]) -> str:
    """The directory whose set holds an entry: that of its path; the root's for named values, which have none."""
    path = entry.get("path") or (_path(entry["name"]) if entry["kind"] == "block" else "")
    return os.path.dirname(path)


def _as_the_tree_has_them(root: Path, entries: Entries, having: set[str], made: set[str]) -> Entries:
    """The entries with every look at a name said by what each state of the tree has.

    A name that is there is certain when its content or a block of it is consumed, or of something
    under it. Any other look, found or missed, is the listing of the directory that decides it.
    """
    held = having | {e["path"] for e in entries if e["kind"] == "read"}
    above = {str(parent) for path in held for parent in Path(path).parents}
    listings = {e["path"] for e in entries if e["kind"] == "listing"}
    kept = [e for e in entries if e["kind"] not in ("exists", "absent", "listing")]
    for entry in entries:
        kind, path = entry["kind"], entry.get("path", "")
        if kind == "absent" or kind == "exists" and path != "." and path not in held | above:
            listings.update(_deciding(root, path, made))
    return kept + [{"kind": "listing", "path": path} for path in sorted(listings)]


def _deciding(root: Path, path: str, made: set[str], followed: int = 0) -> set[str]:
    """The directories whose listings say whether `path` is there: the nearest on its way that the tree
    has, and for a symbolic link also what decides its target, when that lies in the tree."""
    at = "."
    names = path.split("/")
    for depth, name in enumerate(names):
        here = name if at == "." else f"{at}/{name}"
        if (root / here).is_symlink() and followed < 8:
            target = os.path.relpath(os.path.realpath(root / here), root)
            if target.split(os.sep)[0] == "..":
                return {at}
            return {at} | _deciding(root, "/".join((target, *names[depth + 1 :])), made, followed + 1)
        if depth + 1 == len(names) or here in made or not (root / here).is_dir():
            return {at}
        at = here
    return {at}


def _wrote(ran: Reply) -> Iterator[Reply]:
    """The paths the run itself wrote: the swarm takes their values from before it."""
    chunk: list[str] = []
    size = 0
    for path in ran.get("wrote", []):
        grown = len(json.dumps(path)) + 2
        if chunk and size + grown > _SET_BYTES:
            yield {"type": "wrote", "paths": chunk}
            chunk, size = [], 0
        chunk.append(path)
        size += grown
    if chunk:
        yield {"type": "wrote", "paths": chunk}


def _blocks_of(path: str, checksums: list[int] | None) -> list[str]:
    return [f"{path}#{c}" for c in checksums or ()]


def _entries(path: str, checksums: list[int]) -> list[dict[str, str]]:
    return [{"kind": "block", "name": f"{path}#{c}"} for c in sorted(set(checksums))]


def serve(requests: BinaryIO, out: BinaryIO, options: list[str]) -> None:
    prover: Prover | None = None
    for line in requests:
        request = json.loads(line)
        kind = request["type"]
        if kind == "bye":
            return
        try:
            if kind == "hello":
                prover = Prover(Path(request["root"]), options)
                _write(out, prover.ready())
            elif prover is None:
                raise ValueError("no hello")
            else:
                for line in _reply(prover, kind, request):
                    _write(out, line)
        except Exception as error:  # ends the reply: the swarm counts what it asked as errored and goes on
            _write(out, {"type": "error", "reason": _capped(" ".join(repr(error).split()))})


def _write(out: BinaryIO, line: Reply) -> None:
    out.write(json.dumps(line).encode() + b"\n")
    out.flush()


def _reply(prover: Prover, kind: str, request: Mapping[str, Any]) -> Iterator[Reply]:
    match kind:
        case "goals":
            yield from prover.goals()
        case "ask_piece":
            yield from prover.ask_piece(request["piece"], request["asks"])
        case "collect":
            yield from prover.collect(request["files"])
        case "blocks":
            yield from prover.blocks(request["files"])
        case "bind":
            held = prover.bind(request["slot"])
            encoded = None if held is None else base64.b64encode(held).decode()
            yield {"type": "bound", "id": request["id"], "value": encoded}
        case _:
            raise ValueError(f"unknown request: {kind}")


def main() -> None:
    trace.under_trace()
    # The protocol keeps the real stdin and stdout; pytest and tests get neither.
    requests = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    try:
        serve(requests, out, sys.argv[1:])
    finally:
        trace.forget()


if __name__ == "__main__":
    main()
