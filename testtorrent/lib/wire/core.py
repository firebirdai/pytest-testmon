"""One run's requests. A lost reply is handled by sending the same bytes again."""

import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import TYPE_CHECKING
from uuid import uuid4

from testtorrent.lib.graph import Node

if TYPE_CHECKING:
    from testtorrent.lib.wire._generated.models import (
        CompletionRequest,
        ExchangeRequest,
        Item1,
        RunRequest,
    )

LIMIT = 500
PAGE = 1000  # the most changes or items the server takes or gives at once


class Unavailable(Exception):
    """The server did not answer before the deadline: carry on without sharing."""


class Refused(Exception):
    """The server answered with a problem document (RFC 9457)."""

    def __init__(self, status: int, problem: str):
        super().__init__(f"HTTP {status}: {problem}")
        self.status = status


class Run:
    def __init__(self, url: str, key: str, deadline: float = 30.0):
        self.id = str(uuid4())
        self.base = f"{url.rstrip('/')}/v2/runs/{self.id}"
        self.key = key
        self.deadline = deadline
        self.batches = {"attempts": 0, "observations": 0}

    def request(self, method: str, path: str, body=None, timeout=30.0, headers=()):
        data = None if body is None else json.dumps(body).encode()
        try:
            request = Request(self.base + path, data=data, method=method)
        except ValueError as error:
            raise Unavailable(str(error)) from error
        request.add_header("X-API-Key", self.key)
        request.add_header("Content-Type", "application/json")
        for name, value in headers:
            request.add_header(name, value)
        until, wait = time.monotonic() + self.deadline, 0.05
        while True:
            try:
                with urlopen(request, timeout=timeout) as reply:
                    raw = reply.read()
                    return json.loads(raw) if raw else None
            except HTTPError as error:
                if error.code not in (429, 502, 503, 504):
                    raise Refused(error.code, error.read().decode()[:300]) from error
                last = error
            except (URLError, OSError) as error:
                last = error
            if time.monotonic() >= until:
                raise Unavailable(str(last)) from last
            time.sleep(wait)
            wait = min(wait * 2, 2.0)

    def open(
        self, root: str, goals: str, environment: str, nodes: dict[str, Node]
    ) -> None:
        body: "RunRequest" = {
            "input": root,
            "goals": goals,
            "environment": environment,
        }
        self.request("PUT", "", body)
        self.send([root, goals], nodes)

    def cancel(self) -> None:
        self.request("DELETE", "")

    def exchange(self, roots, want=(), objects=(), cursor=None):
        """One page of an exchange: the server's default page holds fifty changes."""
        body: "ExchangeRequest" = {
            "roots": roots,
            "have": [],
            "want": list(want),
            "objects": list(objects),
            "limit": PAGE,
        }
        if cursor:
            body["cursor"] = cursor
        return self.request("POST", "/exchanges", body)

    def lacked(self, roots: list[str]) -> list[str]:
        """Every node the server lacks under ``roots``, through every page."""
        need, cursor = [], None
        while True:
            reply = self.exchange(roots, cursor=cursor)
            need += [c["id"] for c in reply["changes"]["data"] if c["type"] == "need"]
            cursor = reply["changes"]["meta"]["nextCursor"]
            if not cursor:
                if not need and not reply["complete"]:
                    raise Refused(422, "the server names nothing it lacks")
                return need

    def send(self, roots: list[str], nodes: dict[str, Node]) -> None:
        """Offer these names and send only what the server says it lacks."""
        sent: set[str] = set()
        while pending := dict.fromkeys(self.lacked(roots)):
            while pending:
                # One reply page holds each object's receipt and each child it lacks.
                batch, room = [], PAGE
                for name in pending:
                    if name not in nodes:
                        raise Refused(422, f"the server lacks {name}")
                    room -= 1 + len(nodes[name].edges)
                    if batch and room < 0:
                        break
                    batch.append(name)
                for name in batch:
                    del pending[name]
                sent.update(batch)
                # Without the roots the server looks no further than these objects.
                reply = self.exchange([], objects=[nodes[n].wire() for n in batch])
                pending |= dict.fromkeys(
                    change["id"]
                    for change in reply["changes"]["data"]
                    if change["type"] == "need" and change["id"] not in sent
                )

    def ask(self, root: str, names: list[str]) -> dict[str, Node]:
        found: dict[str, Node] = {}
        names = list(dict.fromkeys(names))
        for start in range(0, len(names), LIMIT):
            reply = self.exchange([root], want=names[start : start + LIMIT])
            for change in reply["changes"]["data"]:
                if change["type"] == "object":
                    node = change["node"]
                    edges = [(e["role"], e["target"]) for e in node["edges"]]
                    found[change["id"]] = Node.of(node["kind"], node["value"], edges)
        return found

    def plan(self) -> tuple[dict[str, dict], str]:
        """Every fragment of the plan, and the cursor its events follow from."""
        fragments, cursor = {}, ""
        while True:
            query = f"/plan?limit={LIMIT}" + (f"&cursor={cursor}" if cursor else "")
            reply = self.request("GET", query)
            for change in reply["changes"]["data"]:
                if change["type"] == "upsert":
                    fragments[change["question"]] = change["fragment"]
            cursor = reply["changes"]["meta"]["nextCursor"]
            if not cursor:
                return fragments, reply["eventCursor"]

    def stream(self, after: str):
        """Each event as it arrives, as its fields, until the server ends it."""
        request = Request(f"{self.base}/events?after={after}")
        request.add_header("X-API-Key", self.key)
        try:
            with urlopen(request, timeout=60) as reply:
                fields = {}
                for line in reply:
                    name, colon, value = line.decode().rstrip("\r\n").partition(": ")
                    if colon:
                        fields[name] = value
                    elif not name and fields:
                        yield fields
                        fields = {}
        except (URLError, OSError) as error:
            raise Unavailable(str(error)) from error

    def follow(self, after: str) -> str:
        """What the stream holds now; it stays open, so read until it goes quiet."""
        request = Request(f"{self.base}/events?after={after}")
        request.add_header("X-API-Key", self.key)
        received = b""
        try:
            with urlopen(request, timeout=0.2) as reply:
                while chunk := reply.read1(65536):
                    received += chunk
        except TimeoutError:
            pass
        except (URLError, OSError) as error:
            raise Unavailable(str(error)) from error
        return received.decode(errors="replace")

    def numbered(self, what: str, items: list[dict]) -> list[dict]:
        number = self.batches[what] + 1
        reply = self.request("PUT", f"/{what}/{number}", {"items": items})
        self.batches[what] = number
        return reply["data"]

    def start(self, questions: list[str]) -> dict[str, dict]:
        items = [{"attempt": str(uuid4()), "question": q} for q in questions]
        receipts = []
        for first in range(0, len(items), LIMIT):
            receipts += self.numbered("attempts", items[first : first + LIMIT])
        return {item["question"]: r for item, r in zip(items, receipts)}

    def close(self, outcome: str) -> None:
        """Close the run over the plan version it has seen, again if that moved."""
        for attempt in range(3):
            plan = self.request("GET", "/plan?limit=1")
            body: "CompletionRequest" = {
                "eventCursor": plan["eventCursor"],
                "finalBatch": self.batches["observations"],
                "outcome": outcome,
            }
            match = [("If-Match", f'"{plan["version"]}"')]
            try:
                self.request("PUT", "/completion", body, headers=match)
                return
            except Refused as error:
                if error.args[0] != 412 or attempt == 2:
                    raise

    def report(self, evidence: list[tuple[Node, str]], nodes: dict[str, Node]) -> None:
        """Upload observations and everything they name, then record them."""
        self.send([node.id for node, _ in evidence], nodes)
        items: list["Item1"] = [
            {
                "attempt": node.value["attempt"],
                "generation": node.value["generation"],
                "question": question,
                "evidence": node.id,
            }
            for node, question in evidence
        ]
        for first in range(0, len(items), LIMIT):
            self.numbered("observations", items[first : first + LIMIT])
