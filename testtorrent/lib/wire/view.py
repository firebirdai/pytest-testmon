"""What the plan says about declarations whose answer lists further ones."""

import json
import threading
import time

from testtorrent.lib.graph import Node, canonical
from testtorrent.lib.wire.core import Refused, Unavailable
from testtorrent.lib.wire.protocol import Server


class View:
    def __init__(self, server: Server, root: str, tops: dict[str, Node], child):
        self.server, self.root, self.tops, self.child = server, root, tops, child
        self.listed: dict[str, dict[str, Node]] = {}
        self.fragments: dict = {}
        self.cursor = ""

    def declared(self) -> dict[str, Node]:
        every = {node.id: node for node in self.tops.values()}
        for children in list(self.listed.values()):
            every |= {node.id: node for node in children.values()}
        return every

    def resolve(self) -> None:
        """The plan fragment of each declaration, by declaration id.

        The plan lists a declaration under the id of the question last bound to
        it; that node has the declaration's value.
        """
        declared = self.declared()
        fragments, self.cursor = self.server.plan()
        known = {canonical(node.value): ident for ident, node in declared.items()}
        unknown = [ident for ident in fragments if ident not in declared]
        self.fragments = {i: f for i, f in fragments.items() if i in declared}
        for ident, node in self.server.ask(self.root, unknown).items():
            if (owner := known.get(canonical(node.value))) is not None:
                self.fragments[owner] = fragments[ident]

    def members(self, under: str) -> list[tuple[str, str]]:
        """The members of a stored group, through its pages."""
        members, pending = [], [under]
        while pending:
            nodes = self.server.ask(self.root, pending)
            pending = []
            for node in nodes.values():
                for role, target in node.edges:
                    if role.startswith("page:"):
                        pending.append(target)
                    else:
                        members.append((role, target))
        return members

    def refresh(self) -> None:
        self.resolve()
        answers = {
            name: fragment["answer"]
            for name, top in self.tops.items()
            if name not in self.listed
            and (fragment := self.fragments.get(top.id, {})).get("state") == "satisfied"
            and "answer" in fragment
        }
        if not answers:
            return
        nodes = self.server.ask(self.root, list(answers.values()))
        for name, ident in answers.items():
            members = self.members(nodes[ident].value["digest"])
            self.listed[name] = {role: self.child(name, role) for role, _ in members}
        self.resolve()

    def listen(self) -> None:
        """Apply the run's events as they arrive, so a lookup asks nobody."""
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        after = self.cursor
        while True:
            try:
                for event in self.server.stream(after):
                    after = event.get("id", after)
                    if event.get("event") == "terminal":
                        return
                    if event.get("event") == "plan":
                        self.apply(json.loads(event["data"])["changes"]["data"])
            except Refused:
                return  # the run is over
            except Unavailable:
                pass
            time.sleep(0.2)

    def apply(self, changes: list) -> None:
        upserts = {c["question"]: c["fragment"] for c in changes if "fragment" in c}
        declared = dict(self.declared())
        unknown = [i for i, f in upserts.items() if f["state"] == "satisfied"]
        unknown = [i for i in unknown if i not in declared]
        for ident in upserts.keys() & declared.keys():
            self.fragments[ident] = upserts[ident]
        if unknown:
            # The plan may list a declaration under the question bound to it.
            known = {canonical(node.value): i for i, node in declared.items()}
            for ident, node in self.server.ask(self.root, unknown).items():
                if (owner := known.get(canonical(node.value))) is not None:
                    self.fragments[owner] = upserts[ident]

    def satisfied(self, node: Node) -> bool:
        return self.fragments.get(node.id, {}).get("state") == "satisfied"

    def answered(self) -> set[str]:
        """The tops that are answered along with everything they list."""
        return {
            name
            for name in self.listed
            if all(map(self.satisfied, self.listed[name].values()))
        }
