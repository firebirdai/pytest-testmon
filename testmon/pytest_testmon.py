# -*- coding: utf-8 -*-
"""
Main module of testmon pytest plugin.
"""

import time
import xmlrpc.client
import os
from inspect import getsourcefile

from collections import defaultdict
from datetime import date, timedelta

from pathlib import Path
from typing import NamedTuple
import pytest

from _pytest.config import ExitCode, Config
from _pytest.terminal import TerminalReporter

from testmon.configure import TmConf

from testmon.testmon_core import (
    FIXTURE_CONTEXT_PREFIX,
    TEARDOWN_CONTEXT_PREFIX,
    TestmonCollector,
    eval_environment,
    TestmonData,
    home_file,
    own_line,
    TestmonException,
    get_test_execution_class_name,
    get_test_execution_module_name,
    cached_relpath,
    REMOTE_TIMEOUT,
    timeout_transport,
)
from testmon import codec, configure
from testmon.file_inputs import (
    FILE_INPUT_PREFIX,
    active_files,
    collect_import_inputs,
    file_identity,
    record_input,
)
from testmon.live_results import CompletedObservations, LiveResults
from testmon.package_inputs import package_scope
from testmon.proof_events import SharedFixtureReports
from testmon.runtime_inputs import OPAQUE, enable_runtime_audit, test_requires_execution
from testmon.stores import with_plain_dependencies
from testmon.v2_session import RESPONSE_TIMEOUT, V2Session
from testmon.common import get_logger, get_system_packages

SURVEY_NOTIFICATION_INTERVAL = timedelta(days=28)
HOSTED_URL = "https://api1.testmon.net/"

logger = get_logger(__name__)


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config):
    early_config.testmon_start_ns = time.time_ns()


def pytest_addoption(parser):
    group = parser.getgroup(
        "automatically select tests affected by changes (pytest-testmon)"
    )

    group.addoption(
        "--testmon",
        action="store_true",
        dest="testmon",
        help=(
            "Select tests affected by changes (based on previously collected data) "
            "and collect + write new data (.testmondata file). "
            "Either collection or selection might be deactivated "
            "(sometimes automatically). See below."
        ),
    )

    group.addoption(
        "--testmon-noselect",
        action="store_true",
        dest="testmon_noselect",
        help=(
            "Reorder and prioritize the tests most likely to fail first, but don't deselect anything. "
            "Forced if you use -m, -k, -l, -lf, test_file.py::test_name"
        ),
    )

    group.addoption(
        "--testmon-nocollect",
        action="store_true",
        dest="testmon_nocollect",
        help=(
            "Run testmon but deactivate the collection and writing of testmon data. "
            "Forced if you run under debugger or coverage."
        ),
    )

    group.addoption(
        "--testmon-forceselect",
        action="store_true",
        dest="testmon_forceselect",
        help=(
            "Run testmon and select only tests affected by changes "
            "and satisfying pytest selectors at the same time."
        ),
    )

    group.addoption(
        "--no-testmon",
        action="store_true",
        dest="no-testmon",
        help=(
            "Turn off (even if activated from config by default).\n"
            "Forced if neither read nor write is possible "
            "(debugger plus test selector)."
        ),
    )

    group.addoption(
        "--testmon-env",
        action="store",
        type=str,
        dest="environment_expression",
        default="",
        help=(
            "This allows you to have separate coverage data within one"
            " .testmondata file, e.g. when using the same source"
            " code serving different endpoints or Django settings."
        ),
    )
    group.addoption(
        "--testmon-singleprocess",
        action="store_false",
        dest="testmon_singleprocess",
        help="Don't track subprocesses",
    )
    group.addoption(
        "--tmnet",
        action="store_true",
        dest="tmnet",
        help=(
            "Use tmnet cloud for storage instead of .testmondata file used by --testmon (see https://www.testmon.net)."
        ),
    )

    group.addoption(
        "--tmnet-transport",
        choices=("v2",),
        help="Explicitly select the v2 session transport used by --tmnet.",
    )

    group.addoption(
        "--tmnet-mirror",
        action="store_true",
        dest="tmnet_mirror",
        help=(
            "With --tmnet, also record every result in the local .testmondata. "
            "Deprecated, to be removed in pytest-testmon 3.1."
        ),
    )

    parser.addini("environment_expression", "environment expression", default="")
    parser.addini(
        "testmon_ignore_dependencies",
        "ignore dependencies",
        type="args",
        default=[],
    )
    parser.addini("tmnet_url", "URL of the testmon.net api server.")
    parser.addini("tmnet_api_key", "testmon api key")


def testmon_options(config):
    result = []
    for label in [
        "testmon",
        "no-testmon",
        "environment_expression",
        "testmon_singleprocess",
    ]:
        if config.getoption(label):
            result.append(label.replace("testmon_", ""))
    return result


