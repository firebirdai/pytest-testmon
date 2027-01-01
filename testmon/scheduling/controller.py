import pytest
from contextlib import suppress
from hashlib import sha256
from testmon.evidence import PHASES
from testmon.graph import Node, ProtocolError, canonical_json
from testmon.http import SessionError


class Scheduling:
    """Lease tests and hand them out."""

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_make_scheduler(self, config, log):
        if self.run is None:
            return None
        from testmon.scheduling.scheduler import GraphScheduler

        self.seed = config.getoption("testmon_order_seed")
        if self.seed is None:
            self.seed = int.from_bytes(sha256(self.run.id.encode()).digest()[:4])
        scheduler = GraphScheduler(
            config,
            log,
            seed=self.seed,
            fall_back=self.must_run_everything,
            confirm=self.confirm,
            workers=self.workers,
            admit=self.admit,
            answered=self.answered,
            ran_ahead=self.unleased.update,
            settled=self.settle,
            exhausted=self._report_selection,
            preferred=self._preferred_offset,
        )
        self.close_scheduler = scheduler.close
        return scheduler

    def _preferred_offset(self, collection, pending: list[int]) -> int:
        assert self.run is not None
        return self.run.plan.preferred_offset(
            id(pending),
            len(pending),
            (
                (offset, self.pending_question(collection[index]))
                for offset, index in enumerate(pending)
            ),
        )

    def settle(self, cases, unsent=()) -> None:
        """The lease for cases that ran ahead of it has arrived."""
        # Answered before a worker had them: nothing of theirs is held.
        self.unleased.difference_update(unsent)
        for case in cases:
            self.unleased.discard(case)
            reports = self.held.pop(case, ())
            if case in self.reused_cases:
                # Answered elsewhere after all; it ran here, so it says what it saw.
                self.reused_cases.discard(case)
                self.reused_aggregates.pop(case, None)
                if attempts := self.spare.pop(case, None):
                    self.attempts[case] = attempts
            for report in reports:
                self.pytest_runtest_logreport(report)

    def answered(self, case: str) -> bool:
        """Drops a leased test whose body the plan now shows as answered."""
        question = self.pending_question(case)
        if not self.reuses or question is None or self.must_run_everything():
            return False
        if case in self.owing:
            return False
        # The whole test, not its body alone: a run that drops a body while its
        # setup or cleanup is still open cannot be completed.
        aggregate = self.aggregate_goals[case]
        if not (self.run.plan.answered(question) and self.run.plan.answered(aggregate)):
            return False
        self.reused_cases.add(case)
        self.reused_aggregates[case] = self.aggregate_goals[case]
        self.answered_after_lease += 1
        return True

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_protocol(self, item, nextitem):
        """Without xdist, look at the plan once before a test is named as next."""
        if nextitem is None or self.run is None or self.must_run_everything():
            return
        if self.config.pluginmanager.has_plugin("dsession"):
            return
        items = item.session.items
        following = items.index(nextitem, self.named_next) + 1
        self.named_next = following - 1
        while len(items) > following and self.answered(items[following].nodeid):
            del items[following]

    def pending_question(self, case: str) -> str | None:
        if phases := self.declarations.get(case):
            return phases["call"].id
        return None

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtestloop(self, session):
        """Every collected test ends in exactly one report: run, or reused.

        Without xdist the reused ones are set aside while the others run, and are
        reported only once the service has accepted the run; if it has not, they
        run here. With xdist the scheduler does not send them; it checks the
        service before it lets the workers go, and they are reported afterwards.
        """
        distributed = self.config.pluginmanager.has_plugin("dsession")
        every = list(session.items)
        self.named_next = 0
        if not distributed and self.run is not None:
            aside = self.reused_cases | self.unimported
            session.items[:] = [i for i in every if i.nodeid not in aside]
        outcome = yield
        session.items[:] = every
        if self.run is None or outcome.excinfo is not None:
            return
        self.close_scheduler()
        if distributed:
            self._report_set_aside(self.reused_cases | self.unimported)
            return
        # Also those whose answer arrived while the others ran.
        aside = self.reused_cases | self.unimported
        left = [item for item in every if item.nodeid in aside]
        if not left or session.shouldfail or session.shouldstop:
            return
        if not self.must_run_everything():
            failed = session.testsfailed
            self._complete_while_dispatchable(
                pytest.ExitCode.TESTS_FAILED if failed else pytest.ExitCode.OK
            )
        if not self.must_run_everything():
            self._report_set_aside({item.nodeid for item in left})
            return
        self.reused_cases.clear()
        for item, following in zip(left, [*left[1:], None]):
            item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
            if session.shouldfail:
                raise session.Failed(session.shouldfail)

    def must_run_everything(self) -> bool:
        """Whether tests not yet reported as reused must be run after all."""
        return self.outage is not None or self.unaccepted

    def confirm(self) -> None:
        """Last chance to run reused tests on the workers: check the service.

        With nothing sent, the run can be completed now. Otherwise results are
        still arriving, so only the service itself can be checked.
        """
        if self.probed or self.must_run_everything():
            return
        self.probed = True
        if not self.attempts:
            self._complete_while_dispatchable(pytest.ExitCode.OK)
            return
        try:
            self.run.publisher.drain()
            self.run.api.plan(limit=1)
        except SessionError as error:
            self._lose_service(error)

    def _complete_while_dispatchable(self, exitstatus) -> None:
        self.dispatchable = True
        try:
            self._complete(self.session, exitstatus)
        finally:
            self.dispatchable = False

    def _say_unaccepted(self) -> None:
        terminal = self.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.ensure_newline()
            terminal.write_line(
                "TestTorrent: the service did not accept this run as complete; "
                "it was not published"
            )
            names = []
            with suppress(SessionError, ProtocolError):
                names = self.run.unfinished_names()
            for name in names:
                terminal.write_line("  " + name, red=True)

    def _admits_during_dispatch(self) -> bool:
        """With xdist's controller, leases are taken as tests are handed out."""
        return self.config.pluginmanager.has_plugin("dsession")

    def admit(self, cases) -> list[str]:
        """Lease these cases now and return the ones that still have to run."""
        assert self.run is not None
        if self.outage is not None:
            return list(cases)
        wanted = [case for case in cases if case in self.declarations]
        try:
            issued = self.run.reserve(
                (
                    question
                    for case in wanted
                    for question in self.declarations[case].values()
                ),
                group_size=len(PHASES),
            )
        except SessionError as error:
            self._lose_service(error)
            return list(cases)
        for case in wanted:
            attempts = {
                when: issued[node.id] for when, node in self.declarations[case].items()
            }
            answered = attempts["call"].disposition in {
                "already answered",
                "already-answered",
            }
            # A setup or cleanup the service would start has not passed.
            fixtures = [
                attempts[when].disposition == "start" for when in ("setup", "teardown")
            ]
            if answered and self.reuses and not any(fixtures):
                self.answered_at_lease += 1
                self.reused_cases.add(case)
                self.reused_aggregates[case] = self.aggregate_goals[case]
                self.spare[case] = attempts
            elif answered:
                # It runs again: this run reuses nothing, or a setup or cleanup
                # did not pass.
                self.owing.add(case)
                self.attempts[case] = attempts
            elif all(attempt.generation is not None for attempt in attempts.values()):
                self.attempts[case] = attempts
            else:
                raise ProtocolError(
                    f"native plan did not lease body, setup and cleanup for {case}"
                )
        skipped = self.reused_cases | self.unimported
        return [case for case in cases if case not in skipped]

    @pytest.hookimpl(optionalhook=True)
    def pytest_handlecrashitem(self, crashitem, report, sched):
        # A worker loss is a real execution failure. An already observed body
        # remains independent from the ensuing failure to complete its cleanup.
        if self.outage is not None or crashitem not in self.attempts:
            return
        attempts = self.attempts.pop(crashitem)
        observed = self.completed.get(crashitem, {})
        phase = (
            "teardown"
            if "call" in observed
            else ("call" if observed.get("setup") == "pass" else "setup")
        )
        attempt = attempts[phase]
        edges = dict(attempt.declaration.edges)
        dependencies = {}
        self._scope_local(edges, dependencies)
        bound = Node.create(
            "question", attempt.declaration.object["value"], edges.items()
        )
        digest = sha256(
            canonical_json({"outcome": "fail", "cause": "worker-loss"})
        ).hexdigest()
        answer = Node.create(
            "answer", {"output": "outcome", "type": "pytest-verdict", "digest": digest}
        )
        self.run.observe(
            attempt, bound, "fail", dependencies.items(), (("outcome", answer),)
        )
