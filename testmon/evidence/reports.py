import pytest
from dataclasses import dataclass
from uuid import uuid4


PHASES = {"setup": "setup", "call": "body", "teardown": "cleanup"}


OBSERVED = "testmon_api12_inputs"


CAUSES = "testmon_api12_causes"


ENTERED = "testmon_api12_entered_code"


# What each wider-scoped fixture a phase uses consumed when it was set up.
SHARED = "testmon_api12_shared_setups"
# The source declares, without a condition, the mark that skipped this phase.
DECLARED = "testmon_api12_declared_verdict"


_PHASE_FIELDS = (
    OBSERVED,
    CAUSES,
    ENTERED,
    SHARED,
    DECLARED,
    "testmon_required_fixtures",
    "testmon_closed_fixtures",
)


class ReleasePhaseReports:
    """Drop native payloads after xdist and controller report hooks consume them."""

    @pytest.hookimpl(tryfirst=True, hookwrapper=True)
    def pytest_runtest_logreport(self, report):
        try:
            yield
        finally:
            for field in _PHASE_FIELDS:
                report.__dict__.pop(field, None)


@dataclass(frozen=True, slots=True)
class PhaseReport:
    """The phase data a pending fixture obligation owns independently of pytest."""

    outcome: str
    expected_failure: bool
    reads: dict[str, str | None]
    causes: tuple[str, ...]
    entered: dict[str, tuple[str | None, tuple[str, ...]]]
    observed: bool
    shared: tuple[dict[str, str | None], ...]
    declared: bool

    @classmethod
    def capture(cls, report: pytest.TestReport) -> "PhaseReport":
        return cls(
            report.outcome,
            hasattr(report, "wasxfail"),
            getattr(report, OBSERVED, {}),
            tuple(getattr(report, CAUSES, ())),
            getattr(report, ENTERED, {}),
            hasattr(report, OBSERVED),
            tuple(getattr(report, SHARED, ())),
            getattr(report, DECLARED, False),
        )


class SharedFixtureReports:
    def __init__(self):
        self.active = {}
        self.closed = []

    def pytest_fixture_post_finalizer(self, fixturedef):
        if identity := self.active.pop(fixturedef, None):
            self.closed.append(identity)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        # xdist carries custom report attributes back to the proof publisher.
        report = outcome.get_result()
        if call.when != "teardown":
            request = getattr(item, "_request", None)
            fixtures = getattr(request, "_fixture_defs", {})
            identities = []
            for fixture in fixtures.values():
                if fixture.scope != "function":
                    if fixture.cached_result is None:
                        # A fixture lifetime we could not observe must not release proofs.
                        identities.append(uuid4().hex)
                    else:
                        if fixture not in self.active:
                            self.active[fixture] = uuid4().hex
                        identities.append(self.active[fixture])
            if identities:
                report.testmon_required_fixtures = identities
        if self.closed:
            report.testmon_closed_fixtures, self.closed = self.closed, []