def resolve_api_key(ini_key, inipath, environ):
    """TMNET_API_KEY from the environment wins over tmnet_api_key in the ini file.

    An empty environment variable (e.g. a CI secret unavailable to a fork) counts
    as unset."""
    ini_key = (ini_key or "").strip()
    env_key = environ.get("TMNET_API_KEY", "").strip()
    if env_key and ini_key and env_key != ini_key:
        logger.warning(
            "TMNET_API_KEY is set in the environment and tmnet_api_key in %s. "
            "Using the one from the environment.",
            inipath,
        )
    return env_key or ini_key


def init_testmon_data(config: Config, timing=None):
    if get_running_as(config) == "worker":
        # The controller decides what to run and saves the results (TestmonXdistSync);
        # a worker has no storage, so all workers collect the same tests.
        config.testmon_data = None
        config.testmon_v2_session = None
        return

    environment = config.getoption("environment_expression") or eval_environment(
        config.getini("environment_expression")
    )
    ignore_dependencies = config.getini("testmon_ignore_dependencies")

    url = config.getini("tmnet_url")
    configured_url = url
    transport = config.getoption("tmnet_transport")
    options: TmConf = getattr(config, "testmon_config")
    if transport == "v2" and not options.tmnet:
        raise pytest.UsageError("--tmnet-transport=v2 requires --tmnet")
    rpc_proxy = None
    connect = None

    if options.tmnet or getattr(config, "tmnet", None):
        rpc_proxy = getattr(config, "tmnet", None)

        if not url:
            url = HOSTED_URL
        if not rpc_proxy:
            tmnet_api_key = resolve_api_key(
                config.getini("tmnet_api_key"), config.inipath, os.environ
            )

            if not tmnet_api_key:
                raise ValueError(
                    "TMNET_API_KEY is required when using --tmnet. "
                    "Please set it in pytest.ini, pyproject.toml, or as an environment variable. "
                )

            if transport == "v2" or (
                configured_url and configured_url.rstrip("/") != HOSTED_URL.rstrip("/")
            ):
                rpc_proxy = V2Session(
                    url,
                    tmnet_api_key,
                    REMOTE_TIMEOUT,
                    read_timeout=RESPONSE_TIMEOUT,
                    timing=timing,
                )
            else:
                headers = [("x-api-key", tmnet_api_key.strip())]
                rpc_proxy = xmlrpc.client.ServerProxy(
                    url,
                    allow_none=True,
                    transport=timeout_transport(url, headers=headers),
                )

                def connect(path, timeout):
                    """One more connection to the server, for a path of protocol 2: "q"
                    answers the question, "w" takes the facts."""
                    return xmlrpc.client.ServerProxy(
                        url.rstrip("/") + "/" + path,
                        allow_none=True,
                        transport=timeout_transport(
                            url, headers=headers, timeout=timeout, gzip_requests=True
                        ),
                    )

    session = rpc_proxy if isinstance(rpc_proxy, V2Session) else None
    if live_controller_enabled(config, options.select, options.collect, session):
        system_packages = package_scope(ignore_dependencies)
    else:
        system_packages = get_system_packages(ignore=ignore_dependencies)
    if timing:
        timing.phase("testmon.initialize")
    testmon_data: TestmonData = TestmonData.for_local_run(
        rootdir=str(config.rootpath),
        database=rpc_proxy,
        environment=environment,
        system_packages=system_packages,
        mirror=config.getoption("tmnet_mirror"),
        connect=connect,
        url=url if rpc_proxy else None,
    )
    if timing:
        timing.phase("testmon.select")
    config.testmon_data = testmon_data
    testmon_data.determine_stable(explicit_files(config))
    if timing:
        timing.selected(testmon_data)
    config.testmon_v2_session = session


def explicit_files(config):
    """The files pytest was started for, relative to the rootdir."""
    files = set()
    for arg in config.args:
        path = os.path.join(str(config.invocation_params.dir), str(arg).split("::")[0])
        if os.path.isfile(path):
            files.add(cached_relpath(path, str(config.rootpath)))
    return files


def get_running_as(config):
    if hasattr(config, "workerinput"):
        return "worker"

    if getattr(config.option, "dist", "no") == "no":
        return "single"

    return "controller"


def collection_contains_all_file_tests(config: Config) -> bool:
    """Check whether collected files were allowed to report all their tests."""
    return not any("::" in arg for arg in config.args)


def can_prune_observations(config: Config) -> bool:
    """Only a complete collection can tell us that an absent test was removed."""
    filters = (
        "keyword",
        "markexpr",
        "lf",
        "deselect",
        "ignore",
        "ignore_glob",
        "pyargs",
    )
    if not collection_contains_all_file_tests(config) or any(
        config.getoption(option, default=None) for option in filters
    ):
        return False

    invocation = config.invocation_params.dir
    collected_paths = [(invocation / arg).resolve() for arg in config.args]
    test_paths = config.getini("testpaths") or ["."]
    return all(
        any(
            (config.rootpath / root).resolve().is_relative_to(path)
            for path in collected_paths
        )
        for root in test_paths
    )


