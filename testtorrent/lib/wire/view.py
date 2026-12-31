"""What the plan says about declarations whose answer lists further ones."""

from testtorrent.lib.graph import Node, canonical
from testtorrent.lib.wire.protocol import Server


class View:
    def __init__(self, server: Server, root: str, tops: dict[str, Node], child):
        self.server, self.root, self.tops, self.child = server, root, tops, child
        self.listed: dict[str, dict[str, Node]] = {}
        self.fragments: dict = {}
        self.cursor = ""

    def declared(self) -> dict[str, Node]:
        every = {node.id: node for node in self.tops.values()}
        for children in self.listed.values():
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

    def satisfied(self, node: Node) -> bool:
        return self.fragments.get(node.id, {}).get("state") == "satisfied"

    def answered(self) -> set[str]:
        """The tops that are answered along with everything they list."""
        return {
            name
            for name in self.listed
            if all(map(self.satisfied, self.listed[name].values()))
        }
