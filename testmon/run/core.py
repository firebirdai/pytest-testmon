"""Controller-owned run registration, attempt reservations, and durable evidence."""

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from testmon.evidence import Attempt, Contribution, Publisher
from testmon.graph import Node, ProtocolError, paged_group
from testmon.http import ResourceError, SessionError, ApiSession
from testmon.plan import Plan, PlanManifests, PlanWatch
from testmon.revision import PinnedInputs
from testmon.run_api import ATTEMPT_ITEMS, RunAPI
from uuid import uuid4

LOG = logging.getLogger("testmon.graph_run")

# Objects asked for in one exchange; the service pages the reply.
READ_SIZE = 500


class ProofRun(PlanManifests):
    """The controller's immutable input catalog, dynamic plan, and delivery state."""

    def __init__(
        self,
        http: ApiSession,
        inputs: PinnedInputs,
        environment: str,
        discoveries: dict[str, Node],
        retry_seconds: float = 0.0,
    ):
        self.id = str(uuid4())
        self.api = RunAPI(http, self.id)
        self.inputs = inputs
        self.environment = environment
        self.catalog = inputs.catalog
        self.attempt_batch = 0
        self.completion_failure = False
        self._settled_at: tuple[str, str] | None = None
        self.omitted_aggregates: dict[str, str] = {}
        self.proven = 0
        self.discoveries = discoveries
        goals = paged_group(
            "goals",
            [
                (f"discovery:{slot}", declaration.id)
                for slot, declaration in self.discoveries.items()
            ],
        )
        self.remember((*self.discoveries.values(), *goals))
        opened = self.api.open(inputs.root.id, goals[-1].id, environment)
        if (
            not isinstance(opened, dict)
            or opened.get("run") != self.id
            or opened.get("input") != inputs.root.id
            or opened.get("state") not in {"syncing", "active"}
        ):
            raise ProtocolError("service did not register the exact TestTorrent run")
        # From here a request that is lost can lose a result, a failure included.
        http.retry_seconds = retry_seconds
        try:
            # No service holds what names this run alone: send it unasked.
            self.api.exchange(
                (inputs.root.id, goals[-1].id),
                self.catalog,
                new=self._path(inputs.root, inputs.runtime_context.id),
            )
        except (SessionError, ProtocolError):
            with suppress(SessionError):
                self.api.cancel()
            raise
        self.plan = Plan(inputs.root.id)
        self.watch = PlanWatch(
            RunAPI(http.separate_connection(3, read_timeout=30), self.id), self.plan
        )
        self.watch.api.http.retry_seconds = 0  # it reconnects by itself
        self.publisher = Publisher(
            RunAPI(http.separate_connection(15), self.id), self.catalog
        )
        LOG.info("TestTorrent run %s", self.id)

    def _path(self, node: Node, target: str) -> list[Node]:
        """The nodes from node down to the target, through groups."""
        if node.id == target:
            return [node]
        for _role, child in node.edges:
            found = self.catalog.get(child)
            if found and (child == target or found.object["kind"] == "group"):
                if below := self._path(found, target):
                    return [node, *below]
        return []

    def read_objects(self, addresses: Iterable[str]) -> dict[str, Node]:
        """The nodes at these addresses, from the service where not held."""
        return self._read_objects(addresses)

    def _read_objects(self, addresses: Iterable[str]) -> dict[str, Node]:
        remaining = tuple(dict.fromkeys(addresses))
        result = {}
        for start in range(0, len(remaining), READ_SIZE):
            batch = remaining[start : start + READ_SIZE]
            missing = []
            for address in batch:
                if address in self.catalog:
                    result[address] = self.catalog[address]
                else:
                    missing.append(address)
            if missing:
                result.update(self.api.exchange((), {}, want=missing))
        return result

    def remember(self, nodes: Iterable[Node]) -> None:
        for node in nodes:
            self.catalog[node.id] = node

    def reserve(
        self, questions: Iterable[Node], *, group_size: int = 1
    ) -> dict[str, Attempt]:
        """Keep each independently admitted execution group in a single batch."""
        ordered = tuple(questions)
        if not 1 <= group_size <= ATTEMPT_ITEMS or len(ordered) % group_size:
            raise ValueError("attempt group does not fit the batch bound")
        batch_size = ATTEMPT_ITEMS - ATTEMPT_ITEMS % group_size
        attempts = {}
        for start in range(0, len(ordered), batch_size):
            declarations = ordered[start : start + batch_size]
            ids = [str(uuid4()) for _ in declarations]
            page = self.api.reserve(
                self.attempt_batch + 1,
                [
                    {"attempt": attempt, "question": declaration.id}
                    for attempt, declaration in zip(ids, declarations, strict=True)
                ],
            )
            if page.next_cursor is not None or len(page.data) != len(declarations):
                raise ProtocolError("attempt receipt is not the complete batch")
            for identity, declaration, receipt in zip(
                ids, declarations, page.data, strict=True
            ):
                if (
                    not isinstance(receipt, dict)
                    or receipt.get("attempt") != identity
                    or receipt.get("disposition")
                    not in {
                        "start",
                        "already answered",
                        "already-answered",
                        "rediscover",
                    }
                ):
                    raise ProtocolError("invalid attempt receipt")
                generation = receipt.get("generation")
                if receipt["disposition"] == "start" and (
                    type(generation) is not int or generation < 1
                ):
                    raise ProtocolError("started attempt has no generation")
                attempts[declaration.id] = Attempt(
                    identity, declaration, generation, receipt["disposition"]
                )
            self.attempt_batch += 1
        return attempts

    def observe(
        self,
        attempt: Attempt,
        bound: Node,
        outcome: str,
        dependencies: Iterable[tuple[str, str]],
        outputs: Iterable[tuple[str, Node]] = (),
        *,
        objects: Iterable[Node] = (),
    ) -> None:
        if attempt.generation is None:
            return
        groups = paged_group("dependencies", dependencies)
        outputs = tuple(outputs)
        observation = Node.create(
            "observation",
            {
                "attempt": attempt.id,
                "generation": attempt.generation,
                "outcome": outcome,
            },
            [
                ("declaration", attempt.declaration.id),
                ("question", bound.id),
                ("dependencies", groups[-1].id),
                *((f"output:{name}", node.id) for name, node in outputs),
            ],
        )
        nodes = (
            attempt.declaration,
            bound,
            *groups,
            *(node for _, node in outputs),
            *objects,
            observation,
        )
        self.publisher.put(Contribution(bound, observation, attempt, nodes))

    def finish(
        self, outcome: str, *, inspect: Callable[[Plan], None] | None = None
    ) -> str:
        try:
            try:
                self.publisher.close()
            finally:
                self.watch.close()
            if self._settled_at is not None:
                # Nothing was leased: complete at the plan that showed it settled.
                self._log_http()
                self.api.complete(*self._settled_at, 0, outcome)
                return outcome
            LOG.info(
                "TestTorrent graph resource counts: pinned=%d initialFileReads=%d gitObjectReads=%d peakBatchObjects=%d",
                len(self.catalog),
                self.inputs.file_reads,
                self.inputs.object_reads,
                self.publisher.peak_payload_objects,
            )
            self._log_http()
            LOG.info(
                "TestTorrent plan reconciliations: %s", dict(self.watch.reconciliations)
            )
            refused = None
            for _ in range(4):
                try:
                    self.plan.refresh(self.api, incremental=True)
                except ResourceError as error:
                    if error.status != 410:
                        raise
                    self.plan.refresh(self.api)
                if any(
                    fragment["state"] == "failed"
                    for fragment in self.plan.fragments.values()
                ):
                    self.completion_failure = True
                    outcome = "fail"
                if outcome == "pass" and inspect is not None:
                    inspect(self.plan)
                position = self.plan.position
                assert position is not None
                try:
                    self.api.complete(
                        position.version,
                        position.event_cursor,
                        self.publisher.position,
                        outcome,
                    )
                    return outcome
                except ResourceError as error:
                    # The plan moved (412) or shows work again (409): read it anew.
                    if error.status not in (409, 412):
                        raise
                    refused = error
            raise refused
        finally:
            self.api.http.close()

    def complete_if_settled(self) -> bool:
        """Complete the run unread if the plan summary shows nothing left to do."""
        reply = self.api.plan(limit=1)
        summary = reply.get("summary") if isinstance(reply, dict) else None
        if not isinstance(summary, dict) or not all(
            isinstance(reply.get(key), str) for key in ("version", "eventCursor")
        ):
            raise ProtocolError("invalid or unpinned execution plan")
        unresolved = ("discover", "blocked", "runnable", "failed")
        if any(summary.get(state) != 0 for state in unresolved) or not summary.get(
            "satisfied"
        ):
            return False
        self._log_http()
        try:
            self.api.complete(reply["version"], reply["eventCursor"], 0, "pass")
        except ResourceError as error:
            if error.status not in (409, 412):
                raise
            return False
        return True

    def settled(self, pruned: Mapping[str, object]) -> bool:
        """Whether nothing is left below the goals, so this plan can complete them."""
        position = self.plan.position
        if (
            position is None
            or pruned.keys() != self.discoveries.keys()
            or any(f["state"] != "satisfied" for f in self.plan.fragments.values())
        ):
            return False
        self._settled_at = (position.version, position.event_cursor)
        return True

    def abandon(self, error: Exception) -> None:
        """Stop sending: results not yet accepted are dropped. Safe from any thread."""
        self.publisher.error = error
        self.api.http.retry_seconds = 0  # the cancel that follows does not wait
        self.watch.stop.set()

    def close(self) -> None:
        """Release an abandoned run without asking anything more of the service."""
        with suppress(SessionError, ProtocolError):
            self.publisher.close()
        self.watch.close()
        self.api.http.close()

    def _log_http(self) -> None:
        connections = (self.api.http, self.publisher.api.http, self.watch.api.http)
        totals = {
            name: dict(
                sum(
                    (getattr(connection, name) for connection in connections),
                    Counter(),
                )
            )
            for name in ("counts", "sent_bytes", "received_bytes", "retries")
        }
        LOG.info("TestTorrent graph HTTP totals before completion: %s", totals)

    def cancel(self) -> None:
        try:
            try:
                self.publisher.close()
            finally:
                self.watch.close()
                self.api.cancel()
        finally:
            self.api.http.close()