def live_controller_enabled(
    config: Config,
    should_select: bool,
    should_collect: bool,
    session: V2Session | None,
) -> bool:
    return (
        should_select
        and should_collect
        and get_running_as(config) == "controller"
        and config.option.dist == "loadfile"
        and session is not None
        and not config.option.collectonly
        and not config.pluginmanager.hasplugin("testmon.sharded_collection")
        and not os.environ.get("TESTMON_V2_PROOF_MANIFEST")
        and not os.environ.get("TESTMON_V2_PROOF_REPAIR")
    )


def register_plugins(config, should_select, should_collect, cov_plugin):
    selector = None
    if should_select or should_collect:
        selector = TestmonSelect(
            config,
            config.testmon_data,
            selection=getattr(config, "workerinput", {}).get("testmon_selection"),
        )
        config.pluginmanager.register(
            selector,
            "TestmonSelect",
        )

    running_as = get_running_as(config)
    live_worker = getattr(config, "workerinput", {}).get("testmon_live_results", False)
    live_controller = live_controller_enabled(
        config, should_select, should_collect, config.testmon_v2_session
    )
    shared = False
    if live_worker:
        config.add_cleanup(enable_runtime_audit())
        config.pluginmanager.register(SharedFixtureReports())
        from testmon.sharded_collection import SHARED_PLAN, SharedCollectionWorker

        if SHARED_PLAN in config.workerinput:
            config.pluginmanager.register(
                SharedCollectionWorker(config.workerinput[SHARED_PLAN])
            )
    if live_controller:
        from testmon.sharded_collection import (
            SHARED_COLLECTION,
            SharedCollection,
            can_share_collection,
        )

        assert selector is not None
        shared = can_share_collection(config)
        if shared:

            def weights() -> dict[str, float]:
                return {
                    case: duration
                    for case, duration in selector.avg_durations.items()
                    if home_file(case) not in selector.deselected_files
                    and case not in selector.deselected_tests
                }

            config.pluginmanager.register(
                SharedCollection(
                    config,
                    config.testmon_data,
                    weights,
                    whole_project=can_prune_observations(config),
                    continue_after_collection_error=bool(
                        config.option.continue_on_collection_errors
                    ),
                ),
                SHARED_COLLECTION,
            )
        live = LiveResults(
            config.testmon_v2_session,
            config.testmon_data.exec_id,
            config.rootpath,
            selector.reuse_veto,
        )
        config.add_cleanup(live.close)
        config.pluginmanager.register(live, "testmon-v2-live-results")

    if should_collect:
        completed = None
        if live_controller and selector is not None:
            completed = CompletedObservations(selector.restored)
            config.add_cleanup(completed.close)
        config.pluginmanager.register(
            TestmonCollect(
                TestmonCollector(
                    str(config.rootpath),
                    testmon_labels=testmon_options(config),
                    cov_plugin=cov_plugin,
                    streaming=live_worker,
                    # A worker doesn't compute fingerprints, so it has no parse to share.
                    source_tree=(
                        None
                        if get_running_as(config) == "worker"
                        else config.testmon_data.source_tree
                    ),
                ),
                config.testmon_data,
                running_as=running_as,
                live_worker=live_worker,
                completed=completed,
            ),
            "TestmonCollect",
        )
    if (should_select or should_collect) and config.pluginmanager.hasplugin("xdist"):
        sharded = config.pluginmanager.hasplugin(
            "testmon.sharded_collection"
        ) and not os.environ.get("TESTMON_V2_PROOF_REPAIR")
        config.pluginmanager.register(
            TestmonXdistSync(sync=should_collect and not (sharded or shared))
        )


def pytest_configure(config):
    coverage_stack = None
    try:
        from tmnet.testmon_core import (  # pylint: disable=import-outside-toplevel
            Testmon as UberTestmon,
        )

        coverage_stack = UberTestmon.coverage_stack
    except ImportError:
        pass

    cov_plugin = None
    cov_plugin = config.pluginmanager.get_plugin("_cov")

    tm_conf = configure.header_collect_select(
        config, coverage_stack, cov_plugin=cov_plugin
    )
    config.testmon_config: TmConf = tm_conf
    if tm_conf.select or tm_conf.collect:
        if config.pluginmanager.has_plugin(
            "TestmonSelect"
        ) or config.pluginmanager.has_plugin("TestmonCollect"):
            pytest.exit("You cannot use two instances of testmon plugin.")
        try:
            timing = None
            if get_running_as(config) != "worker" and (
                os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
                or os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
            ):
                from testmon.startup import start_tracing

                timing = start_tracing(
                    config, getattr(config, "testmon_start_ns", None)
                )
            init_testmon_data(config, timing)
            register_plugins(config, tm_conf.select, tm_conf.collect, cov_plugin)
        except TestmonException as error:
            pytest.exit(str(error))


