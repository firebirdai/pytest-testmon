"""What a test requires, and what is published when its phases have run.

From graph.md, "Fixtures":

> A test requires the set-up and the clean-up of every fixture it requested, at every scope (function, class, module, package and session), whether it named the fixture, another fixture did, or the fixture is automatic.

pytest has hooks for a fixture's set-up and its end, and none for which fixtures a test requires, for a
finaliser's outcome or for a fixture requested during a call. Those three are read from pytest's own records.
"""

import functools
import inspect
import re
import traceback
import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from testtorrent.nodes.models import GraphObject, PlanFragment
from testtorrent.observe import reads
from testtorrent.observe.scope import Answered, Scope, open_scope
from testtorrent.observe.seams import NotShared, Publisher
from testtorrent.questions import call, clean_up, set_up as set_up_question, test
from testtorrent.swarm.session import ApiException, HTTPError


@dataclass(frozen=True)
class Asked:
    """The questions of one collected test."""

    test: GraphObject
    call: GraphObject
    required: tuple[GraphObject, ...] = ()


@dataclass(frozen=True)
class Fixture:
    """One instance of a fixture as a question names it."""

    name: str
    site: str
    parameters: Mapping[str, str]

    @property
    def role(self) -> str:
        """Give the part of an edge role that names this fixture."""
        return f"{self.name}@{self.site}"

    def set_up(self) -> GraphObject:
        """Give the set-up question."""
        return set_up_question.question(self.name, self.site, self.parameters)

    def clean_up(self) -> GraphObject:
        """Give the clean-up question."""
        return clean_up.question(self.name, self.site, self.parameters)


@dataclass
class Live:
    """A fixture that is set up and not yet cleaned up."""

    fixture: Fixture
    requests: list["Live"] = field(default_factory=list)
    # The digest of the set-up's answer; None while it has none this run can share.
    digest: str | None = None
    released: Scope = field(default_factory=Scope)
    failures: list[BaseException] = field(default_factory=list)
    covers: dict[str, str] = field(default_factory=dict)
    covered: dict[str, pytest.Item] = field(default_factory=dict)


@dataclass
class State:
    """What one run remembers between a fixture's set-up and its clean-up."""

    live: dict[pytest.FixtureDef[object], Live] = field(default_factory=dict)
    requests: dict[pytest.FixtureDef[object], list[Live]] = field(default_factory=dict)
    setting_up: list[Live] = field(default_factory=list)
    set_ups: set[tuple[str, str, str]] = field(default_factory=set)
    judged: set[str] = field(default_factory=set)
    # The test whose phases are running, when its call has been published.
    current: str | None = None


_STATES: dict[Publisher, State] = {}


def _state(run: Publisher) -> State:
    """Give what a run remembers."""
    return _STATES.setdefault(run, State())


def _direct(fixturedef: pytest.FixtureDef[object]) -> bool:
    """Tell the stand-in pytest makes for a directly parametrised argument from a fixture."""
    return fixturedef.func.__name__ == "get_direct_param_fixture_func"


def _closure(item: pytest.Item) -> list[pytest.FixtureDef[object]]:
    """Name every fixture definition a test requires, known when it is collected."""
    info = getattr(item, "_fixtureinfo", None)
    if info is None or item.get_closest_marker("skip"):
        return []
    found: dict[pytest.FixtureDef[object], None] = {}

    def visit(name: str, place: int) -> None:
        """Take one definition of a name and what it requests, its own name from the one it overrides."""
        chain = info.name2fixturedefs.get(name, ())
        if -place > len(chain) or chain[place] in found:
            return
        made = chain[place]
        found[made] = None
        for argument in made.argnames:
            visit(argument, place - 1 if argument == name else -1)

    for name in getattr(item, "fixturenames", ()):
        visit(name, -1)
    return [made for made in found if not _direct(made)]


def _parameters(item: pytest.Item, fixturedef: pytest.FixtureDef[object]) -> dict[str, str]:
    """Give the parameters a fixture instance was made with, its own and those of what it requests."""
    callspec = getattr(item, "callspec", None)
    info = getattr(item, "_fixtureinfo", None)
    if callspec is None or info is None:
        return {}
    names, waiting = {fixturedef.argname}, list(fixturedef.argnames)
    while waiting:
        name = waiting.pop()
        if name in names:
            continue
        names.add(name)
        for made in info.name2fixturedefs.get(name, ()):
            waiting += made.argnames
    return {
        name: f"{callspec.indices[name]} {re.sub(' at 0x[0-9a-f]+', '', repr(callspec.params[name]))}"
        for name in sorted(names)
        if name in callspec.params
    }


def _site(config: pytest.Config, fixturedef: pytest.FixtureDef[object]) -> str:
    """Name where a fixture is defined: the file, or the module outside the directory, and the class."""
    function = inspect.unwrap(fixturedef.func)
    path = Path(inspect.getfile(function))
    root = Path(str(config.rootpath))
    site = function.__module__
    if path.is_relative_to(root) and "site-packages" not in path.parts:
        site = path.relative_to(root).as_posix()
    owner = function.__qualname__.rpartition(".")[0]
    return f"{site}::{owner}" if owner and "<locals>" not in owner else site


