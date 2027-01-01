"""Start a question, then send its observation; never fail a test run over it."""

from hashlib import sha256

from testtorrent.lib.graph import Node, canonical
from testtorrent.lib.wire import Refused, Server, Unavailable


class Publisher:
    def __init__(self, server: Server, warn):
        self.server = server
        self.warn = warn
        self.shared = True
        self.holding: list[Node] = []

    def guard(self, call, *args, default=None):
        """Make a request; a server that is gone or refuses costs sharing only."""
        if not self.shared:
            return default
        try:
            return call(*args)
        except Unavailable as error:
            self.shared = False
            self.warn(f"TestTorrent: results were not shared ({error})")
        except Refused as error:
            self.warn(f"TestTorrent: a result was not shared ({error})")
        return default

    def start(self, declared: list[Node]) -> dict[str, dict]:
        """Lease these questions, by id; empty when nothing will be shared."""
        ids = [node.id for node in declared]
        return self.guard(self.server.start, ids, default={}) if ids else {}

    def finish(self, declared: Node, start, reads: Node, outputs, outcome, nodes):
        """Send one answer and keep nothing about it."""
        if start is None or start.get("disposition") == "rediscover":
            return
        asked = Node.of("question", declared.value, [("reads", reads.id)])
        evidence = observation(declared, asked, reads, outputs, outcome, start)
        self.holding.append(evidence)
        known = {n.id: n for n in (declared, asked, reads, evidence, *outputs.values())}
        self.guard(self.server.report, [(evidence, asked.id)], nodes | known)
        self.holding.remove(evidence)


def observation(declared, asked, reads, outputs, outcome, start) -> Node:
    """The observation that binds ``declared`` to what answering it read."""
    value = {
        "attempt": start["attempt"],
        "generation": start["generation"],
        "outcome": outcome,
    }
    edges = [
        ("declaration", declared.id),
        ("question", asked.id),
        ("dependencies", reads.id),
        *((f"output:{name}", node.id) for name, node in outputs.items()),
    ]
    return Node.of("observation", value, edges)


def answer(name: str, kind: str, value, edges=()) -> Node:
    """An output: its type and the digest of what it is."""
    digest = value if kind == "question-group" else sha256(canonical(value)).hexdigest()
    return Node.of("answer", {"output": name, "type": kind, "digest": digest}, edges)