def pytest_report_header(config):
    tm_conf = config.testmon_config

    if (
        getattr(config, "testmon_data", None) is None
    ):  # an xdist worker: nobody reads it
        return tm_conf.message

    if tm_conf.collect or tm_conf.select:
        unstable_files = getattr(config.testmon_data, "unstable_files", set())
        environment = config.testmon_data.environment

        tm_conf.message += changed_message(
            config,
            environment,
            config.testmon_data.system_packages_change,
            tm_conf.select,
            config.testmon_data.unchanged_files,
            unstable_files,
        )

        show_survey_notification = True
        last_notification_date = config.testmon_data.setting(
            "last_survey_notification_date"
        )
        if last_notification_date:
            last_notification_date = date.fromisoformat(last_notification_date)
            if date.today() - last_notification_date < SURVEY_NOTIFICATION_INTERVAL:
                show_survey_notification = False
            else:
                config.testmon_data.set_setting(
                    "last_survey_notification_date", date.today().isoformat()
                )
        else:
            config.testmon_data.set_setting(
                "last_survey_notification_date", date.today().isoformat()
            )

        if show_survey_notification:
            tm_conf.message += (
                "\nHelp shape testmon! Tell us what saves you time "
                "and what we can improve: https://testmon.org/survey"
            )
    return tm_conf.message


def changed_message(
    config,
    environment,
    packages_change,
    should_select,
    unchanged_files,
    unstable_files,
):
    message = ""
    if should_select:
        changed_files_msg = ", ".join(unstable_files)
        if changed_files_msg == "" or len(changed_files_msg) > 100:
            changed_files_msg = str(len(config.testmon_data.unstable_files))

        if config.testmon_data.new_db:
            message += "new DB, "
        else:
            message += (
                "The packages installed in your Python environment have been changed. "
                "All tests have to be re-executed. "
                if packages_change
                else f"changed files: {changed_files_msg}, unchanged files: {unchanged_files}, "
            )
    if config.testmon_data.environment:
        message += f"environment: {environment}"
    return message


def pytest_unconfigure(config):
    if getattr(config, "testmon_data", None):
        config.testmon_data.close_connection()


class PhaseResult(NamedTuple):
    outcome: str
    duration: float


