"""API 1.2 promises no order for plan pages, so none may change what the client does."""

from testmon.plan import Plan
from testmon.graph import Node, paged_group
from testmon.run import ProofRun

PATH = "test_a.py"


class PagedPlan:
    """One change per page, in the order given."""

    def __init__(self, changes):
        self.changes = changes

    def plan(self, cursor=None, **_options):
        index = int(cursor or 0)
        following = str(index + 1) if index + 1 < len(self.changes) else None
        return {
            "input": "input",
            "version": "v",
            "eventCursor": "e",
            "summary": {},
            "changes": {
                "data": self.changes[index : index + 1],
                "meta": {"nextCursor": following},
            },
        }


def test_two_page_orders_of_one_plan_select_the_same_tests():
    store = {}

    def keep(node):
        store[node.id] = node
        return node

    def manifest(label, tests):
        entries = []
        for number in range(tests):
            for role in ("aggregate", "call"):
                leaf = keep(Node.create("question", {"leaf": f"{label}{number}{role}"}))
                entries.append((f"{PATH}::test_{number}:{role}", leaf.id))
        pages = [keep(page) for page in paged_group("goals", entries)]
        answer = keep(
            Node.create("answer", {"type": "question-group", "digest": pages[-1].id})
        )
        return answer, [ident for role, ident in entries if role.endswith("aggregate")]

    def change(question, state, answer=None):
        fragment = {"question": question, "state": state, "dependencies": question}
        if answer:
            fragment["answer"] = answer
        return {"type": "upsert", "question": question, "fragment": fragment}

    declared = keep(Node.create("question", {"discover": PATH}))
    changes = []
    # Two accepted bindings of one declaration, which only their edges tell apart.
    for label, tests in (("first", 1), ("second", 2)):
        answer, aggregates = manifest(label, tests)
        edge = keep(Node.create("answer", {"binding": label}))
        bound = keep(Node.create("question", {"discover": PATH}, [("reads", edge.id)]))
        changes.append(change(bound.id, "satisfied", answer.id))
        changes.extend(change(ident, "satisfied") for ident in aggregates)
    failed = keep(Node.create("question", {"leaf": "failed"}))
    pending = keep(Node.create("question", {"leaf": "pending"}))
    changes += [change(failed.id, "failed"), change(pending.id, "runnable")]

    def observe(ordered):
        run = ProofRun.__new__(ProofRun)
        run.plan = Plan("input")
        run.plan.refresh(PagedPlan(ordered))
        run.discoveries = {PATH: declared}
        run.omitted_aggregates = {}
        run._read_objects = lambda ids: {ident: store[ident] for ident in ids}
        pruned = run.settled_manifests()
        return (
            pruned,
            run.proven,
            run.omitted_aggregates,
            run.plan.fragments,
            run.plan.failed_observations,
        )

    assert observe(changes) == observe(changes[::-1])