def _fixture(item: pytest.Item, fixturedef: pytest.FixtureDef[object]) -> Fixture:
    """Name the instance of a fixture that a test uses."""
    return Fixture(fixturedef.argname, _site(item.config, fixturedef), _parameters(item, fixturedef))


def asked(item: pytest.Item) -> Asked:
    """Build a test's question, its call question and the set-ups and clean-ups it requires."""
    fixtures = [_fixture(item, made) for made in _closure(item)]
    set_ups = {f"setup:{one.role}": one.set_up() for one in fixtures}
    clean_ups = {f"cleanup:{one.role}": one.clean_up() for one in fixtures}
    called = call.question(item.nodeid, {role: node.id for role, node in set_ups.items()})
    required = {role: node.id for role, node in (set_ups | clean_ups).items()}
    return Asked(
        test.question(item.nodeid, {"call": called.id, **required}),
        called,
        (*set_ups.values(), *clean_ups.values()),
    )


def _path(site: str) -> str:
    """Give the file whose `conftest.py` files stand above a fixture, `.` outside the directory."""
    path = site.partition("::")[0]
    return path if path.endswith(".py") else "."


def _publish(run: Publisher, answered: Answered) -> str | None:
    """Publish from a fixture hook; a refusal loses that answer only, and is said."""
    try:
        return run.publish(answered)
    except (ApiException, HTTPError) as error:
        warnings.warn(pytest.PytestWarning(f"testtorrent: an answer was not shared: {error}"), stacklevel=1)
        return None


def _record(run: Publisher, path: str, observed: Sequence[Scope], into: Scope) -> bool:
    """Make what was read the dependencies of a question; False when the run cannot vouch for it."""
    try:
        first = reads.record_executed(path, observed, into, run.names)
    except NotShared:
        return False
    for answered in first:
        _publish(run, answered)
    return True


def _finishes(finalizer: Callable[[], object]) -> pytest.FixtureDef[object] | None:
    """Name the fixture that pytest's own finaliser ends because it requested this one."""
    if isinstance(finalizer, functools.partial):
        owner = getattr(finalizer.func, "__self__", None)
        if isinstance(owner, pytest.FixtureDef):
            return owner
    return None


def _watch(state: State, live: Live, fixturedef: pytest.FixtureDef[object]) -> None:
    """Record what each finaliser of a fixture reads and whether it fails."""
    original = fixturedef.addfinalizer

    def adding(finalizer: Callable[[], object]) -> None:
        """Take a finaliser the fixture, or a fixture that requested it, adds."""
        requester = _finishes(finalizer)
        if requester is not None:
            state.requests.setdefault(requester, []).append(live)
            original(finalizer)
            return

        def cleaning() -> None:
            """Run the finaliser as part of the clean-up question."""
            with open_scope(live.fixture.clean_up()) as scope:
                try:
                    finalizer()
                except (pytest.skip.Exception, pytest.exit.Exception, KeyboardInterrupt):
                    raise
                except BaseException as error:
                    live.failures.append(error)
                    raise
                finally:
                    live.released.merge(scope)

        original(cleaning)

    setattr(fixturedef, "addfinalizer", adding)


def _answer_set_up(run: Publisher, live: Live, scope: Scope, report: str | None) -> None:
    """Publish a set-up's answer, once for the same facts."""
    into = Scope()
    for other in live.requests:
        if other.digest is None:
            return
        into.depends(other.fixture.set_up().id, other.digest)
    if not _record(run, _path(live.fixture.site), [scope], into):
        return
    one = live.fixture
    answered = set_up_question.set_up(one.name, one.site, one.parameters, report is not None, report, into)
    live.digest = answered.answer.node.to_dict()["value"]["digest"]
    made = (answered.question.id, answered.answer.id, answered.dependencies.id)
    state = _state(run)
    if made not in state.set_ups:
        state.set_ups.add(made)
        _publish(run, answered)


@contextmanager
def set_up(run: Publisher | None, fixturedef: pytest.FixtureDef[object], request: pytest.FixtureRequest) -> Iterator[None]:
    """Observe one fixture's set-up and publish its answer."""
    if run is None or _direct(fixturedef):
        yield
        return
    state = _state(run)
    state.current = None
    # No hook gives the test a fixture is being set up for, which holds its parameters.
    item: pytest.Item = getattr(request, "_pyfuncitem")
    live = Live(_fixture(item, fixturedef), state.requests.pop(fixturedef, []))
    state.live[fixturedef] = live
    _watch(state, live, fixturedef)
    state.setting_up.append(live)
    try:
        with open_scope(live.fixture.set_up()) as scope:
            yield
    except (pytest.skip.Exception, pytest.xfail.Exception, pytest.exit.Exception, KeyboardInterrupt):
        _forget(state, fixturedef)
        raise
    except BaseException as error:
        _forget(state, fixturedef)
        _answer_set_up(run, live, scope, "".join(traceback.format_exception(error)))
        raise
    else:
        _answer_set_up(run, live, scope, None)
    finally:
        state.setting_up.pop()
        if state.setting_up:
            state.setting_up[-1].requests.append(live)