class TestmonCollect:
    def __init__(
        self,
        testmon,
        testmon_data: TestmonData,
        running_as="single",
        cov_plugin=None,
        live_worker=False,
        completed=None,
    ):
        self.testmon_data: TestmonData = testmon_data
        self.testmon: TestmonCollector = testmon
        self._running_as = running_as
        self.live_worker = live_worker
        self.completed = completed
        self.collection_inputs: dict[object, dict[str, str | None]] = {}
        self.shared_fixture_inputs: dict[object, dict[str, str | None]] = {}
        self.shared_fixture_coverage: dict[object, dict[str, set[int]]] = {}

        self._worker_reports: list[pytest.TestReport] = []
        self.pending_phases = defaultdict(dict)
        self.raw_test_names = []
        self.cov_plugin = cov_plugin
        self._sessionstarttime = time.time()

    @pytest.hookimpl(trylast=True, hookwrapper=True)
    def pytest_make_collect_report(self, collector):  # pylint: disable=unused-argument
        observed: dict[str, str | None] = {}
        token = active_files.set((self.testmon.input_root, observed))
        import_token = collect_import_inputs.set(
            self.testmon.import_inputs if self.live_worker else None
        )
        try:
            outcome = yield
        finally:
            collect_import_inputs.reset(import_token)
            active_files.reset(token)
        if observed:
            self.collection_inputs[collector] = observed
        if self._running_as != "worker":
            self.raw_test_names.extend(found_tests(outcome))

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):  # pylint: disable=unused-argument
        should_sync = not session.testsfailed and self._running_as in (
            "single",
            "controller",
        )
        if should_sync:
            # The names are from before any deselection; only an argument that names a
            # test or a class keeps pytest from collecting the rest of the file.
            config.testmon_data.sync_db_fs_tests(
                retain=set(self.raw_test_names),
                complete=collection_contains_all_file_tests(config),
                whole_project=can_prune_observations(config),
            )

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item, nextitem):  # pylint: disable=unused-argument
        self.testmon.start_testmon(
            item.nodeid,
            nextitem.nodeid if nextitem else None,
            own_line(item, str(item.config.rootpath)),
        )
        observed = self.testmon.file_inputs.setdefault(item.nodeid, {})
        if self.live_worker:
            root = self.testmon.input_root
            if test_requires_execution(root, home_file(item.nodeid)):
                record_input(observed, OPAQUE, None)
            paths = [item.config.inipath] if item.config.inipath else []
            for directory in item.path.parents:
                if not directory.is_relative_to(root):
                    break
                paths.append(directory / "conftest.py")
            for path in paths:
                if path.is_relative_to(root):
                    name = FILE_INPUT_PREFIX + path.relative_to(root).as_posix()
                    record_input(observed, name, file_identity(root, name))
        if self.collection_inputs:
            for collector in item.listchain():
                for name, identity in self.collection_inputs.get(collector, {}).items():
                    record_input(observed, name, identity)
        token = active_files.set((self.testmon.input_root, observed))
        try:
            result = yield
            if result.excinfo and issubclass(result.excinfo[0], BaseException):
                self.testmon.discard_current()
        finally:
            active_files.reset(token)
            # xdist and all logreport wrappers have finished, but terminal stats keep the reports.
            for report in self._worker_reports:
                report.__dict__.pop("nodes_files_lines", None)
                report.__dict__.pop("nodes_imports", None)
                report.__dict__.pop("module_index", None)
                report.__dict__.pop("testmon_teardowns", None)
                report.__dict__.pop("testmon_required_fixtures", None)
                report.__dict__.pop("testmon_closed_fixtures", None)
            self._worker_reports.clear()

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_fixture_setup(self, fixturedef, request):
        scope = active_files.get()
        if scope is None or request.scope == "function":
            yield
            return
        root, enclosing = scope
        observed: dict[str, str | None] = {}
        covered: dict[str, set[int]] = {}
        token = active_files.set((root, observed))
        coverage = self.testmon.cov if self.live_worker else None
        fixture_context = f"{FIXTURE_CONTEXT_PREFIX}{id(fixturedef)}"
        previous_context = self.testmon.current_context
        if coverage:
            self.testmon.current_context = fixture_context
            coverage.switch_context(fixture_context)
        try:
            yield
        finally:
            if coverage:
                coverage.switch_context(previous_context)
                self.testmon.current_context = previous_context
                data = coverage.get_data()
                data.set_query_context(fixture_context)
                try:
                    for path in data.measured_files():
                        source_path = Path(path)
                        lines = data.lines(path)
                        if lines and source_path.is_relative_to(root):
                            filename = source_path.relative_to(root).as_posix()
                            covered[filename] = set(lines)
                            name = FILE_INPUT_PREFIX + filename
                            record_input(observed, name, file_identity(root, name))
                finally:
                    data.set_query_contexts(None)
                source = getsourcefile(fixturedef.func)
                if source and Path(source).is_relative_to(root):
                    name = FILE_INPUT_PREFIX + Path(source).relative_to(root).as_posix()
                    record_input(observed, name, file_identity(root, name))
            active_files.reset(token)
            resolved = request._fixture_defs
            # A fixture with request can resolve dependencies dynamically.
            dependencies = (
                resolved if "request" in fixturedef.argnames else fixturedef.argnames
            )
            for dependency in dependencies:
                fixture = resolved.get(dependency)
                for name, identity in self.shared_fixture_inputs.get(
                    fixture, {}
                ).items():
                    record_input(observed, name, identity)
                for filename, lines in self.shared_fixture_coverage.get(
                    fixture, {}
                ).items():
                    covered.setdefault(filename, set()).update(lines)
            if covered:
                self.shared_fixture_coverage[fixturedef] = covered
                # A fixture that skips before returning may never reach _fixture_defs.
                if previous_context and not previous_context.startswith(
                    FIXTURE_CONTEXT_PREFIX
                ):
                    self.testmon.add_fixture_coverage(previous_context, covered)
            if observed:
                self.shared_fixture_inputs[fixturedef] = observed
                for name, identity in observed.items():
                    record_input(enclosing, name, identity)

    def pytest_fixture_post_finalizer(self, fixturedef):
        self.shared_fixture_inputs.pop(fixturedef, None)
        self.shared_fixture_coverage.pop(fixturedef, None)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item):
        scope = active_files.get()
        if not self.live_worker or scope is None:
            yield
            return
        root, enclosing = scope
        observed = self.testmon.teardowns.setdefault(item.nodeid, {})
        self.testmon.cov.switch_context(TEARDOWN_CONTEXT_PREFIX + item.nodeid)
        token = active_files.set((root, observed))
        try:
            yield
        finally:
            active_files.reset(token)
            self.testmon.cov.switch_context(item.nodeid)
            for name, identity in observed.items():
                record_input(enclosing, name, identity)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):  # pylint: disable=unused-argument
        result = yield
        if call.when != "teardown" and (
            self.shared_fixture_inputs or self.shared_fixture_coverage
        ):
            request = getattr(item, "_request", None)
            resolved = getattr(request, "_fixture_defs", {})
            observed = self.testmon.file_inputs.setdefault(item.nodeid, {})
            for fixturedef in resolved.values():
                for name, identity in self.shared_fixture_inputs.get(
                    fixturedef, {}
                ).items():
                    record_input(observed, name, identity)
                fixture_coverage = self.shared_fixture_coverage.get(fixturedef)
                if fixture_coverage:
                    self.testmon.add_fixture_coverage(item.nodeid, fixture_coverage)
        if (
            call.when == "setup"
            and result.get_result().skipped
            and item.nodeid in self.testmon.fixture_coverage
        ):
            self.testmon.skipped_fixture_setups.add(item.nodeid)
        if call.when == "teardown":
            report = result.get_result()
            # Reporting plugins can run after the verdict, even when this batch stays buffered.
            if self.live_worker:
                active_files.set(None)
            report.nodes_files_lines = self.testmon.get_batch_coverage_data()
            report.nodes_imports = self.testmon.nodes_imports(report.nodes_files_lines)
            report.module_index = self.testmon.module_index(report.nodes_files_lines)
            if self.live_worker and report.nodes_files_lines:
                teardowns, self.testmon.teardowns = self.testmon.teardowns, {}
                report.testmon_teardowns = (
                    teardowns,
                    self.testmon.nodes_imports(teardowns),
                )
            result.force_result(
                report
            )  # under xdist, report is serialized on the worker and sent to the controller

    @pytest.hookimpl(trylast=True)
    def pytest_runtest_logreport(self, report):
        if self._running_as == "worker":
            if self.live_worker or report.when == "teardown":
                self._worker_reports.append(report)
            return

        # Workers flush independently and can run the same nodeid (--dist=each).
        worker = getattr(report, "worker_id", None)
        phases = self.pending_phases[worker].setdefault(report.nodeid, {})
        phases[report.when] = PhaseResult(report.outcome, report.duration)
        if self.completed is not None:
            self.completed.record(report)
            report.__dict__.pop("testmon_required_fixtures", None)
            report.__dict__.pop("testmon_closed_fixtures", None)
        if report.when == "teardown" and hasattr(report, "nodes_files_lines"):
            # Pytest's terminal statistics may retain the report until exit.
            # These fields belong to testmon and have already crossed the wire.
            nodes = report.__dict__.pop("nodes_files_lines")
            imports = report.__dict__.pop("nodes_imports", None)
            index = report.__dict__.pop("module_index", None)
            teardowns = report.__dict__.pop("testmon_teardowns", None)
            if nodes:
                self._save_batch(worker, nodes, imports, index, teardowns)

    def _save_batch(self, worker, nodes, imports, index, teardowns=None):
        pending = self.pending_phases[worker]
        executions, dependency_sets = self.testmon_data.get_tests_fingerprints(
            nodes, pending, imports, index
        )
        if self.completed is not None:
            closing = {}
            if teardowns:
                lines, teardown_imports = teardowns
                closing, sets = self.testmon_data.get_tests_fingerprints(
                    {
                        name: files
                        for name, files in lines.items()
                        if name in self.completed.closers
                    },
                    {},
                    teardown_imports,
                    index,
                )
                closing = with_plain_dependencies(closing, sets)
            for batch in self.completed.accept_batches(
                with_plain_dependencies(executions, dependency_sets), closing
            ):
                self.testmon_data.save_test_execution_file_fps(batch, {})
        elif executions:
            self.testmon_data.save_test_execution_file_fps(executions, dependency_sets)
        for node in nodes:
            pending.pop(node, None)

    def pytest_keyboard_interrupt(self, excinfo):  # pylint: disable=unused-argument
        if self._running_as == "single":
            nodes = self.testmon.get_batch_coverage_data()
            self._save_batch(
                None,
                nodes,
                self.testmon.nodes_imports(nodes),
                self.testmon.module_index(nodes),
            )
            self.testmon.close()

    def pytest_sessionfinish(self, session):  # pylint: disable=unused-argument
        if self._running_as in ("single", "controller"):
            self.testmon_data.finish_execution(
                time.time() - self._sessionstarttime,
                session.config.testmon_config.select,
            )
        self.testmon.close()


