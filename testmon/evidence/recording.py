import pytest
from copy import copy
from dataclasses import dataclass
from testmon.consumption import (
    FILE_INPUT_PREFIX,
    JSON_PROPERTY_PREFIX,
    OPAQUE,
    record_input,
)
from testmon.evidence.reports import PHASES, PhaseReport
from testmon.graph import (
    FAILED,
    INCONCLUSIVE,
    PASSED,
    SKIPPED,
    XFAILED,
    XPASSED,
    Node,
    ProtocolError,
    paged_group,
)
from testmon.http import SessionError
from testmon.revision import PACKAGE_RECORD_PREFIX


def _verdict(reports: tuple[PhaseReport, ...], missing: bool) -> tuple[str, Node]:
    """What a phase answers: pytest's verdict, if the phase established one."""
    if any(report.outcome == "failed" for report in reports):
        return "fail", FAILED
    # Nothing observed is not the same as nothing consumed: never a pass.
    if missing or not all(report.observed for report in reports):
        return "inconclusive", INCONCLUSIVE
    skipped = any(report.outcome == "skipped" for report in reports)
    if any(report.expected_failure for report in reports):
        return "pass", XFAILED if skipped else XPASSED
    return "pass", SKIPPED if skipped else PASSED


@dataclass(frozen=True, slots=True)
class SharedSetup:
    """One fixture instance's consumed inputs, resolved once."""

    pages: tuple[Node, ...]
    witnesses: dict[str, str]
    objects: tuple[Node, ...]
    bindings: tuple[str, ...]
    unresolved: bool


