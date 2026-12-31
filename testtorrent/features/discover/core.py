"""The questions about a test file, and the node naming what an import read."""

from testtorrent.lib.graph import Node, group


def question(rule: str, phase: str, parameters: dict, outputs: dict) -> Node:
    value = {
        "rule": rule,
        "ruleVersion": "1",
        "phase": phase,
        "parameters": parameters,
        "outputs": outputs,
    }
    return Node.of("question", value)


def declare(file: str) -> Node:
    """Which tests does this file contain?"""
    outputs = {"goals": "question-group"}
    return question("testtorrent.discover", "discovery", {"file": file}, outputs)


def declare_test(file: str, nodeid: str) -> Node:
    """Does this test pass?"""
    parameters = {"file": file, "test": nodeid}
    return question("testtorrent.test", "body", parameters, {"result": "test-result"})


def closure_of(checkout, slots: set[str], into: dict[str, Node]) -> Node:
    """One node for everything importing read: the same imports, the same node."""
    members = {}
    for slot in slots:
        node, witness = checkout.read(slot)
        into[node.id] = node
        members[slot] = node.id
        if witness is not None:
            into[witness.id] = witness
            members[f"source:{slot}"] = witness.id
    return group("closure", members, into)
