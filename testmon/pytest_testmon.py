# -*- coding: utf-8 -*-
"""
Main module of testmon pytest plugin.
"""

import sys
import time
import xmlrpc.client
import os
import platform
from hashlib import sha256

from datetime import date, timedelta

import pytest

from _pytest.config import Config

from testmon.configure import TmConf

from testmon.testmon_core import (
    TestmonCollector,
    eval_environment,
    TestmonData,
    home_file,
    TestmonException,
    cached_relpath,
    REMOTE_TIMEOUT,
    timeout_transport,
)
from testmon import configure
from testmon.live_results import CompletedObservations, LiveResults
from testmon.import_graph import ImportRecorder
from testmon.app import register_graph_runtime
from testmon.selection import (
    TestmonCollect,
    TestmonSelect,
    TestmonXdistSync,
    can_prune_observations,
)
from testmon.package_inputs import package_scope
from testmon.evidence import SharedFixtureReports
from testmon.consumption import enable_runtime_audit
from testmon.http import session as http_session
from testmon.http import ApiSession
from testmon.common import get_logger, get_system_packages
from testmon.features.peers import Board, run_peers

SURVEY_NOTIFICATION_INTERVAL = timedelta(days=28)
HOSTED_URL = "https://api1.testmon.net/"

logger = get_logger(__name__)


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config):
    early_config.testmon_start_ns = time.time_ns()
    options = early_config.known_args_namespace
    if getattr(options, "tmnet", False) or getattr(options, "tmnet_transport", None):
        # Installed before the first conftest so that its imports are observed.
        recorder = ImportRecorder(early_config.rootpath)
        early_config.testmon_imports = recorder
        recorder.install()
        early_config.add_cleanup(recorder.restore)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """With peers asked for, this process only launches them and runs no test."""
    if getattr(config.option, "testtorrent_peers", None):
        return _launch_peers(config)
    return None


def _launch_peers(config) -> int:
    """Open the launcher's own run, to read the plan the peers share."""
    config._do_configure()
    try:
        controller = config.pluginmanager.get_plugin("testmon-graph-controller")
        if controller is None:
            return run_peers(config)
        controller.collects = False
        controller.pytest_sessionstart(None)
        if controller.run is None:
            return run_peers(config)
        board = Board(controller)
        try:
            return run_peers(config, board)
        finally:
            board.close()
    finally:
        config._ensure_unconfigure()


def pytest_addoption(parser):
    peers = parser.getgroup("testtorrent")
    peers.addoption(
        "--testtorrent-peers",
        type=int,
        metavar="N",
        help="Run the suite as N peer processes, each taking batches of test files.",
    )
    peers.addoption(
        "--testtorrent-batch",
        type=int,
        default=20,
        metavar="FILES",
        help="Test files one peer process runs before it ends (default: 20).",
    )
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
        "--testmon-order-seed",
        dest="testmon_order_seed",
        type=int,
        default=os.environ.get("TESTMON_ORDER_SEED"),
        help="Repeat the file order of an earlier --tmnet run under xdist. "
        "TESTMON_ORDER_SEED sets it too.",
    )
    group.addoption(
        "--testmon-list-reused",
        action="store_true",
        default=bool(os.environ.get("TESTMON_LIST_REUSED")),
        help="Report every reused --tmnet test by name, which reads the recorded "
        "test lists. TESTMON_LIST_REUSED sets it too.",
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
    parser.addini(
        "testtorrent_retry_seconds",
        "how long an open run resends a result the service has not taken",
        default="60",
    )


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

            headers = [("x-api-key", tmnet_api_key.strip())]
            rpc_proxy = xmlrpc.client.ServerProxy(
                url, allow_none=True, transport=timeout_transport(url, headers=headers)
            )

            def connect(path, timeout):
                return xmlrpc.client.ServerProxy(
                    url.rstrip("/") + "/" + path,
                    allow_none=True,
                    transport=timeout_transport(
                        url, headers=headers, timeout=timeout, gzip_requests=True
                    ),
                )

    session = rpc_proxy if isinstance(rpc_proxy, ApiSession) else None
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


def live_controller_enabled(
    config: Config,
    should_select: bool,
    should_collect: bool,
    session: ApiSession | None,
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
        config.pluginmanager.register(SharedFixtureReports(), "testmon-shared-fixtures")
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
    configured_url = config.getini("tmnet_url")
    native = config.getoption("tmnet_transport") == "v2" or (
        tm_conf.tmnet
        and configured_url
        and configured_url.rstrip("/") != HOSTED_URL.rstrip("/")
    )
    if native and (tm_conf.select or tm_conf.collect):
        if not tm_conf.tmnet:
            raise pytest.UsageError("--tmnet-transport=v2 requires --tmnet")
        if get_running_as(config) == "worker":
            register_graph_runtime(config, None, "")
        else:
            key = resolve_api_key(
                config.getini("tmnet_api_key"), config.inipath, os.environ
            )
            if not key:
                raise pytest.UsageError(
                    "TMNET_API_KEY is required for the TestTorrent service"
                )
            environment = config.getoption(
                "environment_expression"
            ) or eval_environment(config.getini("environment_expression"))
            compatibility = sha256(
                repr(
                    (
                        environment,
                        tuple(sys.version_info[:3]),
                        sys.platform,
                        platform.machine(),
                        package_scope(config.getini("testmon_ignore_dependencies")),
                    )
                ).encode()
            ).hexdigest()
            timing = None
            if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or os.getenv(
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
            ):
                from testmon.startup import start_tracing

                timing = start_tracing(
                    config, getattr(config, "testmon_start_ns", None)
                )
            http = ApiSession(
                configured_url or HOSTED_URL,
                key,
                REMOTE_TIMEOUT,
                read_timeout=http_session.READ_TIMEOUT,
                timing=timing,
            )
            register_graph_runtime(config, http, compatibility)
        return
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
