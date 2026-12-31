import json
import logging
from collections import ChainMap
from dataclasses import dataclass
from queue import Empty, Queue
from testmon.graph import Node, ProtocolError
from testmon.http import ResourceError
from testmon.run_api import BATCH_SIZE, EXCHANGE_BUDGET, MAX_ITEMS, RunAPI
from threading import Thread
from time import monotonic

LOG = logging.getLogger("testmon.graph_run")


@dataclass(frozen=True, slots=True)
class Attempt:
    id: str
    declaration: Node
    generation: int | None
    disposition: str


@dataclass(frozen=True, slots=True)
class Contribution:
    question: Node
    evidence: Node
    attempt: Attempt
    nodes: tuple[Node, ...]


# A batch waits this long to fill, unless the controller drains or closes.
LINGER_SECONDS = 1.0
FLUSH = "flush"


# Bounds memory, and is deep enough that a slow service rarely stalls dispatch.
QUEUE_CAPACITY = 1024 * BATCH_SIZE


def _new_bytes(item: Contribution, held: set[str]) -> int:
    """What this contribution adds to the upload of its batch."""
    size = 0
    for node in item.nodes:
        if node.id not in held:
            held.add(node.id)
            size += len(node.canonical)
    return size


class Publisher:
    """Batch completed observations without blocking an unrelated finalizer."""

    def __init__(self, api: RunAPI, catalog: dict[str, Node]):
        self.api = api
        self.catalog = catalog
        self.queue: Queue[Contribution | str | None] = Queue(maxsize=QUEUE_CAPACITY)
        self.position = 0
        self.peak_payload_objects = 0
        self.pushed: set[str] = set()
        self.error: Exception | None = None
        self.thread = Thread(target=self._run, name="testmon-observations", daemon=True)
        self.thread.start()

    def put(self, contribution: Contribution) -> None:
        if self.error is not None:
            raise self.error
        self.queue.put(contribution)

    def drain(self) -> None:
        self.queue.put(FLUSH)
        self.queue.join()
        if self.error is not None:
            raise self.error

    def _run(self) -> None:
        while True:
            first = self.queue.get()
            if first is None:
                self.queue.task_done()
                return
            if first == FLUSH:
                self.queue.task_done()
                continue
            batch = [first]
            held: set[str] = set()
            size = _new_bytes(first, held)
            ended = False
            closed = False
            deadline = monotonic() + LINGER_SECONDS
            while len(batch) < MAX_ITEMS and size < EXCHANGE_BUDGET and not ended:
                try:
                    next_item = self.queue.get(timeout=max(0.0, deadline - monotonic()))
                except Empty:
                    break
                if next_item is None or next_item == FLUSH:
                    ended = True
                    closed = next_item is None
                else:
                    batch.append(next_item)
                    size += _new_bytes(next_item, held)
            try:
                if self.error is None:
                    self._settle(batch)
            except Exception as exc:
                self.error = exc
                LOG.error(
                    "Could not acknowledge TestTorrent observation batch: %s", exc
                )
            finally:
                for _ in range(len(batch) + ended):
                    self.queue.task_done()
            if closed:
                return

    def _settle(self, batch: list[Contribution]) -> None:
        active = {node.id: node for item in batch for node in item.nodes}
        self.peak_payload_objects = max(self.peak_payload_objects, len(active))
        self.api.exchange(
            (item.evidence.id for item in batch),
            ChainMap(active, self.catalog),
            new=[
                node
                for key, node in active.items()
                if key not in self.catalog and key not in self.pushed
            ],
        )
        self.pushed.update(active)  # A later batch is asked for any left out.
        offset = self.position + 1
        try:
            page = self.api.observe(
                offset,
                [
                    {
                        "attempt": item.attempt.id,
                        "generation": item.attempt.generation,
                        "question": item.question.id,
                        "evidence": item.evidence.id,
                    }
                    for item in batch
                ],
            )
        except ResourceError as error:
            # The service names no item: name every one it was sent.
            for item in batch:
                value = item.question.object["value"]
                parameters = value["parameters"]
                if name := parameters.get("case") or parameters.get("path"):
                    error.rejected.add(f"{name} ({value['phase']})")
            raise
        if page.next_cursor is not None or len(page.data) != len(batch):
            raise ProtocolError("observation receipt is not the complete batch")
        for receipt, item in zip(page.data, batch, strict=True):
            if (
                not isinstance(receipt, dict)
                or receipt.get("attempt") != item.attempt.id
                or receipt.get("disposition")
                not in {"applied", "superseded", "rediscover"}
            ):
                raise ProtocolError(
                    "observation was not acknowledged for its submitted attempt"
                )
            LOG.debug(
                "TestTorrent observed %s %s", item.question.id, receipt["disposition"]
            )
            declaration = item.question.object["value"]
            LOG.debug(
                "TestTorrent observation receipt %s",
                json.dumps(
                    {
                        "case": declaration["parameters"].get("case"),
                        "phase": declaration["phase"],
                        "question": item.question.id,
                        "outcome": item.evidence.object["value"]["outcome"],
                        "disposition": receipt["disposition"],
                    },
                    separators=(",", ":"),
                ),
            )
        self.position = offset

    def close(self) -> None:
        self.queue.put(None)
        self.thread.join()
        self.api.http.close()
        if self.error is not None:
            raise self.error
