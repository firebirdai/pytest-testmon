"""The eight collaborative operations of the TestTorrent HTTP API."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from testmon.graph import Node, ProtocolError, is_address
from testmon.http import Page, ResourceError, ApiSession
from testmon.read_guard import reading_input
from urllib.parse import urlencode


BATCH_SIZE = 64


# The service's published limit on the items of one batch (its body limit is 1 MiB).
MAX_ITEMS = 1000


# Three attempts per test; the service's time for a request grows with its items.
ATTEMPT_ITEMS = 384


EXCHANGE_BUDGET = 512 * 1024


EXCHANGE_OBJECTS = 1000


@dataclass(frozen=True, slots=True)
class Event:
    """One complete event from the controller's run-scoped stream."""

    id: str
    kind: str
    data: dict


class RunAPI:
    """Run-scoped HTTP routes. Identical retries preserve attempts and evidence."""

    def __init__(self, http: ApiSession, run: str):
        self.http = http
        self.run = run
        self.path = f"/v2/runs/{run}"

    def _request(self, method, suffix="", body=None, *, operation, headers=None):
        token = reading_input.set(True)
        try:
            return self.http.request(
                method,
                self.path + suffix,
                body,
                operation=operation,
                headers=headers,
            )
        finally:
            reading_input.reset(token)

    def open(self, input_root: str, goals: str, environment: str):
        return self._request(
            "PUT",
            body={"input": input_root, "goals": goals, "environment": environment},
            operation="open_run",
        )

    def plan(self, cursor: str | None = None, *, since: str | None = None, limit=1000):
        query = {"limit": limit}
        if cursor is not None:
            query["cursor"] = cursor
        if since is not None:
            query["since"] = since
        return self._request("GET", "/plan?" + urlencode(query), operation="plan")

    def reserve(self, batch: int, items: list[dict]) -> Page[dict]:
        return Page.parse(
            self._request(
                "PUT",
                f"/attempts/{batch}",
                {"items": items},
                operation="attempts",
            )
        )

    def observe(self, batch: int, items: list[dict]) -> Page[dict]:
        return Page.parse(
            self._request(
                "PUT",
                f"/observations/{batch}",
                {"items": items},
                operation="observations",
            )
        )

    def complete(self, version: str, event_cursor: str, final_batch: int, outcome: str):
        return self._request(
            "PUT",
            "/completion",
            {
                "eventCursor": event_cursor,
                "finalBatch": final_batch,
                "outcome": outcome,
            },
            headers={"If-Match": f'"{version}"'},
            operation="complete",
        )

    def cancel(self) -> None:
        self._request("DELETE", operation="cancel")

    def events(self, cursor: str):
        """Yield ordered events; the caller retains the last applied cursor across reconnects."""
        with self.http.events(self.path + "/events", cursor) as stream:
            pending = bytearray()
            lines: list[str] = []
            while chunk := stream.read1(4096, decode_content=True):
                self.http.received_bytes["events"] += len(chunk)
                pending.extend(chunk)
                while (newline := pending.find(b"\n")) >= 0:
                    try:
                        line = (
                            bytes(pending[:newline]).removesuffix(b"\r").decode("utf-8")
                        )
                    except UnicodeDecodeError as error:
                        raise ProtocolError(
                            "invalid UTF-8 in graph plan event"
                        ) from error
                    del pending[: newline + 1]
                    if line:
                        if not line.startswith(":"):
                            lines.append(line)
                    elif lines:
                        yield self._event(lines)
                        lines.clear()
                if len(pending) + sum(len(line) for line in lines) > EXCHANGE_BUDGET:
                    raise ProtocolError("event exceeds byte budget")

    @staticmethod
    def _event(lines: list[str]) -> Event:
        fields: dict[str, str] = {}
        data = []
        for line in lines:
            name, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if name == "data":
                data.append(value)
            elif name in {"event", "id"}:
                fields[name] = value
        try:
            payload = json.loads("\n".join(data))
        except (ValueError, RecursionError) as error:
            raise ProtocolError("invalid JSON in graph plan event") from error
        if (
            fields.get("event") == "error"
            and isinstance(payload, dict)
            and type(payload.get("status")) is int
        ):
            raise ResourceError(payload["status"], "events", payload)
        if (
            not fields.get("id")
            or not fields.get("event")
            or not isinstance(payload, dict)
        ):
            raise ProtocolError("invalid graph plan event")
        return Event(fields["id"], fields["event"], payload)

    def _first_objects(
        self, roots: tuple[str, ...], nodes: Iterable[Node]
    ) -> list[dict]:
        """The new objects the roots lead to, parents first; others are refused."""
        offered = {node.id: node for node in nodes}
        reached = [offered.pop(root) for root in roots if root in offered]
        for node in reached:
            reached.extend(
                offered.pop(target) for _, target in node.edges if target in offered
            )
        budget = EXCHANGE_BUDGET
        objects = []
        for node in reached:
            budget -= len(node.canonical) * 2 + 128
            if budget < 0 or len(objects) == EXCHANGE_OBJECTS:
                break
            objects.append({"id": node.id, "node": node.object})
        return objects

    def exchange(
        self,
        roots: Iterable[str],
        nodes: Mapping[str, Node],
        *,
        want: Iterable[str] = (),
        new: Iterable[Node] = (),
    ) -> dict[str, Node]:
        """Upload requested local objects or fetch referenced objects using the same run frontier."""
        roots = tuple(dict.fromkeys(roots))
        wanted = tuple(dict.fromkeys(want))
        received: dict[str, Node] = {}
        accepted: set[str] = set()
        # Objects made here are sent at once, not asked for one layer per trip.
        outgoing = self._first_objects(roots, new)
        cursor = None
        resets = 0
        while True:
            payload = {
                "roots": roots,
                "have": [],
                "want": wanted,
                "objects": outgoing,
                "limit": 1000,
            }
            if cursor is not None:
                payload["cursor"] = cursor
            try:
                reply = self._request(
                    "POST", "/exchanges", payload, operation="exchange"
                )
            except ResourceError as error:
                if error.status != 410 or cursor is None or resets == 3:
                    raise
                resets += 1
                cursor = None
                outgoing = []
                continue
            if not isinstance(reply, dict) or type(reply.get("complete")) is not bool:
                raise ProtocolError("invalid graph exchange response")
            changes = Page.parse(reply.get("changes"))
            needs = []
            for row in changes.data:
                if not isinstance(row, dict) or not is_address(
                    address := row.get("id")
                ):
                    raise ProtocolError("invalid graph exchange change")
                match row.get("type"):
                    case "accepted":
                        accepted.add(address)
                    case "need":
                        needs.append(address)
                    case "object":
                        received[address] = Node.verify(address, row.get("node"))
                    case _:
                        raise ProtocolError("unknown graph exchange change")
            if reply["complete"] and changes.next_cursor is None and not needs:
                if any(
                    address not in received and address not in nodes
                    for address in wanted
                ):
                    raise ProtocolError("complete exchange omitted a requested object")
                return received
            if needs:
                # An upload changes the frontier. It cannot continue an earlier page.
                cursor = None
                outgoing = []
                budget = EXCHANGE_BUDGET
                for address in dict.fromkeys(needs):
                    if address in accepted:
                        raise ProtocolError(
                            "service requested an already accepted graph object"
                        )
                    try:
                        node = nodes[address]
                    except KeyError as exc:
                        raise ProtocolError(
                            f"local graph is missing {address}"
                        ) from exc
                    budget -= len(node.canonical) * 2 + 128
                    if budget < 0:
                        break
                    outgoing.append({"id": address, "node": node.object})
                    if len(outgoing) == EXCHANGE_OBJECTS:
                        break
                if outgoing:
                    continue
            elif changes.next_cursor is not None:
                if changes.next_cursor == cursor:
                    raise ProtocolError("graph exchange cursor did not advance")
                # A continuation reads the identical immutable frontier.
                cursor = changes.next_cursor
                continue
            raise ProtocolError("incomplete graph exchange has no remaining frontier")


def question(rule: str, phase: str, parameters: dict, outputs: dict, edges=()) -> Node:
    return Node.create(
        "question",
        {
            "rule": rule,
            "ruleVersion": "2",
            "phase": phase,
            "parameters": parameters,
            "outputs": outputs,
        },
        edges,
    )
