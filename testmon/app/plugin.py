"""Ordinary pytest hooks for a collaborative run.

Workers collect and report actual execution phases to xdist. The controller
owns graph exchange, attempt batches, observation receipts and the plan stream.
"""

import pytest
from testmon.app.capture import PhaseCapture
from testmon.app.controller import GraphController
from testmon.evidence import ReleasePhaseReports, SharedFixtureReports
from testmon.http import ApiSession
from testmon.recovery import REUSED_FILES, ReusedFiles, UNIMPORTED, Unimported


def register_graph_runtime(config, http: ApiSession | None, environment: str) -> None:
    """Attach the native controller or an xdist worker to ordinary pytest."""
    config.pluginmanager.register(
        ReleasePhaseReports(), "testmon-native-report-release"
    )
    if reused := getattr(config, "workerinput", {}).get(REUSED_FILES):
        config.pluginmanager.register(ReusedFiles(*reused), "testmon-reused-files")
    if cases := getattr(config, "workerinput", {}).get(UNIMPORTED):
        config.pluginmanager.register(Unimported(cases), "testmon-unimported")
    if http is not None:
        if config.pluginmanager.has_plugin("xdist") and config.option.dist == "each":
            raise pytest.UsageError(
                "--tmnet cannot be used with --dist each: every worker runs every "
                "test, so none can be skipped or shared; run without --tmnet"
            )
        controller = GraphController(config, http, environment)
        config.pluginmanager.register(controller, "testmon-graph-controller")
        if config.pluginmanager.has_plugin("xdist") and config.option.dist != "no":
            return
    config.pluginmanager.register(PhaseCapture(config), "testmon-native-phase-capture")
    config.pluginmanager.register(SharedFixtureReports(), "testmon-native-fixtures")