class TestmonXdistSync:
    def __init__(self, sync=True):
        self.await_nodes = 0
        self.sync = sync
        self._selection = None

    def pytest_configure_node(self, node):
        """Controller side, once per worker: send it what to deselect and how to order.

        Deciding once here, instead of each worker asking the storage, keeps the workers'
        collections identical (xdist requires it) whatever happens to testmon.net meanwhile.
        """
        # Count the node here, before it starts: counting it when it reports ready would let a
        # fast worker's collection trigger sync_db_fs_tests while a slow one is still collecting.
        self.await_nodes += 1

        if self._selection is None:
            select: TestmonSelect = node.config.pluginmanager.get_plugin(
                "TestmonSelect"
            )
            select.preserve_managed_proof_tests()
            self._selection = {
                "deselected_files": list(select.deselected_files),
                "unlisted_files": list(select.unlisted_files),
                "deselected_tests": list(select.deselected_tests),
                "to_run": list(select.to_run),
                "checked_files": {
                    file: digest.hex() for file, digest in select.checked_files.items()
                },
                "avg_durations": dict(select.avg_durations),
            }
            # One worker says in the end what it collected, before anything was
            # deselected: all workers collect the same.
            node.workerinput["testmon_report_collected"] = True
        node.workerinput["testmon_exec_id"] = node.config.testmon_data.exec_id
        node.workerinput["testmon_selection"] = self._selection

    def pytest_xdist_node_collection_finished(self, node, ids):  # pylint: disable=invalid-name
        self.await_nodes += -1
        if self.await_nodes == 0 and self.sync:
            # Remember runnable tests even if the worker later crashes. Collection
            # errors and deselection can both leave names out of this list.
            node.config.testmon_data.sync_db_fs_tests(retain=set(ids), complete=False)

    def pytest_testnodedown(self, node, error):  # pylint: disable=unused-argument
        collected = getattr(node, "workeroutput", {}).get("testmon_collected")
        if collected is not None and self.sync:
            node.config.testmon_data.sync_db_fs_tests(
                retain=collected,
                complete=collection_contains_all_file_tests(node.config),
                whole_project=can_prune_observations(node.config),
            )


