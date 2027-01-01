"""The Session the parent is passed: the ensure step, one peer's parts, what holds, the release."""

import random
from collections.abc import Callable, Sequence
from typing import Protocol
from uuid import uuid4

from testtorrent.answer import Answerer
from testtorrent.ensure import Walk, connect, ensure_root
from testtorrent.feed import Events
from testtorrent.observe import Consumed, Observer
from testtorrent.outside import Outside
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
        # A client of its own each time, so that no connection is open when a peer is forked.
        with connect(self._settings.url, self._settings.api_key) as client:
            runs = Runs(client, self._environment, self._keep)
            found, to_ask, failures = standing(runs, opened.run)
            return Standing(found, to_ask, tuple(failures))

    def release(self, run: str) -> None:
        with connect(self._settings.url, self._settings.api_key) as client:
            Runs(client, self._environment, self._keep).release(run)

    def peer(self, opened: Opened) -> Left:
        with connect(self._settings.url, self._settings.api_key) as client:
            runs = Runs(client, self._environment, self._keep)
            run = str(uuid4())
            reporter = Reporter(client, run, self._name)

            def equip(joined: Opened) -> Tools:
                pick = Pick(runs, run, random.Random())
                return Tools(
                    feed=Events(client, run, joined.event_cursor),
                    pick=pick,
                    answering=Answerer(
                        self._pytest, self._observer, self._name, pick.announce, Consumption()
                    ),
                    outside=Outside(runs, run, self._settings.directory, joined.digest_key, self._name),
                    report=reporter,
                )

            receipt = run_peer(Parts(runs, run, opened.root, opened.goals, equip))
        troubles = list(self._pytest.troubles())
        failed = reporter.counts().failed
        if failed and not troubles:
            troubles.append(Trouble("", f"{failed} questions failed"))
        for found in reporter.disagreements:
            reason = f"disagreement: {found.asked} here, {found.standing} stands"
            troubles.append(Trouble(found.question, reason))
        return Left(receipt, tuple(troubles))
