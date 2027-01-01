"""The prover process: one JSON request per line on stdin, one JSON reply per line on stdout.

usage: python -m testtorrent.prover [PYTEST OPTION ...]
"""

import base64
import json
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from glob import glob
from pathlib import Path
from typing import Any, BinaryIO

from testtorrent import binds, trace
from testtorrent.observe import CONFIGURATION, Observer

_OMIT = ["__pycache__", ".pytest_cache", ".git"]
_OPTIONS = "command-line options"

Reply = dict[str, Any]


@dataclass
class _Ran:
    """Holds one watched run: its plugin, its exit and each asked test's consumed entries."""

    run: Any
    status: int
    refusal: str | None
    consumed: dict[str, list[dict[str, str]]]


class Prover:
    """Holds the root, the pytest options and why nothing can be shared."""

    def __init__(self, root: Path, options: list[str]) -> None:
        self._root = root.resolve()
        self._options = options
        self._unavailable = trace.unavailable()
        # No kind of consumed entry names an option, so an answer under one is not shared.
        flagged = options or sys.flags.optimize or sys.warnoptions
        self._refusal = self._unavailable or (_OPTIONS if flagged else None)

    def ready(self) -> Reply:
        sharing = self._unavailable or True
        always = list(binds.ALWAYS_BOUND)
        return {"type": "ready", "protocol": binds.PROTOCOL, "sharing": sharing, "omit": _OMIT, "always": always}

    def goals(self) -> Reply:
        """The files pytest's own rules take tests from; nothing is imported."""
        return {"type": "goals", "files": test_files(self._root)}

    def ask_piece(self, piece: str, asks: list[Mapping[str, str]]) -> Reply:
        """The asked tests of one file, in one run."""
        tests = [a["test"] for a in asks]
        answered = self._forked(lambda: self._answer(piece, tests))
        died = answered.get("died")
        if died:
            lost = {"outcome": "fail", "not_shared": died, "report": died}
            answered = {"tests": {t: lost for t in tests}, "unasked": []}
        answers = [{"id": a["id"], **answered["tests"][a["test"]]} for a in asks]
        return {"type": "answers", "piece": piece, "answers": answers, "unasked": answered["unasked"]}

    def collect(self, file: str, consumed: bool = False) -> Reply:
        """The tests of a file; asked for `consumed`, also what the list of them depends on."""
        work = self._watched if consumed else self._collect
        found = self._forked(lambda: work(file))
        if "died" in found:
            found = {"tests": [], "error": found["died"]}
        return {"type": "collected", "file": file, **found}

    def blocks(self, files: list[str]) -> Reply:
        found = self._forked(lambda: self._blocks(files))
        if "died" in found:
            found = {"files": {file: [{"kind": "read", "path": file}] for file in files}}
        return {"type": "blocks", **found}

    def _pytest(self, file: str, run: Any, *extra: str) -> int:
        from testtorrent.run import STOCK_TESTMON

        off = [part for name in ("cacheprovider", *STOCK_TESTMON) for part in ("-p", f"no:{name}")]
        fixed = ["-q", *off, f"--rootdir={self._root}"]
        import pytest  # imported in the forked child, under its watch

        return int(pytest.main([*fixed, *extra, *self._options, str(self._root / file)], plugins=[run]))

    def _collect(self, file: str) -> Reply:
        from testtorrent.run import Run

        run = Run(None, None)
        status = self._pytest(file, run, "--collect-only")
        if run.failures or status not in (0, 5):
            return {"tests": [], "error": "\n".join(run.failures) or f"pytest exited {status}"}
        return {"tests": run.collected}

    def _blocks(self, files: list[str]) -> Reply:
        from testtorrent.blocks import checksums

        found: dict[str, list[dict[str, str]]] = {}
        for file in files:
            sums = checksums(self._root / file)
            if sums is None:
                # Only a name that is not there is absent; `exists` answers False for a bad name too.
                there = os.path.exists(self._root / file) or "\0" in file
                kind = "read" if there else "absent"
                found[file] = [{"kind": kind, "path": file}]
            else:
                found[file] = _entries(file, sums)
        return {"files": found}

    def _run(self, file: str, asked: set[str] | None, *extra: str) -> "_Ran":
        """One pytest run of a file under the watch, and what it consumed or why that is not shared."""
        watching = Observer(self._root).watch()
        from testtorrent.blocks import Tracking, executed  # under the watch, as pytest is
        from testtorrent.run import Run

        tracking = Tracking(self._root)
        run = Run(tracking, asked)
        status = self._pytest(file, run, *extra)
        lines, shared = tracking.finish()
        measured = set(shared).union(*(set(files) for files in lines.values()))
        used: dict[str, list[dict[str, str]]] = {}
        whole: set[str] = set()
        # Most files a test names were run only at import: one fingerprint each, whatever the tests.
        at_import = {path: executed(self._root / path, ran) for path, ran in shared.items()}
        for test in asked or [""]:
            files = lines.get(test, {})
            used[test] = []
            for path in sorted({*files, *shared}):
                own = files.get(path)
                sums = executed(self._root / path, {*own, *shared.get(path, ())}) if own else at_import[path]
                if sums is None:
                    whole.add(path)
                else:
                    used[test] += _entries(path, sums)
        consumption = watching.close()
        refusal = self._refusal or consumption.not_shared
        if not refusal and (tracking.lost or file not in measured):
            refusal = "coverage did not measure the whole run"
        if not refusal and status not in (0, 1, 5):
            refusal = f"pytest exited {status}"
        if not refusal and run.failures:
            refusal = "the file did not collect"
        # A Python file testmon gives blocks for is held by those, unless something also read it as data.
        traced = [
            e for e in consumption.consumed
            if not (e["kind"] == "read" and e["path"] in measured - whole - consumption.data)
        ]
        consumed = {test: traced + entries for test, entries in used.items()}
        return _Ran(run, status, " ".join(refusal.split()) if refusal else None, consumed)

    def _watched(self, file: str) -> Reply:
        """The tests of a file with what collecting them consumed."""
        ran = self._run(file, None, "--collect-only")
        if ran.run.failures or ran.status not in (0, 5):
            return {"tests": [], "error": "\n".join(ran.run.failures) or f"pytest exited {ran.status}"}
        if ran.refusal:
            return {"tests": ran.run.collected, "not_shared": ran.refusal}
        return {"tests": ran.run.collected, "consumed": ran.consumed[""]}

    def _answer(self, file: str, tests: list[str]) -> Reply:
        ran = self._run(file, set(tests))
        answers: Reply = {}
        for test in tests:
            answer = ran.run.outcome(test)
            if answer["outcome"] != "not_run":
                if ran.refusal:
                    answer["not_shared"] = ran.refusal
                else:
                    answer["consumed"] = ran.consumed[test]
            answers[test] = answer
        return {"tests": answers, "unasked": [t for t in ran.run.collected if t not in tests]}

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


