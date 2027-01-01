"""One shared run from open to end: ask what is left, publish each answer, say what was answered.

From conversation.md, "The conversation":

> A run and the server have three exchanges, and no others: pin, ask and work.

From graph.md, "Principles":

> **Prove once, publish at once.** A complete answer is published the moment it exists and serves every run that asks.
"""

import platform
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest

from testtorrent.revision import revision
from testtorrent.nodes.models import AttemptBatch, CompletionRequest, GraphObject, PlanFragment, PlanSnapshot, RunRequest
from testtorrent.nodes.name import group
from testtorrent.observe import reads
from testtorrent.observe.scope import Answered, Scope, observation
from testtorrent.observe.seams import NotShared
from testtorrent.questions import discover
from testtorrent.run import fixtures
from testtorrent.run.binds import RunBinds
from testtorrent.run.names import RootNames
from testtorrent.run.summary import Counts
from testtorrent.swarm.session import ApiException, HTTPError, Session
from testtorrent.swarm.store import Store

# A peer may change a result again while this run reads the last change.
_COMPLETIONS = 20


@dataclass(frozen=True)
class Left:
    """Of the tests this run was asked for: those to run and those that failed earlier."""

    answered: int
    to_run: frozenset[str]
    failed: Mapping[str, str]


@dataclass(frozen=True)
class Tally:
    """What one peer adds to the numbers of its run."""

    computed: int
    bound: frozenset[str]
    nodes: int
    requests: int
    changed: int


def earlier(item: pytest.Item, failure: str | None) -> None:
    """Report a test that has an answer without running it."""
    report = pytest.TestReport(
        nodeid=item.nodeid,
        location=item.location,
        keywords=dict.fromkeys(item.keywords, 1),
        outcome="failed" if failure else "passed",
        longrepr=failure,
        when="call",
        user_properties=[("testtorrent_earlier", True)],
    )
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    item.ihook.pytest_runtest_logreport(report=report)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)


def say_failure(item: pytest.Item, failure: str) -> None:
    """Print the report of a failure this run learned of while it ran."""
    terminal = item.config.pluginmanager.get_plugin("terminalreporter")
    if terminal is not None:
        terminal.write_line("")
        terminal.section(f"{item.nodeid} (answered earlier)")
        terminal.write_line(failure)


def _lacks(listed: Mapping[str, PlanFragment], question: str) -> bool:
    """Say whether a plan lists a question as still to be answered."""
    fragment = listed.get(question)
    return fragment is not None and fragment.state not in ("satisfied", "failed")


def pending(listed: Mapping[str, PlanFragment], asked: fixtures.Asked) -> bool:
    """Say whether a test is left: its call, or the test itself, is still to be answered."""
    # The plan lists a test's call as left, and need not list the test question above it.
    return _lacks(listed, asked.call.id) or _lacks(listed, asked.test.id)


def has_failed(listed: Mapping[str, PlanFragment], asked: fixtures.Asked) -> bool:
    """Say whether a plan lists a test, or its call, as answered failed."""
    found = (listed.get(asked.test.id), listed.get(asked.call.id))
    return any(fragment is not None and fragment.state == "failed" for fragment in found)


