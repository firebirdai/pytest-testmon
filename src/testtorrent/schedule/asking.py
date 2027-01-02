"""Which tests are proved today: fetch their observations, fingerprint them, ask."""

from testtorrent.selection_testmon import Selection

from .shared import Fetched, names_in
from .store import MOST, Store


class Asking:
    """One process's view of what the store knows about its tests."""

    def __init__(self):
        self.selection: Selection | None = None
        self.store: Store | None = None
        self.fetched = Fetched()
        self.fingerprints: dict[str, dict[str, str]] = {}  # today's, each with a body it came from
        self.unreadable: set[str] = set()  # tests with an observation that cannot be read in full
        self._wanted: set[str] = set()  # group names already requested
        self.answers: dict[str, str] = {}
        self.unanswered = False  # a fetch got no reply

    def _forget(self) -> None:
        """Drop everything about the tests asked about."""
        self.fetched.forget()
        self.fingerprints.clear()
        self.unreadable.clear()
        self.answers.clear()
        self._wanted.clear()
        self.unanswered = False

    def _fetch(self, tests: list[str]) -> None:
        """Observations of these tests, then any group they name that is not held yet."""
        for start in range(0, len(tests), MOST):
            self._receive(tests[start : start + MOST])
        # Each name is asked for once on its own; one the store lacks leaves its test to run.
        while wanted := [name for name in self.fetched.wanted() if name not in self._wanted][:MOST]:
            self._receive([], wanted)
        # A group travels with the first observation that names it: the store has these.
        self.store.holds(name for found in self.fetched.bodies.values() for text in found for name in names_in(text))

    def _receive(self, tests: list[str], wanted: list[str] | None = None) -> None:
        wanted = self.fetched.wanted()[:MOST] if wanted is None else wanted
        self._wanted.update(wanted)
        reply = self.store.records(tests, wanted)
        if reply is None:
            self.unanswered = True
            return
        for test, found in zip(tests, reply.records):
            if found:
                self.fetched.bodies[test] = found
        self.fetched.parts.update(reply.shared.additional_properties)
        self.store.holds(reply.shared.additional_properties)

    def _ask(self, tests: list[str]) -> None:
        """Compute today's fingerprint of every observation of these tests and ask about them all."""
        for test in tests:
            found: dict[str, str] = {}
            self.unreadable.discard(test)
            for text in dict.fromkeys(self.fetched.bodies.get(test, [])):
                deps = self.fetched.resolve(text)
                if deps is None:
                    self.unreadable.add(test)  # its verdict may be failed
                    continue
                fingerprint = self.selection.current(deps)
                if fingerprint is not None:
                    found.setdefault(fingerprint, text)
            self.fingerprints[test] = found
        answers = self.store.ask(
            [(test, f) for test in tests for f in self.fingerprints[test]])
        for test in tests:
            found = self.fingerprints[test]
            given = [answers.get((test, f)) for f in found]
            self.answers.pop(test, None)
            # Any failure runs the test; only then does any pass prove it. Every one must be answered.
            if "failed" in given:
                self.answers[test] = "failed"
            elif given and None not in given and test not in self.unreadable:
                self.answers[test] = "passed" if "passed" in given else given[0]