def _entries(path: str, checksums: list[int]) -> list[dict[str, str]]:
    return [{"kind": "block", "name": f"{path}#{c}"} for c in sorted(set(checksums))]


def serve(requests: BinaryIO, out: BinaryIO, options: list[str]) -> None:
    prover: Prover | None = None
    root = Path()
    for line in requests:
        request = json.loads(line)
        kind = request["type"]
        if kind == "bye":
            return
        try:
            if kind == "hello":
                root = Path(request["root"])
                prover = Prover(root, options)
                reply = prover.ready()
            elif prover is None:
                raise ValueError("no hello")
            else:
                reply = _reply(prover, root, kind, request)
        except Exception as error:  # the swarm counts what it asked as errored and goes on
            reply = {"type": "error", "reason": " ".join(repr(error).split())}
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


def _reply(prover: Prover, root: Path, kind: str, request: Mapping[str, Any]) -> Reply:
    match kind:
        case "goals":
            return prover.goals()
        case "ask_piece":
            return prover.ask_piece(request["piece"], request["asks"])
        case "collect":
            return prover.collect(request["file"], request.get("consumed", False))
        case "blocks":
            return prover.blocks(request["files"])
        case "bind":
            held = binds.value(request["slot"], root)
            encoded = None if held is None else base64.b64encode(held).decode()
            return {"type": "bound", "id": request["id"], "value": encoded}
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