class Shared:
    """The answers of one directory, shared through one run."""

    def __init__(
        self, url: str, api_key: str, directory: Path, exclude: Sequence[str] = (), keep: str | None = None
    ) -> None:
        """Make the root and address a new run."""
        self.revision = revision(directory, exclude)
        self._address = (url, api_key, directory)
        self._keep = keep
        self._items: Sequence[pytest.Item] = ()
        self._known_failed: set[str] = set()
        self._tallies: list[Tally] = []
        self._connect()

    def _connect(self) -> None:
        """Address a run of its own, with nothing sent, bound or computed."""
        url, api_key, directory = self._address
        self.session = Session(url, api_key, uuid4())
        self.store = Store(self.session)
        self.binds = RunBinds(self.session, self.store, directory)
        self.names = RootNames(directory, self.revision, self.binds)
        self.computed = 0
        self._failed: set[str] = set()
        self._started: dict[str, tuple[str, int, str]] = {}
        self._page: PlanSnapshot | None = None
        self._read_at = 0

    @property
    def opened(self) -> bool:
        """Say whether the server took this run."""
        return self.session.digest_key is not None

    def open(self, files: Sequence[str]) -> None:
        """Open the run on the discovery of each file, send what the server lacks and the binds."""
        asked = [discover.question(path) for path in files]
        goals = group("goals", {path: made.id for path, made in zip(files, asked)})
        self._nodes = (*self.revision.nodes, *goals, *asked)
        self._request = {
            "input": self.revision.root.id,
            "goals": goals[0].id,
            "environment": f"{sys.platform}-{platform.machine()}-{platform.python_version()}",
        }
        if self.revision.base is not None:
            self._request["base"] = self.revision.base
        self._open({**self._request, **({"keep": self._keep} if self._keep else {})})

    def join(self) -> None:
        """Become a further peer: a run of its own on the same root and goals."""
        self._items = ()
        self._connect()
        self._open(self._request)

    def _open(self, request: Mapping[str, str]) -> None:
        """Open one run and send what the server lacks."""
        if self.session.open(RunRequest.from_dict(dict(request))).state == "syncing":
            self.session.pin(self._nodes)
        else:
            self.session.known(self._nodes)

    def discovered(self, listings: Mapping[str, Sequence[pytest.Item]], read: Mapping[str, Sequence[Scope]]) -> None:
        """Publish the discovery of each listed file that nobody has answered."""
        waiting = self._listed()
        for path, items in listings.items():
            if not _lacks(waiting, discover.question(path).id):
                continue
            into = Scope()
            try:
                first = reads.record_collected(path, read.get(path, ()), into, self.names)
            except NotShared:
                continue
            for answered in first:
                self.publish(answered)
            # A split just published may have answered this discovery.
            if first and not _lacks(self._listed(), discover.question(path).id):
                continue
            made = [fixtures.asked(item) for item in items]
            reachable = [node for one in made for node in (one.call, *one.required)]
            self.publish(discover.discover(path, [one.test for one in made], into), reachable)

    def left(self, items: Sequence[pytest.Item]) -> Left:
        """Sort the run's tests into answered, failed earlier and to run."""
        waiting = self._listed()
        files = {item.nodeid.partition("::")[0] for item in items}
        # While a bind is owed the plan hides what waits on it, so nothing unlisted is known to be answered.
        binds = (self.page().summary.rules or {}).get("bind.process")
        owed = binds is not None and binds.discover + binds.blocked + binds.runnable > 0
        unknown = owed or any(_lacks(waiting, discover.question(path).id) for path in files)
        to_run: set[str] = set()
        failed: dict[str, str] = {}
        for item in items:
            asked = fixtures.asked(item)
            if unknown or (not has_failed(waiting, asked) and pending(waiting, asked)):
                to_run.add(item.nodeid)
            elif has_failed(waiting, asked):
                failed[item.nodeid] = fixtures.failure(asked, waiting, self.session.fetch)
        self._items = items
        self._known_failed = set(failed)
        return Left(len(items) - len(to_run), frozenset(to_run), failed)

    def starting(self, item: pytest.Item) -> None:
        """Say that a test's call starts now, so that peers take other work first."""
        question = fixtures.asked(item).call.id
        if not self.session.holds(question):
            return
        try:
            self._started[question] = self._start(question)
        except (ApiException, HTTPError):
            return  # A start is advice: the answer is started again when it is published.

    def reported(self, nodeid: str, failure: str | None) -> None:
        """Note a test this run has reported failed."""
        if failure is not None:
            self._known_failed.add(nodeid)

    def failure(self, item: pytest.Item, listed: Mapping[str, PlanFragment]) -> str | None:
        """Give the report of a test a peer has answered, None when it passed."""
        asked = fixtures.asked(item)
        if not has_failed(listed, asked):
            return None
        try:
            return fixtures.failure(asked, listed, self.session.fetch)
        except (ApiException, HTTPError):
            return "failed earlier"

    def end(self) -> None:
        """Complete the run when nothing is left, else release it."""
        for _ in range(_COMPLETIONS):
            page = self.page()
            self._show_new_failures()
            counts = page.summary
            if counts.discover or counts.blocked or counts.runnable:
                break
            request = {
                "eventCursor": page.event_cursor,
                "finalBatch": self.session.reports(),
                "outcome": "fail" if counts.failed else "pass",
            }
            try:
                self.session.complete(page.version, CompletionRequest.from_dict(request))
                return
            except ApiException as error:
                if error.status != 412:
                    raise
            self.forget()
        self.session.cancel()

    def _show_new_failures(self) -> None:
        """Report failed each test a peer has failed since this run reported it."""
        listed = self._listed()
        for item in self._items:
            asked = fixtures.asked(item)
            own = {asked.call.id, *(node.id for node in asked.required)}
            if item.nodeid in self._known_failed or own & self._failed:
                continue
            report = self.failure(item, listed)
            if report is not None:
                self._known_failed.add(item.nodeid)
                earlier(item, report)
                say_failure(item, report)

    def counts(self) -> Counts:
        """Give the numbers of the last line, those of every peer included."""
        sent = self.session.sent()
        bound = self.binds.slots().union(*(tally.bound for tally in self._tallies))
        return Counts(
            self.computed + sum(tally.computed for tally in self._tallies),
            len(bound),
            sent.nodes + sum(tally.nodes for tally in self._tallies),
            sent.requests + sum(tally.requests for tally in self._tallies),
            shared=True,
            changed=self.names.changed + sum(tally.changed for tally in self._tallies),
        )

    def tally(self) -> Tally:
        """Give what this peer adds to the run that started it."""
        sent = self.session.sent()
        return Tally(self.computed, self.binds.slots(), sent.nodes, sent.requests, self.names.changed)

    def absorb(self, tally: Tally) -> None:
        """Count a peer's work as this run's."""
        self._tallies.append(tally)

    def forget(self) -> None:
        """Read the plan again when it is next needed: peers have changed it."""
        self._page = None

    def page(self) -> PlanSnapshot:
        """Ask what is left once, and again only after this run has reported something."""
        if self._page is None or self._read_at != self.session.reports():
            page = self.store.left()
            while self._bind(page):
                page = self.store.left()
            self._page, self._read_at = page, self.session.reports()
        return self._page

    def _bind(self, page: PlanSnapshot) -> bool:
        """Answer the bind questions a plan lists; say whether another plan is to be read."""
        waiting = (page.summary.rules or {}).get("bind.process")
        if waiting is None or not waiting.discover + waiting.blocked + waiting.runnable:
            return False
        listed = [change.to_dict() for change in page.changes.data]
        return self.binds.bind_listed([c["question"] for c in listed if c["type"] == "upsert"])

    def _listed(self) -> dict[str, PlanFragment]:
        """Index what is left by question."""
        changes = (change.to_dict() for change in self.page().changes.data)
        return {
            c["question"]: PlanFragment.from_dict(c["fragment"])
            for c in changes
            if c["type"] == "upsert"
        }

    def _send_question(self, answered: Answered, reachable: Sequence[GraphObject]) -> None:
        """Send a question and what is under it before it is started, unless this run has."""
        held = {node.id: node for node in (*answered.nodes, *reachable)}
        under = [answered.question.id]
        found: dict[str, GraphObject] = {}
        while under:
            identity = under.pop()
            if identity in held and identity not in found and not self.session.holds(identity):
                found[identity] = held[identity]
                under += [edge["target"] for edge in held[identity].node.to_dict()["edges"]]
        if found:
            self.session.pin(tuple(found.values()))

    def publish(self, answered: Answered, reachable: Sequence[GraphObject] = ()) -> str:
        """Start the question, publish its observation at once and give the observation's name."""
        self._send_question(answered, reachable)
        question = answered.question.id
        attempt, generation, disposition = self._started.pop(question, None) or self._start(question)
        rule = answered.question.node.to_dict()["value"]["rule"]
        if rule.startswith(("split.", "import.")) and disposition == "already answered":
            return ""
        made = observation(answered, attempt, generation)
        self.store.publish((*answered.nodes, *reachable), made)
        self.computed += 1
        if answered.failed:
            self._failed.add(question)
        return made.id

    def _start(self, question: str) -> tuple[str, int, str]:
        """Start one question and give the attempt, its number and what the server made of it."""
        attempt = str(uuid4())
        batch = {"items": [{"attempt": attempt, "question": question}]}
        receipt = self.session.start(AttemptBatch.from_dict(batch))[0].to_dict()
        return attempt, receipt["generation"], receipt["disposition"]
