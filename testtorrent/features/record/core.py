"""What one question read, as the dependencies node its answer is pinned to."""

from testtorrent.lib.graph import Node, group


def dependencies(checkout, slots: set[str], closure: Node, into: dict) -> Node:
    """The direct reads beside the shared closure of the imports."""
    packages = checkout.packages
    members = {"closure": closure.id, packages.value["slot"]: packages.id}
    into[closure.id] = closure
    into[packages.id] = packages
    for slot in slots:
        node = checkout.read(slot)
        into[node.id] = node
        members[slot] = node.id
    return group("dependencies", members, into)
