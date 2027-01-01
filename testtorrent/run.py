"""The pytest plugin of one run. Import it only under the watch: it imports pytest."""

from collections.abc import Collection
from typing import Any

import pytest

Reply = dict[str, Any]

# The stock plugin under its registered name, its module's, and the name its docs use.
STOCK_TESTMON = ("pytest-testmon", "testmon", "testmon.pytest_testmon")
# Its options and ini keys (testmon/pytest_testmon.py): a repository may set them, here they do nothing.
_FLAGS = ("testmon", "testmon-noselect", "testmon-nocollect", "testmon-forceselect", "testmon-singleprocess", "tmnet", "tmnet-mirror")
_INI = ("environment_expression", "testmon_ignore_dependencies", "tmnet_url", "tmnet_api_key")


class Run:
    """A pytest plugin: runs only the asked tests and attributes what each one executes."""

    def __init__(self, tracking: Any, asked: Collection[str] | None) -> None:
        self.tracking = tracking
        self.asked = asked
        self.collected: list[str] = []
        self.tests: dict[str, list[Any]] = {}
        self.failures: list[str] = []
        # The same reports by the file or directory that did not collect.
        self.broken: dict[str, list[str]] = {}

    def pytest_addoption(self, parser: Any) -> None:
        for flag in _FLAGS:
            parser.addoption(f"--{flag}", action="store_true", dest=f"ignored_{flag}")
        parser.addoption("--no-testmon", action="store_true", dest="ignored_off")
        parser.addoption("--testmon-env", dest="ignored_env")
        for key in _INI:
            parser.addini(key, "testmon's, unused", type="args" if key.endswith("dependencies") else "string")

    def pytest_collection_modifyitems(self, items: list[Any]) -> None:
        self.collected = [item.nodeid for item in items]
        if self.asked is not None:
            items[:] = [item for item in items if item.nodeid in self.asked]

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: Any) -> Any:
        self.tracking.switch(item.nodeid)
        yield
        self.tracking.switch(None)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_fixture_setup(self, fixturedef: Any) -> Any:
        # A wider fixture runs in one test and serves others: its lines are the file's.
        if fixturedef.scope == "function":
            yield
            return
        before = self.tracking.switch(None)
        yield
        self.tracking.switch(before)

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.tests.setdefault(report.nodeid, []).append(report)

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.failures.append(report.longreprtext)
            self.broken.setdefault(report.nodeid.split("::")[0], []).append(report.longreprtext)

    def outcome(self, test: str) -> Reply:
        """`pass` only for a test that ran its call and failed nowhere; a skip is its own outcome."""
        reports = self.tests.get(test, [])
        failed = [r.longreprtext for r in reports if r.failed] or self.failures
        if failed:
            report = "\n".join(failed).encode()[:65536].decode(errors="ignore")
            return {"outcome": "fail", "report": report}
        if any(r.skipped for r in reports):
            return {"outcome": "skipped"}
        ran = any(r.when == "call" for r in reports)
        return {"outcome": "pass" if ran else "not_run"}
