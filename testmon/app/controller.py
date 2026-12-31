import logging
import pytest
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from testmon.app.capture import CODE_PATHS
from testmon.discovery import Discovery
from testmon.evidence import EvidenceRecording
from testmon.graph import PASSING, SKIPPED, XFAILED, Node, ProtocolError
from testmon.http import ResourceError, SessionError, ApiSession, unavailable
from testmon.python_code import PythonCodeInputs
from testmon.recovery import REUSED_FILES, Recovery, UNIMPORTED, Unimported
from testmon.revision import (
    PinnedInputs,
    effective_pytest_configuration,
    unowned_environment,
)
from testmon.run import ProofRun
from testmon.scheduling import Scheduling
from uuid import uuid4

LOG = logging.getLogger("testmon.graph_runtime")

# The first API version that verifies the inputs below a group before reusing.
MINIMUM_VERSION = "1.9.0"


def _at_least(version: str, minimum: str) -> bool:
    try:
        return tuple(map(int, version.split("."))) >= tuple(
            map(int, minimum.split("."))
        )
    except ValueError:
        return False


class GraphController(Discovery, Scheduling, EvidenceRecording, Recovery):
    """Drive the native run from standard pytest discovery and xdist reports."""

    # SHORTCUT: the mixins share this controller's state; split the state when one needs its own.
    def __init__(self, config, http: ApiSession, environment: str):
        self.config = config
        self.http = http
        self.environment = environment
        # The environment every question is about. Only an environment holding
        # unowned files adds to it, so that no other identity changes.
        self.environment_identity = {"environment": environment}
        if unowned := unowned_environment()[0]:
            self.environment_identity["environmentFiles"] = unowned
        self.run: ProofRun | None = None
        # A launcher collects nothing, so it starts nothing when its run opens.
        self.collects = True
        # Paths collected as stand-ins, their items, and reused tests left unproven.
        self.unimported_cases: dict[str, tuple[str, ...]] = {}
        self.stand_ins: set[str] = set()
        self.reused_files: tuple[list[str], list[str]] | None = None
        self.selected_within: set[str] = set()
        self.unimported: set[str] = set()
        self.unproven: tuple[str, ...] = ()
        self.reuses = False
        # Leases on answered tests, used if one of them runs here after all.
        self.spare: dict[str, dict] = {}
        # Whether this run's questions are the ones other runs ask.
        self.shares = True
        self.unverified_server = False
        self.server_version = ""
        # Set once the service fails; from then on this is an ordinary pytest run.
        self.outage: SessionError | None = None
        self.reused_aggregates = {}
        self.manifest: tuple[str, ...] | None = None
        self.workers = 0
        self.discovery_attempts = {}
        self.declarations: dict[str, dict[str, Node]] = {}
        self.aggregate_goals: dict[str, str] = {}
        self.selection_reported = False
        self.answered_after_lease = 0
        self.answered_at_lease = 0
        # Answered bodies that still run, because a setup or cleanup is owed.
        self.owing: set[str] = set()
        # Cases running before their lease arrived, and their reports until it does.
        self.unleased: set[str] = set()
        self.held: defaultdict[str, list] = defaultdict(list)
        self.close_scheduler = lambda: None
        self.python: dict[str, PythonCodeInputs] = {}
        self.discovery_code: dict[str, PythonCodeInputs] = {}
        self.code_paths: dict[str, list[str]] = {}
        self.attempts = {}
        self.completed = defaultdict(dict)
        self.cleanups = {}
        self.required = defaultdict(set)
        self.users = defaultdict(set)
        self.finalized = {}
        self.finished = False
        self.pruned: dict[str, tuple[str, ...]] = {}
        # Files reused without reading their manifests, and their recorded passes.
        self.unread: frozenset[str] = frozenset()
        self.seed: int | None = None
        # Completion was refused while reused tests could still be run.
        self.unaccepted = False
        # Whether reused tests can still be run in this session.
        self.dispatchable = False
        self.probed = False
        self.completed_run = False
        self.verdict: int | None = None
        self.places: dict[str, tuple[str, None, str]] = {}
        self.reused_cases: set[str] = set()
        self.collection_channel = None
        self.error: Exception | None = None
        self.unresolved = Counter()
        self.ambient_causes = Counter()
        self.observed_bindings = defaultdict(set)
        self.shared_setups: dict = {}
        self.declared_witnesses: dict[str, dict[str, str]] = {}
        self.reported_phases = Counter()

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self, session):
        root = self.config.rootpath
        inputs = PinnedInputs.read(root, self.environment)
        runtime_scope = uuid4().hex
        self.configuration = effective_pytest_configuration(self.config)
        units = self._discovery_units(inputs)
        inputs.seal(
            self.environment,
            runtime_scope,
            configuration=self.configuration,
            code_inputs=(
                node for source in self.python.values() for node in source.nodes
            ),
        )
        capture = self.config.pluginmanager.get_plugin("testmon-native-phase-capture")
        if capture is not None:
            capture.code_paths = self.code_paths
        self.reuses = (
            self.config.testmon_config.select and not self.config.option.collectonly
        )
        self.session = session
        try:
            self._register(inputs, units)
        except SessionError as error:
            self._lose_service(error)
            if self.run is not None:
                self.run.close()
            self.run, self.pruned = None, {}

    def _register(self, inputs: PinnedInputs, units: dict[str, Node]) -> None:
        """Open the run and take over what it already answers."""
        # A run that selects nothing runs every test, and publishes what it ran
        # under the same questions, so that others can reuse it.
        self.shares = not self.config.option.collectonly
        if self.shares:
            self.server_version = self.http.api_version()
            if not _at_least(self.server_version, MINIMUM_VERSION):
                # Questions of this run alone: no earlier answer can match them.
                self.reuses, self.unverified_server, self.shares = False, True, False
        if not self.shares:
            assert inputs.runtime_context is not None
            units = {
                path: Node.create(
                    "question",
                    declaration.object["value"],
                    [*declaration.edges, ("scope:runtime", inputs.runtime_context.id)],
                )
                for path, declaration in units.items()
            }
        self.run = ProofRun(
            self.http,
            inputs,
            self.environment,
            units,
            float(self.config.getini("testtorrent_retry_seconds")),
        )
        if self._reuse_unread():
            return
        self.run.plan.refresh(self.run.api)
        pruned = self._prune() if self.reuses else {}
        if not (self.reuses and self.run.settled(pruned)):
            self.run.watch.start()
        self.discovery_attempts = self.run.reserve(
            declaration
            for path, declaration in self.run.discoveries.items()
            if path not in pruned and self.collects
        )
        self.pruned = pruned
        self.unimported_cases = self._unimportable(pruned)
        if self.unimported_cases:
            self.stand_ins = {
                case for cases in self.unimported_cases.values() for case in cases
            }
            self.config.pluginmanager.register(
                Unimported(self.unimported_cases), "testmon-unimported"
            )
        if self.config.pluginmanager.has_plugin("xdist"):
            self.collection_channel = TemporaryDirectory(prefix="testmon-collection-")
            self.config.add_cleanup(self.collection_channel.cleanup)
        if self.pruned:
            LOG.info(
                "TestTorrent reused %d file manifests and %d test answers",
                len(self.pruned),
                sum(map(len, self.pruned.values())),
            )

    @pytest.hookimpl(tryfirst=True, optionalhook=True)
    def pytest_xdist_setupnodes(self, config, specs):
        self.workers = len(specs)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        if self.reused_files is not None:
            node.workerinput[REUSED_FILES] = self.reused_files
        if self.run is None:
            return
        node.workerinput[CODE_PATHS] = self.code_paths
        node.workerinput[UNIMPORTED] = self.unimported_cases
        node.workerinput["testmon_api12_discovery_report"] = str(
            Path(self.collection_channel.name) / f"{node.gateway.id}.json"
        )

    def _report_selection(self) -> None:
        """One line: what runs, what is reused, and why a full run happens."""
        assert self.run is not None and self.manifest is not None
        if self.selection_reported or self.outage is not None:
            return
        self.selection_reported = True
        # A file reused unread is counted by its recorded verdicts, not its items.
        listed = [c for c in self.manifest if self.places[c][0] not in self.unread]
        reused = len((self.reused_cases | self.unimported).intersection(listed))
        verdicts = Counter(
            fragment.get("answer")
            for fragment in self.run.plan.fragments.values()
            if fragment.get("state") == "satisfied"
        )
        # Every reused test has a passing answer in the plan, read or not.
        unread = max(sum(verdicts[a] for a in PASSING) - reused, 0)
        unread = unread if self.unread else 0
        total, reused = len(listed) + unread, reused + unread
        line = f"TestTorrent: {total} tests, {total - reused} selected to run, {reused} reused"
        kinds = [
            f"{verdicts[node.id]} {name}"
            for name, node in (("skipped", SKIPPED), ("xfailed", XFAILED))
            if verdicts[node.id]
        ]
        if reused and kinds:
            line += f" ({', '.join(kinds)} when recorded)"
        files = len(self.run.discoveries)
        if self.unverified_server:
            line += (
                f"; nothing is reused: the service's API version "
                f"{self.server_version or 'is unknown'} is below {MINIMUM_VERSION}"
            )
        elif not self.config.testmon_config.select:
            line += "; selection is disabled"
        elif missing := files - self.run.proven:
            line += f"; no applicable evidence for {missing} of {files} files"
        elif total and not reused:
            line += "; no recorded result applies to the current inputs"
        if self.seed is not None:
            line += f"; order seed {self.seed}"
        terminal = self.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.write_line(line)
            if self.config.option.verbose >= 0:
                for path, count in sorted(
                    self._unimported_files(self.unimported).items()
                ):
                    what = "reused" if path in self.unread else f"{count} reused"
                    terminal.write_line(f"  {path}: {what}")

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        if self.run is None and self.outage is None:
            return
        self.close_scheduler()
        if self.outage is None and not self.completed_run:
            self._complete(session, exitstatus)
        if self.outage is not None:
            self._report_outage()
        if self.unproven:
            self._fail_unproven()
        if self.verdict is not None:
            session.exitstatus = self.verdict

    def _complete(self, session, exitstatus) -> None:
        try:
            if self.error is not None:
                self.run.cancel()
                raise self.error
            for case in tuple(self.cleanups):
                self._finish_cleanup(case, final=True)
            if exitstatus in {
                pytest.ExitCode.INTERRUPTED,
                pytest.ExitCode.INTERNAL_ERROR,
            }:
                self.run.cancel()
            else:
                succeeded = exitstatus in (
                    pytest.ExitCode.OK,
                    pytest.ExitCode.NO_TESTS_COLLECTED,
                )
                recorded = self.run.finish(
                    "pass" if succeeded else "fail", inspect=self._inspect
                )
                self.completed_run = True
                self.unproven = ()
                if recorded == "fail" and succeeded:
                    self.verdict = pytest.ExitCode.TESTS_FAILED
        except (SessionError, ProtocolError) as exc:
            if unavailable(exc):
                self._lose_service(exc)
                return
            refused = isinstance(exc, ResourceError) and exc.status == 409
            if refused and not self.run.completion_failure:
                if self.dispatchable:
                    self.unaccepted = True
                    self._say_unaccepted()
                    return
                self.completed_run = True
                if not self.unproven:
                    self._say_unaccepted()
                # What the service will not complete is not a passing run.
                if exitstatus in (
                    pytest.ExitCode.OK,
                    pytest.ExitCode.NO_TESTS_COLLECTED,
                ):
                    self.verdict = pytest.ExitCode.TESTS_FAILED
                return
            self.completed_run = True
            self.error = exc
            terminal = self.config.pluginmanager.get_plugin("terminalreporter")
            if terminal is not None:
                terminal.write_line(
                    f"TestTorrent run {self.run.id} is unconfirmed: {exc}", red=True
                )
                if names := getattr(exc, "rejected", None):
                    terminal.write_line("The service rejected the results of:")
                    for name in sorted(names):
                        terminal.write_line("  " + name, red=True)
            if self.run.completion_failure:
                self.verdict = pytest.ExitCode.TESTS_FAILED
            elif exitstatus == pytest.ExitCode.OK:
                self.verdict = pytest.ExitCode.INTERNAL_ERROR
        finally:
            self.finished = True
            if self.run is not None:
                LOG.info(
                    "TestTorrent peer signals: events=%s answered at lease=%d "
                    "dropped after lease=%d",
                    dict(self.run.plan.signals),
                    self.answered_at_lease,
                    self.answered_after_lease,
                )
            LOG.info(
                "TestTorrent graph execution: observed phases=%s distinct bindings=%s reused cases=%d",
                dict(self.reported_phases),
                {
                    phase: len(values)
                    for phase, values in self.observed_bindings.items()
                },
                len(self.reused_cases),
            )
            if self.ambient_causes:
                LOG.info(
                    "TestTorrent opaque runtime causes: %s",
                    {
                        "/".join(key): count
                        for key, count in sorted(self.ambient_causes.items())
                    },
                )
            if self.unresolved:
                LOG.info(
                    "TestTorrent run-local input reasons: %s",
                    {
                        "/".join(key): count
                        for key, count in sorted(self.unresolved.items())
                    },
                )