class EvidenceRecording:
    """Turn phase reports into published observations."""

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logreport(self, report):
        if getattr(report, "testmon_reused", False):
            return
        case = report.nodeid
        if self.must_run_everything():
            # It ran after all, so it must not be reported as reused too.
            self.reused_cases.discard(case)
            self.reused_aggregates.pop(case, None)
            self.unimported.discard(case)
            path = case.partition("::")[0]
            if path in self.unread:
                self.unimported.discard(f"{path}::{path}")
        if self.completed_run:
            return
        if case in self.unleased:
            # A copy: the report's payloads are released once its hooks return.
            self.held[case].append(copy(report))
            return
        if self.outage is not None:
            return
        try:
            self._observe_report(case, report)
        except SessionError as error:
            self._lose_service(error)

    def _observe_report(self, case, report) -> None:
        if case in self.reused_cases:
            self.error = ProtocolError(
                f"pytest dispatched an already satisfied case: {case}"
            )
            return
        closed = getattr(report, "testmon_closed_fixtures", ())
        shared = case in self.attempts
        # A test that shares nothing can still close a fixture that others owe.
        if report.when not in PHASES or not (shared or closed):
            return
        phase = PhaseReport.capture(report)
        affected = set()
        if shared:
            affected.add(case)
            if report.when != "teardown":
                self._record(case, report.when, phase)
                # A setup that skips or fails is the verdict on the body too.
                if report.when == "setup" and phase.outcome != "passed":
                    self._record(case, "call", phase)
            else:
                self.cleanups[case] = phase
            for fixture in getattr(report, "testmon_required_fixtures", ()):
                self.required[case].add(fixture)
                self.users[fixture].add(case)
        for fixture in closed:
            self.finalized[fixture] = phase
            affected.update(self.users.get(fixture, ()))
        for item in affected:
            self._finish_cleanup(item)

    def _finish_cleanup(self, case, *, final=False):
        if case not in self.cleanups:
            return
        fixtures = self.required[case]
        if not final and not fixtures.issubset(self.finalized):
            return
        local = self.cleanups.pop(case)
        required = [
            self.finalized[fixture]
            for fixture in sorted(fixtures)
            if fixture in self.finalized
        ]
        self._record(
            case,
            "teardown",
            local,
            required,
            missing=not fixtures.issubset(self.finalized),
        )
        self.attempts.pop(case)
        for fixture in self.required.pop(case):
            self.users[fixture].discard(case)
            if not self.users[fixture]:
                self.users.pop(fixture)
                self.finalized.pop(fixture, None)

    def _record(self, case, when, primary: PhaseReport, required=(), *, missing=False):
        assert self.run is not None
        attempt = self.attempts[case][when]
        reports = (primary, *required)
        self.reported_phases[PHASES[when]] += 1
        actual = {}
        for report in reports:
            self.ambient_causes.update((PHASES[when], cause) for cause in report.causes)
            for slot, identity in report.reads.items():
                if actual.setdefault(slot, identity) != identity:
                    actual[slot] = None
        edges = dict(attempt.declaration.edges)
        dependencies = dict(self.declared_witnesses.get(case, {}))
        observed_objects = []
        reads: dict[str, str] = {}
        code: dict[str, str] = {}
        unresolved = False
        if when == "call":
            for path, (fallback, entered) in primary.entered.items():
                index = self.python.get(path)
                if index is None or any(
                    token not in index.entered and token not in index.enclosing
                    for token in entered
                ):
                    unresolved = True
                    self._unresolved("body", "python-code", None)
                    record_input(actual, FILE_INPUT_PREFIX + path, fallback)
                    continue
                if any(token in index.enclosing for token in entered):
                    record_input(actual, FILE_INPUT_PREFIX + path, fallback)
                    continue
                self._add_observed(index.definitions, code, observed_objects)
                for token in entered:
                    self._add_observed(index.entered[token], code, observed_objects)
        for slot, observed in actual.items():
            binding, witness = self.run.inputs.resolve(slot, observed)
            if binding is None:
                unresolved = True
                self._unresolved(PHASES[when], slot, observed)
                continue
            observed_objects.append(binding)
            self.observed_bindings[PHASES[when]].add(binding.id)
            reads[f"read:{slot}"] = binding.id
            if witness is not None:
                dependencies[f"source:{slot}"] = witness.id
        self._share("reads", reads, edges, dependencies, observed_objects)
        self._share("code", code, edges, dependencies, observed_objects)
        for consumed in (setup for report in reports for setup in report.shared):
            group = self._shared_setup(consumed)
            unresolved |= group.unresolved
            if group.pages:
                address = group.pages[-1].id
                edges[f"fixture:{address}"] = dependencies[f"fixture:{address}"] = (
                    address
                )
            dependencies.update(group.witnesses)
            observed_objects.extend(group.objects)
            self.observed_bindings[PHASES[when]].update(group.bindings)
        outcome, answer = _verdict(reports, missing)
        self.completed[case][when] = outcome
        # What decided a conditional skip is not recorded: answer this run only.
        undeclared = answer in (SKIPPED, XFAILED) and not all(
            report.declared for report in reports if report.outcome == "skipped"
        )
        if unresolved or undeclared:
            self._scope_local(edges, dependencies)
        bound = Node.create(
            "question", attempt.declaration.object["value"], edges.items()
        )
        self.run.observe(
            attempt,
            bound,
            outcome,
            dependencies.items(),
            (("outcome", answer),),
            objects=observed_objects,
        )

    def _shared_setup(self, consumed: dict[str, str | None]) -> SharedSetup:
        """One group per fixture instance: each user names it, none lists its files."""
        key = tuple(sorted(consumed.items(), key=lambda item: item[0]))
        if found := self.shared_setups.get(key):
            return found
        reads, witnesses, bindings, unresolved = {}, {}, [], False
        for slot, observed in key:
            binding, witness = self.run.inputs.resolve(slot, observed)
            if binding is None:
                unresolved = True
                self._unresolved("setup", slot, observed)
                continue
            bindings.append(binding)
            reads[f"read:{slot}"] = binding.id
            if witness is not None:
                witnesses[f"source:{slot}"] = witness.id
        pages = paged_group("dependencies", reads.items()) if reads else ()
        found = self.shared_setups[key] = SharedSetup(
            pages,
            witnesses,
            (*pages, *bindings),
            tuple(node.id for node in bindings),
            unresolved,
        )
        return found

    def _add_observed(self, node, members, objects):
        members[f"code:{node.object['value']['slot']}"] = node.id
        objects.append(node)
        self.observed_bindings["body"].add(node.id)

    def _file_inputs(self, inputs, objects) -> list[tuple[str, str]]:
        """Name once what every phase of every test in a file declares.

        The run-local scope stays direct: it is read off the question itself.
        """
        common = [edge for edge in inputs if not edge[0].startswith("scope:")]
        pages = paged_group("dependencies", common)
        objects.extend(pages)
        self.run.remember(pages)
        local = [edge for edge in inputs if edge[0].startswith("scope:")]
        return [("inputs", pages[-1].id), *local]

    def _scope_local(self, edges: dict[str, str], dependencies: dict[str, str]) -> None:
        assert self.run is not None and self.run.inputs.runtime_context is not None
        edges["scope:runtime"] = self.run.inputs.runtime_context.id
        dependencies["scope:runtime"] = self.run.inputs.runtime_context.id

    def _unresolved(self, phase: str, slot: str, observed: str | None) -> None:
        if slot == OPAQUE:
            category = "ambient"
        elif slot.startswith(PACKAGE_RECORD_PREFIX):
            category = "package"
        elif slot.startswith(JSON_PROPERTY_PREFIX):
            category = "projected-file"
        elif slot.startswith(FILE_INPUT_PREFIX):
            category = (
                "installed-file"
                if "/site-packages/" in slot or ".venv/" in slot
                else "checkout-file"
            )
        else:
            category = "other:" + slot.split(":", 1)[0]
        self.unresolved[
            phase, category, "missing" if observed is None else "unmatched"
        ] += 1
