"""The prover process: one JSON request per line on stdin, one JSON reply per line on stdout.

usage: python -m testtorrent.prover [PYTEST OPTION ...]
"""

import base64
import json
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from glob import glob
from pathlib import Path
from typing import Any, BinaryIO

from testtorrent import binds, trace
from testtorrent.observe import CONFIGURATION, Observer

_OMIT = ["__pycache__", ".pytest_cache"]
_OPTIONS = "command-line options"

Reply = dict[str, Any]


class _Reports:
    """A pytest plugin collecting what one run reported."""

    def __init__(self) -> None:
        self.tests: list[Any] = []
        self.failures: list[str] = []

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.tests.append(report)

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.failures.append(report.longreprtext)

    def results(self) -> list[Reply]:
        """One outcome per test: the worst of its set-up, call and clean-up."""
        found: dict[str, str] = {}
        for report in self.tests:
            if report.failed:
                found[report.nodeid] = "fail"
            elif report.skipped:
                found.setdefault(report.nodeid, "skip")
            elif report.when == "call":
                found.setdefault(report.nodeid, "pass")
        return [{"id": i, "outcome": o} for i, o in found.items()]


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
        return {"type": "ready", "protocol": 1, "sharing": sharing, "omit": _OMIT}

    def goals(self) -> Reply:
        """A question for each file pytest's own rules take tests from; nothing is imported."""
        questions = [_question(f) for f in test_files(self._root)]
        return {"type": "goals", "questions": questions}

    def ask(self, id: str, question: Mapping[str, Any]) -> Reply:
        file = question["parameters"]["file"]
        answered = self._forked(lambda: self._answer(file))
        if "died" in answered:
            reason = answered["died"]
            answered = {"outcome": "fail", "not_shared": reason, "report": reason}
        return {"type": "answer", "id": id, **answered}

    def _answer(self, file: str) -> Reply:
        """The whole file in one run, and what that run read."""
        watching = Observer(self._root).watch()
        import pytest  # imported in the forked child, under its watch

        reports = _Reports()
        fixed = ["-q", "-p", "no:cacheprovider", f"--rootdir={self._root}"]
        target = str(self._root / file)
        status = int(pytest.main([*fixed, *self._options, target], plugins=[reports]))
        consumption = watching.close()
        failed = reports.failures or any(r.failed for r in reports.tests) or status not in (0, 5)
        reply: Reply = {"outcome": "fail" if failed else "pass", "tests": reports.results()}
        if failed:
            shown = [r.longreprtext for r in reports.tests if r.failed] + reports.failures
            report = "\n".join(shown) or f"pytest exited {status}"
            reply["report"] = report.encode()[:65536].decode(errors="ignore")
        refusal = self._refusal or consumption.not_shared
        if refusal:
            reply["not_shared"] = " ".join(refusal.split())
        else:
            reply["consumed"] = list(consumption.consumed)
        return reply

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


def _question(file: str) -> Reply:
    return {
        "ref": file,
        "piece": file,
        "rule": "pytest.file",
        "ruleVersion": "1",
        "phase": "body",
        "parameters": {"file": file},
        "outputs": {},
    }


def serve(requests: BinaryIO, out: BinaryIO, options: list[str]) -> None:
    prover: Prover | None = None
    root = Path()
    for line in requests:
        request = json.loads(line)
        kind = request["type"]
        if kind == "bye":
            return
        if kind == "hello":
            root = Path(request["root"])
            prover = Prover(root, options)
            reply = prover.ready()
        elif prover is None:
            raise ValueError("no hello")
        elif kind == "goals":
            reply = prover.goals()
        elif kind == "ask":
            reply = prover.ask(request["id"], request["question"])
        elif kind == "bind":
            held = binds.value(request["slot"])
            encoded = None if held is None else base64.b64encode(held).decode()
            reply = {"type": "bound", "id": request["id"], "value": encoded}
        elif kind == "piece_done":
            reply = {"type": "done"}
        else:
            raise ValueError(f"unknown request: {kind}")
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


def main() -> None:
    # The protocol keeps the real stdin and stdout; pytest and tests get neither.
    requests = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    serve(requests, out, sys.argv[1:])


if __name__ == "__main__":
    main()
