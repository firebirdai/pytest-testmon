"""What one question read, as the dependencies node its answer is pinned to."""

from testtorrent.lib.graph import Node, group


def dependencies(checkout, slots: set[str], closure: Node, into: dict) -> Node:
    """The direct reads beside the shared closure of the imports.

    A witness of something absent has to be a direct member, where the server
    looks for it.
    """
    members = {
        "closure": closure.id,
        checkout.packages.value["slot"]: checkout.packages.id,
    }
    into[closure.id] = closure
    into[checkout.packages.id] = checkout.packages
    for role, target in closure.edges:
        if role.startswith("source:"):
            members[role] = target
    for slot in slots:
        node, witness = checkout.read(slot)
        into[node.id] = node
        members[slot] = node.id
        if witness is not None:
            into[witness.id] = witness
            members[f"source:{slot}"] = witness.id
    return group("dependencies", members, into)
