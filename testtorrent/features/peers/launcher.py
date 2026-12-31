"""Run a suite as batches of test files, each in its own ordinary pytest process.

Holds in memory: the unstarted files, one handle and one report per slot, and
the merged report entries, until the run ends.
"""

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from pathlib import Path
from threading import Lock

# pytest's own exit codes; anything else means the peer process died.
PASSED, FAILED, NO_TESTS = 0, 1, 5
# The files of one peer's batch: it collects no other.
BATCH = "TESTTORRENT_BATCH"
OPTIONS = ("--testtorrent-peers", "--testtorrent-batch", "--junitxml", "--junit-xml")


def ignored(config, path: Path, under: Path) -> bool:
    """Whether pytest would pass over ``path`` on its way down from ``under``."""
    steps = [path, *(p for p in path.parents if under in p.parents)]
    return any(
        config.hook.pytest_ignore_collect(collection_path=step, config=config)
        for step in steps
    )


def resolved(config, argument: str) -> Path:
    return (config.invocation_params.dir / argument.partition("::")[0]).resolve()


def test_files(config) -> list[str]:
    """The test files the command names, in a stable order."""
    patterns = config.getini("python_files")
    found = {}
    for argument in config.args:
        path = resolved(config, argument)
        if path.is_file():
            found[argument] = None
            continue
        for directory, names, files in os.walk(path):
            names[:] = sorted(
                name for name in names if not name.startswith((".", "__"))
            )
            for name in sorted(files):
                file = Path(directory, name)
                matches = any(fnmatchcase(name, pattern) for pattern in patterns)
                if matches and not ignored(config, file, path):
                    found[str(file)] = None
    return list(found)


def peer_arguments(config) -> list[str]:
    """The command's options, without its paths and the launcher's own options."""
    paths = set(config.option.file_or_dir or ())
    kept, skip = [], False
    for argument in config.invocation_params.args:
        argument = str(argument)
        if skip:
            skip = False
        elif argument in OPTIONS:
            skip = True
        elif argument not in paths and not argument.startswith(
            tuple(f"{option}=" for option in OPTIONS)
        ):
            kept.append(argument)
    return kept


class Picker:
    """Which files a slot runs next: the board decides, this launcher remembers."""

    def __init__(self, files: list[str], size: int, board=None):
        self.unstarted = deque(files)
        self.size = size
        self.board = board
        self.answered = 0

    def claim(self) -> list[str]:
        """Take the next batch, preferring files that no peer has started.

        When every open file is started, a started one is taken: its peer may be
        slow or gone. An answered file is dropped. Without a board, the files are
        taken in order.
        """
        if self.board is None:
            count = min(self.size, len(self.unstarted))
            return [self.unstarted.popleft() for _ in range(count)]
        answered = self.board.answered()
        kept = [f for f in self.unstarted if self.board.name(f) not in answered]
        self.answered += len(self.unstarted) - len(kept)
        self.unstarted = deque(kept)
        questions = self.board.questions(kept) if kept else {}
        batch = []
        for file in kept:
            if not self.board.under_way(questions[file][0]):
                batch.append(file)
                if len(batch) == self.size:
                    break
        batch = batch or kept[: self.size]
        for file in batch:
            self.unstarted.remove(file)
        if starts := set().union(*(questions[file][1] for file in batch)):
            self.board.start(starts)
        return batch

    def give_back(self, batch: list[str]) -> None:
        self.unstarted.extendleft(reversed(batch))


class Launcher:
    def __init__(self, config, command: list[str], picker: Picker, directory: Path):
        self.config = config
        self.command = command
        self.picker = picker
        self.directory = directory
        self.suites: list[ElementTree.Element] = []
        self.codes: set[int] = set()
        self.retried: set[str] = set()
        self.lock = Lock()

    def claim(self) -> list[str]:
        with self.lock:
            return self.picker.claim()

    def slot(self, number: int) -> None:
        report = self.directory / f"peer-{number}.xml"
        while batch := self.claim():
            report.unlink(missing_ok=True)
            # The run's own folders, so that its ignore rules apply in the peer too.
            paths = [a for a in self.config.args if resolved(self.config, a).is_dir()]
            paths += [file for file in batch if file in self.config.args]
            only = os.pathsep.join(str(resolved(self.config, f)) for f in batch)
            done = subprocess.run(
                [*self.command, f"--junitxml={report}", *paths],
                capture_output=True,
                text=True,
                errors="replace",
                # A library's putenv is inherited unless the environment is named.
                env=dict(os.environ) | {BATCH: only},
            )
            with self.lock:
                self.finished(batch, done, report)

    def finished(self, batch, done, report: Path) -> None:
        sys.stdout.write(done.stdout + done.stderr)
        sys.stdout.flush()
        code = done.returncode
        if code not in (PASSED, FAILED, NO_TESTS) and batch[0] not in self.retried:
            # The batch is lost with its peer; another one picks it up.
            self.retried.add(batch[0])
            self.picker.give_back(batch)
            return
        self.codes.add(code if code >= 0 else 3)
        if report.is_file():
            self.suites.extend(ElementTree.parse(report).getroot().iter("testsuite"))

    def exit_code(self) -> int:
        worst = self.codes - {PASSED, NO_TESTS}
        if worst:
            return max(worst)
        if PASSED in self.codes or self.picker.answered:
            return PASSED
        return NO_TESTS


def run_peers(config, board=None) -> int:
    """Run the command's test files as peers and return the worst exit code."""
    count = config.option.testtorrent_peers
    command = [sys.executable, "-m", "pytest", "--testtorrent", *peer_arguments(config)]
    with tempfile.TemporaryDirectory(prefix="testtorrent-peers-") as temporary:
        picker = Picker(test_files(config), config.option.testtorrent_batch, board)
        launcher = Launcher(config, command, picker, Path(temporary))
        with ThreadPoolExecutor(count) as slots:
            list(slots.map(launcher.slot, range(count)))
        if config.option.xmlpath:
            merged = ElementTree.Element("testsuites")
            merged.extend(launcher.suites)
            ElementTree.ElementTree(merged).write(
                config.option.xmlpath, encoding="utf-8", xml_declaration=True
            )
    if picker.answered:
        print(f"TestTorrent: {picker.answered} files already answered, not run")
    return launcher.exit_code()