def found_tests(outcome):
    """The tests in the report of a collector (the outcome of pytest_make_collect_report,
    seen by a wrapper that is the last one): what it found, before a plugin or pytest
    takes a part of it (--lf, an argument that names a test). Also the items pytest
    does not make from a Python name, as the tests of a unittest.TestCase.

    A test that is found and does not run has to be known, or its file is not
    collected again while the known tests of the file are stable."""
    report = outcome.excinfo is None and outcome.get_result()
    return [
        node.nodeid
        for node in (report and report.passed and report.result) or ()
        if isinstance(node, pytest.Item)
    ]


def sort_items_by_duration(items, avg_durations) -> None:
    items.sort(key=lambda item: avg_durations[item.nodeid])
    items.sort(
        key=lambda item: avg_durations[get_test_execution_class_name(item.nodeid)]
    )
    items.sort(
        key=lambda item: avg_durations[get_test_execution_module_name(item.nodeid)]
    )


def format_time_saved(seconds):
    if not seconds:
        seconds = 0
    if seconds >= 3600:
        return f"{int(seconds / 3600)}h {int((seconds % 3600) / 60)}m"
    return f"{int(seconds / 60)}m {int((seconds % 60) % 60)}s"


class TestmonSelect:  # pylint: disable=too-many-instance-attributes
    def __init__(self, config, testmon_data: TestmonData, selection=None):
        """`selection`: on an xdist worker, the controller's decision (no testmon_data)."""
        self.testmon_data: TestmonData = testmon_data
        self.config = config
        self._interrupted = False
        self._avg_durations = None
        self._deselected = 0
        self._proof_tests_preserved = selection is not None
        # {test file: node ids} as the collectors find them, before anything is taken away.
        self.collected = {}
        self.report_collected = bool(
            getattr(config, "workerinput", {}).get("testmon_report_collected")
        )

        # Sets: all are looked up once per collected file or test (issue #292).
        if selection is not None:
            self.deselected_files = set(selection["deselected_files"])
            self.unlisted_files = set(selection["unlisted_files"])
            self.deselected_tests = set(selection["deselected_tests"])
            self.to_run = set(selection["to_run"])
            self.checked_files = {
                file: bytes.fromhex(digest)
                for file, digest in selection["checked_files"].items()
            }
            self._avg_durations = defaultdict(int, selection["avg_durations"])
            return

        # A file whose tests are all stable is not collected; of a file with tests to
        # run, the stable ones are deselected. A test that failed runs again.
        # .testmondata knows the stable tests by name. testmon.net names the tests to
        # run: in a file to collect the others are deselected, if they are those it
        # expects there (checked_files); if pytest collects others, the file runs.
        # Where it does not know the tests of a file, it names the stable ones too.
        # pytest collects a stable file all the same if it was started for it. Then its
        # stable tests are deselected by name, or all of them (unlisted_files).
        self.deselected_files = set(testmon_data.skip_files)
        self.unlisted_files = set(testmon_data.unlisted_files)
        self.deselected_tests = (
            testmon_data.stable_test_names - testmon_data.failed_test_names
        )
        self.to_run = set(testmon_data.plan.tests) if testmon_data.plan else set()
        self.checked_files = dict(testmon_data.checked_files)
        self.original_deselected_files = frozenset(self.deselected_files)
        self.original_deselected_tests = frozenset(self.deselected_tests)

    def restored(self, nodeid: str) -> bool:
        """A scheduled case restored after our original selection must execute."""
        return (
            nodeid in self.original_deselected_tests
            or home_file(nodeid) in self.original_deselected_files
        )

    def reuse_veto(self, nodeid: str) -> bool:
        return self.restored(nodeid) or nodeid in self.testmon_data.failed_test_names

    def preserve_managed_proof_tests(self):
        if self._proof_tests_preserved:
            return
        self._proof_tests_preserved = True
        proofs = self.config.pluginmanager.get_plugin("testmon-v2-proof-events")
        if proofs is None or not proofs.manifests:
            return
        managed = proofs.manifests.keys()
        file_recipes = proofs.managed_files
        files = {home_file(name) for name in managed} | file_recipes
        self.deselected_files.difference_update(files)
        self.unlisted_files.difference_update(files)
        self.deselected_tests = {
            name
            for name in self.deselected_tests
            if name not in managed and home_file(name) not in file_recipes
        }
        for path in files:
            self.checked_files.pop(path, None)

    def pytest_sessionstart(self):
        self.preserve_managed_proof_tests()

    @property
    def avg_durations(self):
        if self._avg_durations is None:
            self._avg_durations = self.testmon_data.avg_durations
        return self._avg_durations

    def pytest_ignore_collect(self, collection_path: Path, config):
        strpath = cached_relpath(str(collection_path), str(config.rootpath))
        if strpath in self.deselected_files and self.config.testmon_config.select:
            return True
        return None

    @pytest.hookimpl(trylast=True, hookwrapper=True)
    def pytest_make_collect_report(self, collector):  # pylint: disable=unused-argument
        outcome = yield
        for name in found_tests(outcome):
            self.collected.setdefault(home_file(name), []).append(name)

    def expected_files(self):
        """The files where pytest collected, besides the tests to run, exactly the tests
        the plan expects: those are stable."""
        return {
            file
            for file, digest in self.checked_files.items()
            if file in self.collected
            and digest
            == codec.names_digest(
                file, [name for name in self.collected[file] if name not in self.to_run]
            )
        }

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, session, config, items):  # pylint: disable=unused-argument
        if self.report_collected and not session.testsfailed:
            # Check at collection, while failures can only be collection errors.
            session.config.workeroutput["testmon_collected"] = [
                name for names in self.collected.values() for name in names
            ]
        expected = self.expected_files()
        if self.testmon_data is not None:
            self.testmon_data.mismatched_files = (
                set(self.checked_files) & set(self.collected)
            ) - expected
        selected = []
        deselected = []
        for item in items:
            file = home_file(item.nodeid)
            if (
                item.nodeid in self.deselected_tests
                or file in self.unlisted_files
                or (file in expected and item.nodeid not in self.to_run)
            ):
                deselected.append(item)
            else:
                selected.append(item)
        self._deselected = len(deselected)

        sort_items_by_duration(selected, self.avg_durations)

        if self.config.testmon_config.select:
            items[:] = selected
            session.config.hook.pytest_deselected(
                items=([FakeItemFromTestmon(session.config)] * len(deselected))
            )
        else:
            sort_items_by_duration(deselected, self.avg_durations)
            items[:] = selected + deselected

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        if (
            self.deselected_tests or self.deselected_files or self._deselected
        ) and exitstatus == ExitCode.NO_TESTS_COLLECTED:
            session.exitstatus = ExitCode.OK

    @pytest.hookimpl(trylast=True)
    def pytest_terminal_summary(self):
        if self._interrupted or self.testmon_data is None:
            return

        if not self.config.option.verbose >= 2:
            return

        (
            run_saved_time,
            run_all_time,
            run_saved_tests,
            run_all_tests,
            total_saved_time,
            total_all_time,
            total_saved_tests,
            total_tests_all,
        ) = self.testmon_data.fetch_saving_stats(self.config.testmon_config.select)

        terminal_reporter = TerminalReporter(self.config)
        potential_or_not = ""
        if not self.config.testmon_config.select:
            potential_or_not = "Potential t"
        else:
            potential_or_not = "T"
        terminal_reporter.section(
            f"{potential_or_not}estmon savings (deselected/no testmon)",
            "=",
            **{"blue": True},
        )

        try:
            tests_all_ratio = f"{100.0 * total_saved_tests / total_tests_all:.0f}"
        except ZeroDivisionError:
            tests_all_ratio = "0"
        try:
            tests_current_ratio = f"{100.0 * run_saved_tests / run_all_tests:.0f}"
        except ZeroDivisionError:
            tests_current_ratio = "0"
        msg = f"this run: {run_saved_tests}/{run_all_tests} ({tests_current_ratio}%) tests, "
        msg += format_time_saved(run_saved_time) + "/" + format_time_saved(run_all_time)
        msg += f", all runs: {total_saved_tests}/{total_tests_all} ({tests_all_ratio}%) tests, "
        msg += (
            format_time_saved(total_saved_time)
            + "/"
            + format_time_saved(total_all_time)
        )
        terminal_reporter.write_line(msg)

    def pytest_keyboard_interrupt(self, excinfo):  # pylint: disable=unused-argument
        self._interrupted = True


class FakeItemFromTestmon:  # pylint: disable=too-few-public-methods
    def __init__(self, config):
        self.config = config
