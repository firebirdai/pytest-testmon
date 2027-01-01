"""The Session the parent is passed: the ensure step, one peer's parts, what holds, the release."""

import random
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from testtorrent.answer import Answerer
from testtorrent.ensure import Walk, connect, ensure_root
from testtorrent.feed import Events
from testtorrent.observe import Consumed, Observer
from testtorrent.outside import Outside, holding_among
from testtorrent.parent import Left, Standing, Trouble
from testtorrent.peer import Parts, Tools, run_peer
from testtorrent.pick import Pick
from testtorrent.questions import Names
from testtorrent.report import Reporter, standing
from testtorrent.settings import Settings
from testtorrent.sides import PytestSide
from testtorrent.types import Consumption, Opened
from testtorrent.wire.run import Runs


class Side(PytestSide, Protocol):
    """Pytest as the swarm needs it: answering, the project's test files and what failed here."""

    def say(self, line: str) -> None: ...

    def test_files(self) -> Sequence[str]: ...

    def troubles(self) -> Sequence[Trouble]: ...


class Swarm:
    """Holds settings and collaborators: constant."""

    def __init__(
        self,
        settings: Settings,
        pytest: Side,
        name: Names,
        consumed: Consumed,
        project: Callable[[str, str, str], Walk],
        environment: str,
        keep: str,
    ) -> None:
        self._settings = settings
        self._pytest = pytest
        self._name = name
        self._observer = Observer(settings.directory, consumed)
        self._project = project
        self._environment = environment
        self._keep = keep
        self._own: tuple[Runs, Outside, Reporter] | None = None
        self._bound: set[str] = set()

    def traceable(self) -> bool:
        return self._observer.unavailable() is None

    def say(self, line: str) -> None:
        self._pytest.say(line)

    def ensure(self) -> Opened:
        with connect(self._settings.url, self._settings.api_key) as client:
            return ensure_root(
                client,
                self._settings.directory,
                self._environment,
                test_files=self._pytest.test_files(),
                keep=self._keep,
                project=self._project,
            )

    def standing(self, opened: Opened) -> Standing:
        runs, outside, report = self._ensured(opened)
        # The ensure step's own binds and owed splits, so that its plan says what holds.
        while answers := [
            a
            for a in outside.answer(runs.read(opened.run, None, 1000))
            if a.question not in self._bound
        ]:
            self._bound.update(a.question for a in answers)
            by_question = {a.question: a for a in answers}
            for started in report.announce(list(by_question)):
                report.land(by_question[started.question], started)
        found, to_ask, failures = standing(runs, opened.run)
        return Standing(found, to_ask, tuple(failures))

    def _ensured(self, opened: Opened) -> tuple[Runs, Outside, Reporter]:
        """What reads and binds for the ensure step's run: one of each, as its batches are numbered."""
        if self._own is None:
            directory = self._settings.directory
            # Its connection idles while the peers are forked; a child never uses or closes it.
            client = connect(self._settings.url, self._settings.api_key)
            runs = Runs(client, self._environment, self._keep)

            def holding(digest: str) -> Path | None:
                # The ensure step is the part that may read the whole project.
                return holding_among(directory.rglob("*.py"), digest)

            key = opened.digest_key
            outside = Outside(runs, opened.run, directory, key, self._name, holding)
            pick = Pick(runs, opened.run, random.Random())
            report = Reporter(client, opened.run, self._name, outside, pick.announce, directory)
            self._own = (runs, outside, report)
        return self._own

    def release(self, run: str) -> None:
        with connect(self._settings.url, self._settings.api_key) as client:
            Runs(client, self._environment, self._keep).release(run)

    def peer(self, opened: Opened) -> Left:
        with connect(self._settings.url, self._settings.api_key) as client:
            runs = Runs(client, self._environment, self._keep)
            run = str(uuid4())
            directory = self._settings.directory
            reporters: list[Reporter] = []

            def equip(joined: Opened) -> Tools:
                pick = Pick(runs, run, random.Random())

                def holding(digest: str) -> Path | None:
                    # Only a file this peer's own answers read.
                    return holding_among(reporters[0].parts, digest)

                outside = Outside(runs, run, directory, joined.digest_key, self._name, holding)
                report = Reporter(client, run, self._name, outside, pick.announce, directory)
                reporters.append(report)
                answering = Answerer(
                    self._pytest, self._observer, self._name, pick.announce, Consumption()
                )
                feed = Events(client, run, joined.event_cursor)
                return Tools(feed, pick, answering, outside, report)

            receipt = run_peer(Parts(runs, run, opened.root, opened.goals, equip))
        reporter = reporters[0]
        troubles = list(self._pytest.troubles())
        failed = reporter.counts().failed
        if failed and not troubles:
            troubles.append(Trouble("", f"{failed} questions failed"))
        for found in reporter.disagreements:
            reason = f"disagreement: {found.asked} here, {found.standing} stands"
            troubles.append(Trouble(found.question, reason))
        return Left(receipt, tuple(troubles), ids=reporter.ids())
