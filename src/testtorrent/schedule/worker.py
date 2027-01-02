"""One test from claim to verdict. Nothing about a test remains once its last report is made."""

from dataclasses import dataclass

import pytest

from testtorrent.selection_testmon import Selection

from .records import body_of, encode, failed_proofs, fetch, name_of, name_of_all_passed, resolve
from .settings import Settings
from .store import Proof, ProofVerdict, Store

BY_PROOF = "by proof"
HELD = "held elsewhere"
REASON, FINGERPRINT = "testtorrent", "testtorrent-fingerprint"  # the two user properties of a report
_UNRECORDED = "unrecorded"  # the claim key of a test with no fingerprint yet


@dataclass(frozen=True, slots=True)
class View:
    """What the store says about one test, now."""

    reason: str  # why it is run or not
    records: frozenset[str]  # the store has these: not sent again
    fingerprints: tuple[str, ...]  # today's, of those records
    passed: str | None  # one the store answered passed for
    failed: bool  # the store holds a failure for one


def identify(engine: Selection, store: Store, test: str) -> View:
    """Fetch this test's records, compute their fingerprints today and ask about them."""
    fetched = fetch(store, [test])
    texts = fetched.records.get(test, [])
    current: dict[str, None] = {}
    unreadable = False
    for text in dict.fromkeys(texts):
        deps = resolve(text, fetched.groups)
        if deps is None:
            unreadable = True  # its verdict may be failed
        elif (fingerprint := engine.current(deps)) is not None:
            current[fingerprint] = None
    answers = store.ask([(test, f) for f in current])
    given = [answers.get((test, f)) for f in current]
    passed = next((f for f in current if answers.get((test, f)) == "passed"), None)
    # Any failure runs the test; only then does any pass prove it. Every one must be answered.
    if "failed" in given:
        reason = "answer failed"
    elif given and None not in given and not unreadable:
        reason = BY_PROOF if passed else f"answer {given[0]}"
    elif current or not fetched.answered:
        reason = "store unreachable"
    elif unreadable:
        reason = "unreadable record"
    else:
        reason = "changed" if texts else "no record"
    return View(reason, frozenset(texts), tuple(current), passed, "failed" in given)


class InHand:
    """The one test between its setup and its teardown report."""

    __slots__ = ("reason", "claimed", "observing", "failed", "held_failure", "skipped", "well", "records")

    def __init__(self):
        self.reason: str | None = None  # until it is on the setup report
        self.claimed: list[tuple[str, str]] = []
        self.observing = self.failed = self.held_failure = self.skipped = False
        self.well: str | None = None  # the fingerprint a passed verdict is or will be found under
        self.records: frozenset[str] = frozenset()  # the store has these: not sent again


class Worker:
    """identify, ask, skip or claim, run and observe, publish."""

    # Kept between tests: unchanging input only. `in_hand` is None between two tests.
    # A file's header for the controller sits on its first item, fixed at collection end: nothing is remembered here.
    __slots__ = ("settings", "store", "engine", "left_out", "in_hand")

    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.engine: Selection | None = None  # set when collection is over
        self.left_out: frozenset[str] = frozenset()
        self.in_hand: InHand | None = None

    def pytest_ignore_collect(self, collection_path, config):
        """Leave out a file that the decision proved."""
        if collection_path.is_relative_to(config.rootpath):
            if collection_path.relative_to(config.rootpath).as_posix() in self.left_out:
                return True
        return None  # never False: others decide

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        """Ask about this test just before it runs; skip it on a proof, else claim and observe it."""
        if self.engine is None:
            return
        test = item.nodeid
        view = identify(self.engine, self.store, test)
        hand = self.in_hand = InHand()
        hand.records = view.records
        if view.reason == BY_PROOF:
            hand.reason, hand.well = view.reason, view.passed
            pytest.skip(BY_PROOF)
        keys = [(test, f) for f in view.fingerprints or [_UNRECORDED]]
        if not self.store.claim(keys, self.settings["claim_seconds"]):
            hand.reason = HELD  # another job is running it: leave it
            pytest.skip(HELD)
        hand.reason, hand.claimed = view.reason, keys
        # A failure the store holds outlives a pass of this run: such a test has not ended well.
        hand.held_failure = view.failed
        self.engine.start(item)
        hand.observing = True

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        """The reason on the setup report; the verdict published before the teardown report leaves."""
        report = yield
        hand = self.in_hand
        if hand is None:
            return report
        if report.when in ("setup", "teardown") and (REASON, hand.reason) not in report.user_properties:
            # pytest copies the item's list into each report: the controller reads the end of a test alone.
            report.user_properties.append((REASON, hand.reason))
        if hand.observing:
            hand.skipped |= report.skipped
        hand.failed |= report.failed
        if report.when == "teardown":
            self._end(item, hand, report)
            self.in_hand = None
        return report

    def _end(self, item, hand: InHand, report) -> None:
        well = self._publish(item, hand) if hand.observing else hand.well
        if well is not None and not hand.failed and not hand.held_failure:
            report.user_properties.append((FINGERPRINT, well))
        if self.store.unreachable:
            report.testtorrent_unreachable = True

    def _void_file(self, item) -> list[Proof]:
        """What a failed test says of its file's `<all passed>` proof: failed at every current fingerprint."""
        path = item.nodeid.split("::")[0]
        reply = self.store.records([name_of_all_passed(path)], [])
        content = self.engine.collected(item.config.rootpath / path)
        return failed_proofs(path, reply.records[0], content, self.engine) if reply and content else []

    def _publish(self, item, hand: InHand) -> str | None:
        """Publish the observed verdict, end the claim; the fingerprint, if the test ended well."""
        test = item.nodeid
        own, shared = self.engine.finish(test)  # read also after a skip, to clear it
        failed = hand.failed
        # In the same request as the test's verdict: no moment with one and not the other.
        voided = self._void_file(item) if failed else []
        fingerprint = None if hand.skipped and not failed else self.engine.current(own | shared)
        # None after a skip, or when the test removed its own file: then there is no file proof to void either.
        if fingerprint is None:  # no verdict to publish: give the claim back
            self._release(hand.claimed)
            return None
        names, parts = "", {}
        if shared:
            part = encode(shared)
            names = name_of(part)
            parts[names] = part
        text = body_of(names, own, fingerprint)
        proof = Proof(test, fingerprint, ProofVerdict("failed" if failed else "passed"))
        if text not in hand.records:
            proof.record = text
        else:
            parts = {}
        if not self.store.publish([proof, *voided], parts):
            return None  # the claim expires and the test is unproved
        # Publishing releases the claim on the published key only (server sentence 13).
        self._release([key for key in hand.claimed if key != (test, fingerprint)])
        return fingerprint

    def _release(self, keys: list[tuple[str, str]]) -> None:
        if keys:
            self.store.claim(keys, 0)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        if self.engine is not None:
            self.engine.close()