def _forget(state: State, fixturedef: pytest.FixtureDef[object]) -> Live | None:
    """Drop a fixture that is no longer live and stop watching its finalisers."""
    fixturedef.__dict__.pop("addfinalizer", None)
    return state.live.pop(fixturedef, None)


def finalized(run: Publisher | None, fixturedef: pytest.FixtureDef[object], request: pytest.FixtureRequest) -> None:
    """Publish the clean-up answer of a fixture that has just been finalised."""
    if run is None:
        return
    state = _state(run)
    live = _forget(state, fixturedef)
    if live is None or live.digest is None:
        return
    one = live.fixture
    into = Scope()
    into.depends(one.set_up().id, live.digest)
    if not _record(run, _path(one.site), [live.released], into):
        return
    report = "".join(line for error in live.failures for line in traceback.format_exception(error)) or None
    failed = bool(live.failures)
    _publish(run, clean_up.clean_up(one.name, one.site, one.parameters, failed, report, live.covers, into))
    if report is None:
        return
    # pytest reports the failure on the test being torn down; the other covered tests are told here.
    for nodeid, item in live.covered.items():
        if nodeid == state.current:
            continue
        failure = pytest.TestReport(
            nodeid=nodeid,
            location=item.location,
            keywords=dict.fromkeys(item.keywords, 1),
            outcome="failed",
            longrepr=report,
            when="teardown",
        )
        item.ihook.pytest_runtest_logreport(report=failure)


def _used(item: pytest.Item) -> list[pytest.FixtureDef[object]]:
    """Name every fixture definition the test asked pytest for, also while it ran."""
    request = getattr(item, "_request", None)
    found = getattr(request, "_fixture_defs", {}).values()
    return [made for made in found if isinstance(made, pytest.FixtureDef) and not _direct(made)]


def verdict(run: Publisher, item: pytest.Item, reports: Sequence[pytest.TestReport], observed: Sequence[Scope]) -> None:
    """Publish a test's call when it has ended, before its clean-ups, once for each test."""
    state = _state(run)
    phases = {report.when: report for report in reports}
    setup, called = phases.get("setup"), phases.get("call")
    if item.nodeid in state.judged or setup is None or setup.failed:
        return
    ended = called if setup.passed else setup
    if ended is None:
        return
    state.judged.add(item.nodeid)
    known = _closure(item)
    requested = [made for made in _used(item) if made not in known]
    lives = [state.live[made] for made in (*known, *requested) if made in state.live]
    into = Scope()
    for live in lives:
        if live.digest is None:
            return
        into.depends(live.fixture.set_up().id, live.digest)
    if not _record(run, item.nodeid.partition("::")[0], observed, into):
        return
    set_ups = {f"setup:{one.role}": one.set_up().id for one in (_fixture(item, made) for made in known)}
    asked_for: dict[str, GraphObject] = {}
    for one in (_fixture(item, made) for made in requested):
        asked_for[f"setup:{one.role}"] = one.set_up()
        asked_for[f"cleanup:{one.role}"] = one.clean_up()
    report = None if ended.passed else str(ended.longrepr)
    answered = call.call(item.nodeid, ended.outcome, report, into, set_ups, asked_for)
    observation = run.publish(answered)
    state.current = item.nodeid
    for live in lives:
        live.covers[answered.question.id] = observation
        live.covered[item.nodeid] = item


def failure(
    asked: Asked,
    waiting: Mapping[str, PlanFragment],
    fetch: Callable[[str, Sequence[str]], Sequence[GraphObject]],
) -> str:
    """Fetch the report a test that failed earlier printed: its set-up's, its call's or its clean-up's."""
    half = len(asked.required) // 2
    for question in (*asked.required[:half], asked.call, *asked.required[half:]):
        fragment = waiting.get(question.id)
        if fragment is None or fragment.state != "failed" or fragment.answer is None:
            continue
        printed = _printed(fragment.answer, fetch)
        if printed is not None:
            return printed
    return "failed earlier"


# An answer is named by its content, so its report is fetched once however many tests it failed.
_PRINTED: dict[str, str | None] = {}


def _printed(answer: str, fetch: Callable[[str, Sequence[str]], Sequence[GraphObject]]) -> str | None:
    """Fetch the report of one answer, None when it has none."""
    if answer not in _PRINTED:
        about = fetch(answer, [answer])[0].node.to_dict()
        reports = [edge["target"] for edge in about["edges"] if edge["role"] == "report"]
        _PRINTED[answer] = fetch(answer, reports)[0].node.to_dict()["value"]["text"] if reports else None
    return _PRINTED[answer]
