import pytest
from collections import Counter
from testmon.graph import XFAILED
from testmon.http import SessionError, unavailable
from testmon.recovery.unimported import (
    DEFINES_TESTS,
    FILE_REUSED,
    REUSED,
    ReusedFiles,
)


class Recovery:
    """Report what was reused, and run it after all when nothing proves it."""

    def _reuse_unread(self) -> bool:
        """Reuse the whole run on the plan summary, reading no discovery manifest."""
        option = self.config.option
        if not self.reuses or self.selected_within:
            return False
        if option.testmon_list_reused or option.doctestmodules:
            return False
        if not self.run.complete_if_settled():
            return False
        stand_ins = [path for path in self.run.discoveries if self._defines_tests(path)]
        self.reused_files = list(self.run.discoveries), stand_ins
        self.config.pluginmanager.register(
            ReusedFiles(*self.reused_files), "testmon-reused-files"
        )
        self.run.close()
        self.run = None
        return True

    def answered_files(self) -> set[str]:
        """The files that have nothing left to run, as the plan stands now."""
        return set(self._prune()) if self.reuses else set()

    def _prune(self) -> dict[str, tuple[str, ...]]:
        """The files with nothing to run, each with what stands in for it.

        Listing their tests means reading every answered question, so unless
        they are asked for, one entry stands for a file.
        """
        option = self.config.option
        unread = None
        if not (
            option.testmon_list_reused or option.doctestmodules or self.selected_within
        ):
            unread = self.run.unread_files()
        if unread is None:
            return self.run.settled_manifests()
        paths = unread
        self.unread = frozenset(paths)
        return {
            path: (f"{path}::{path}",) if self._defines_tests(path) else ()
            for path in paths
        }

    def _defines_tests(self, path: str) -> bool:
        if not path.endswith(".py"):
            return False
        return bool(DEFINES_TESTS.search((self.config.rootpath / path).read_bytes()))

    def _unimportable(self, pruned) -> dict[str, tuple[str, ...]]:
        """The answered files whose tests can be listed without importing them.

        A file with no test is collected, so pytest can say there is none.
        Doctest collection imports a file anyway, under the same node ids.
        """
        if self.config.option.doctestmodules:
            return {}
        return {
            path: cases
            for path, cases in pruned.items()
            if cases and path.endswith(".py") and path not in self.selected_within
        }

    def _lose_service(self, error: SessionError) -> None:
        """Stop talking to a service that failed; pytest carries on by itself."""
        if not unavailable(error):
            raise error
        if self.outage is None:
            self.outage = error
            if self.run is not None:
                self.run.abandon(error)

    def _unimported_files(self, cases) -> Counter:
        """How many of these cases belong to each file that was not imported."""
        return Counter(self.places[case][0] for case in self.unimported & set(cases))

    def _report_set_aside(self, cases) -> None:
        """Report what did not run: by test, or by file if it was not imported."""
        files, xfailed = Counter(), frozenset()
        if not self.config.option.testmon_list_reused:
            files = self._unimported_files(cases)
        elif self.run is not None and self.outage is None:
            xfailed = frozenset(self.run.names_answered(XFAILED.id))
        for case in sorted(cases):
            if self.places[case][0] not in files:
                self._report_reused(case, self.places[case], xfail=case in xfailed)
        for path, count in sorted(files.items()):
            reason = (
                FILE_REUSED
                if path in self.unread
                else f"reused by TestTorrent: {count} tests in this file have a recorded pass"
            )
            self._report_reused(f"{path}::{path}", (path, None, path), reason)

    def _report_reused(
        self, case: str, location, reason: str = REUSED, *, xfail: bool = False
    ) -> None:
        """Skipped, with the reason: what terminal and JUnit reports can show."""
        report = pytest.TestReport(
            nodeid=case,
            location=location,
            keywords={},
            outcome="skipped",
            longrepr=(location[0], location[1] or 0, "Skipped: " + reason),
            when="setup",
        )
        report.testmon_reused = True
        if xfail:
            report.wasxfail = REUSED
        hooks = self.config.hook
        hooks.pytest_runtest_logstart(nodeid=case, location=location)
        hooks.pytest_runtest_logreport(report=report)
        hooks.pytest_runtest_logfinish(nodeid=case, location=location)

    def _inspect(self, plan) -> None:
        """Note reused tests the plan no longer proves, once none can be run."""
        assert self.run is not None
        if self.dispatchable or plan.failed_observations:
            return
        omitted = {**self.run.omitted_aggregates, **self.reused_aggregates}
        # A case the plan no longer mentions is as unproven as one it reopens.
        self.unproven = tuple(
            sorted(
                {
                    case
                    for case, ident in omitted.items()
                    if plan.fragments.get(ident, {}).get("state") != "satisfied"
                }
                | self._reopened_unread(plan)
            )
        )

    def _reopened_unread(self, plan) -> set[str]:
        """Names among the files reused unread. Only unfinished questions are read."""
        if not self.unread:
            return set()
        return {
            name
            for name in self.run.unfinished_names()
            if name.partition("::")[0] in self.unread
        }

    def _fail_unproven(self) -> None:
        """A test neither run nor proven must not end in a passing run."""
        self.verdict = pytest.ExitCode.TESTS_FAILED
        terminal = self.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.ensure_newline()
            terminal.write_line(
                "TestTorrent: these were reused, but the service no longer shows them as "
                "passed, and they can no longer run here. Run them again:",
                red=True,
            )
            for case in self.unproven:
                terminal.write_line("  " + case, red=True)

    def _report_outage(self) -> None:
        if self.run is not None:
            self.run.close()
        terminal = self.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is None:
            return
        line = (
            f"TestTorrent: the service is unavailable ({self.outage}); "
            "this run was not published"
        )
        if kept := len(self.reused_cases) + len(self.unimported):
            what = f"{kept} tests"
            line += f"; {what} stay reused on answers it gave before failing"
        else:
            line += " and nothing was reused"
        terminal.ensure_newline()
        terminal.write_line(line)
