"""The calls that ensure facts: open a run, walk the project, send only what the server lacks."""

import json
import subprocess
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Protocol, TypeVar
from uuid import UUID, uuid4

import httpx

from testtorrent.types import Fact, HeldNew, Opened
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.api.collaboration import exchange_graph, open_run
from testtorrent.wire.models import (
    CollaborationProblem,
    ExchangeReceipt,
    ExchangeRequest,
    GraphObject,
    RunReceipt,
    RunReceiptState,
    RunRequest,
)
from testtorrent.wire.types import UNSET, Response

IDS = 1000
BYTES = 900_000


class Walk(Protocol):
    """The native reading of a project; texts are one value per line."""

    def root(self) -> str: ...
    def goals(self) -> str: ...
    def children(self, need: str) -> str: ...
    def facts(self, need: str) -> str: ...


class Refused(Exception):
    """A refusal by the server, printed with its type and detail."""

    def __init__(self, kind: str, status: int, detail: str) -> None:
        super().__init__(f"{kind} ({status}): {detail}")
        self.kind = kind
        self.status = status
        self.detail = detail


def connect(url: str, key: str) -> AuthenticatedClient:
    """One HTTP client per process; every request carries the project key."""
    return AuthenticatedClient(
        base_url=url, token=key, prefix="", auth_header_name="X-API-Key", timeout=httpx.Timeout(60)
    )


R = TypeVar("R")


def accepted(call: Callable[[], Response[R | CollaborationProblem]]) -> R:
    """The reply, or `Refused`; every call is safe to send again, so a closed connection is retried once."""
    try:
        response = call()
    except httpx.RemoteProtocolError:
        response = call()
    parsed = response.parsed
    if isinstance(parsed, CollaborationProblem):
        raise Refused(parsed.type_, response.status_code, parsed.detail)
    if parsed is None:
        raise Refused("unknown", response.status_code, response.content.decode(errors="replace"))
    return parsed


def open_as(
    client: AuthenticatedClient,
    run: str,
    root: str,
    goals: str,
    environment: str,
    keep: str,
) -> RunReceipt:
    """Open `run` for these ids; `keep` is the branch and no `base` is named."""
    body = RunRequest(input_=root, goals=goals, environment=environment, keep=keep or UNSET)
    return accepted(lambda: open_run.sync_detailed(UUID(run), client=client, body=body))


def exchange(
    client: AuthenticatedClient,
    run: str,
    *,
    ids: Sequence[str] = (),
    objects: Sequence[Fact] = (),
    want: Sequence[str] = (),
) -> ExchangeReceipt:
    body = ExchangeRequest(
        ids=list(ids) or UNSET,
        objects=[GraphObject.from_dict({"id": f.id, "node": f.node}) for f in objects] or UNSET,
        want=list(want) or UNSET,
    )
    return accepted(lambda: exchange_graph.sync_detailed(UUID(run), client=client, body=body))


def _chunks(ids: Sequence[str]) -> Iterator[Sequence[str]]:
    for start in range(0, len(ids), IDS):
        yield ids[start : start + IDS]


def _missing(client: AuthenticatedClient, run: str, ids: Sequence[str]) -> list[str]:
    return [i for chunk in _chunks(ids) for i in exchange(client, run, ids=chunk).need]


def _send(client: AuthenticatedClient, run: str, facts: Iterator[Fact]) -> int:
    """Send facts in order within the request limits; returns how many the server added."""
    batch: list[Fact] = []
    size = new = 0

    def flush() -> int:
        receipt = exchange(client, run, objects=batch)
        if receipt.need:
            raise Refused("not accepted", 200, f"{len(receipt.need)} facts sent came back as missing")
        return receipt.new

    for fact in facts:
        length = len(json.dumps(fact.node).encode()) + 100
        if batch and (len(batch) == IDS or size + length > BYTES):
            new += flush()
            batch, size = [], 0
        batch.append(fact)
        size += length
    if batch:
        new += flush()
    return new


def ensure(client: AuthenticatedClient, run: str, facts: Sequence[Fact]) -> HeldNew:
    """These facts, given children first, are held; only the missing ones travel."""
    unique = {fact.id: fact for fact in facts}
    if not unique:
        return HeldNew(0, 0)
    need = set(_missing(client, run, list(unique)))
    new = _send(client, run, (f for f in unique.values() if f.id in need))
    return HeldNew(len(unique) - new, new)


def _count(walk: Walk) -> int:
    """How many facts the root and the goals are, from the walk alone."""
    seen = {walk.root(), walk.goals()}
    asked = list(seen)
    while asked:
        children = walk.children("\n".join(asked)).split()
        asked = [c for c in dict.fromkeys(children) if c not in seen]
        seen.update(asked)
    return len(seen)


def _walk(client: AuthenticatedClient, run: str, walk: Walk) -> int:
    """Ask level by level under missing ids, send children first; returns how many were new."""
    asked = list(dict.fromkeys([walk.root(), walk.goals()]))
    seen = set(asked)
    missing: list[str] = []
    while asked and (need := _missing(client, run, asked)):
        missing += need
        children = (c for part in _chunks(need) for c in walk.children("\n".join(part)).split())
        asked = [c for c in dict.fromkeys(children) if c not in seen]
        seen.update(asked)

    lines = walk.facts("\n".join(missing)).splitlines() if missing else []
    return _send(client, run, (Fact(f["id"], f["node"]) for f in map(json.loads, lines)))


def ignored(directory: Path) -> str:
    """The paths version control ignores, one per line."""
    command = ["git", "-C", str(directory), "ls-files", "--others", "--ignored"]
    command += ["--exclude-standard", "--directory"]
    listed = subprocess.run(command, capture_output=True, text=True, check=False)
    return "\n".join(path.rstrip("/") for path in listed.stdout.splitlines())


def ensure_root(
    client: AuthenticatedClient,
    directory: Path,
    environment: str,
    *,
    test_files: Sequence[str],
    keep: str,
    project: Callable[[str, str, str], Walk],
) -> Opened:
    """The ensure step: open its own run, send what that run lacks; `project` is `_native.Project`."""
    walk = project(str(directory), "\n".join(test_files), ignored(directory))
    run, root, goals = str(uuid4()), walk.root(), walk.goals()
    receipt = open_as(client, run, root, goals, environment, keep)
    new = 0
    if receipt.state != RunReceiptState.ACTIVE:
        new = _walk(client, run, walk)
        receipt = open_as(client, run, root, goals, environment, keep)
    return Opened(
        run=run,
        root=root,
        goals=goals,
        digest_key=receipt.digest_key or "",
        event_cursor=receipt.event_cursor or "",
        held=_count(walk) - new,
        new=new,
    )
