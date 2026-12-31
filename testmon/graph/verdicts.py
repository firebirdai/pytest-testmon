"""The answers a test phase can record, one node for each pytest verdict.

An answer follows pytest's verdict for the session: what does not fail a session
passes. The node is a constant, so the client can count each kind from a plan
without reading it.
"""

from hashlib import sha256

from testmon.graph.core import Node, canonical_json


def _answer(value: dict[str, str]) -> Node:
    digest = sha256(canonical_json(value)).hexdigest()
    return Node.create(
        "answer", {"output": "outcome", "type": "pytest-verdict", "digest": digest}
    )


FAILED = _answer({"outcome": "fail"})
INCONCLUSIVE = _answer({"outcome": "inconclusive"})
PASSED = _answer({"outcome": "pass"})
SKIPPED = _answer({"outcome": "pass", "pytest": "skipped"})
XFAILED = _answer({"outcome": "pass", "pytest": "xfailed"})
XPASSED = _answer({"outcome": "pass", "pytest": "xpassed"})
PASSING = frozenset(node.id for node in (PASSED, SKIPPED, XFAILED, XPASSED))
