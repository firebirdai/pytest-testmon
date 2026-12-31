import json
from collections.abc import Callable, Iterable
from testmon.graph import PASSING, ProtocolError, is_address


class PlanManifests:
    """What the run's plan says about each declared file."""

    def unread_files(self) -> tuple[str, ...] | None:
        """The files the plan proves without their manifests.

        The plan lists every unfinished question, and each names its file, so a
        declared file that none of them names is finished. Only the unfinished
        questions are read. None if one names no file, or a file is unaccounted for.
        """
        declared = {question.id for question in self.discoveries.values()}
        unfinished, proofs = [], []
        for ident, fragment in self.plan.fragments.items():
            if ident in declared:
                continue
            if fragment.get("state") == "satisfied":
                proofs.append(fragment.get("answer"))
            else:
                unfinished.append(ident)
        busy = set()
        for node in self._read_objects(unfinished).values():
            parameters = node.object["value"].get("parameters", {})
            name = parameters.get("case") or parameters.get("path")
            if not name:
                return None
            busy.add(name.partition("::")[0])
        paths, unlisted = [], 0
        for path, question in self.discoveries.items():
            if fragment := self.plan.fragments.get(question.id):
                if fragment.get("state") != "satisfied":
                    continue
            else:
                unlisted += 1
            if path not in busy:
                paths.append(path)
        # A file whose answer is not listed under its declaration needs a proof.
        if sum(answer not in (None, *PASSING) for answer in proofs) < unlisted:
            return None
        self.proven = len(paths) + len(busy & self.discoveries.keys())
        return tuple(paths)

    def unfinished_names(self) -> list[str]:
        """The cases and files the plan still shows with something to answer."""
        return self._names(lambda fragment: fragment.get("state") != "satisfied")

    def names_answered(self, answer: str) -> list[str]:
        """The cases whose recorded answer is this one."""
        return self._names(lambda fragment: fragment.get("answer") == answer)

    def _names(self, wanted: Callable[[dict], bool]) -> list[str]:
        """Read the questions whose fragments are wanted, and name what each is of."""
        chosen = [i for i, f in self.plan.fragments.items() if wanted(f)]
        names = set()
        for node in self._read_objects(chosen).values():
            parameters = node.object["value"].get("parameters", {})
            if name := parameters.get("case") or parameters.get("path"):
                names.add(name)
        return sorted(names)

    def _discovery_fragments(self) -> Iterable[tuple[str, dict]]:
        """Pair each declared discovery with the fragment the plan answers it by.

        The plan names the bound question, which differs from the declaration once
        accepted evidence added inputs to it. Both share the question's value.
        """
        # Page order is not part of the API, so read the plan in question order.
        fragments = dict(sorted(self.plan.fragments.items()))
        unmatched = {}
        for path, question in self.discoveries.items():
            if fragment := fragments.get(question.id):
                yield path, fragment
            else:
                unmatched[json.dumps(question.object["value"], sort_keys=True)] = path
        if not unmatched:
            return
        declared = {question.id for question in self.discoveries.values()}
        bound = self._read_objects(
            ident
            for ident, fragment in fragments.items()
            if ident not in declared and fragment.get("state") == "satisfied"
        )
        for ident, node in sorted(bound.items()):
            value = json.dumps(node.object["value"], sort_keys=True)
            if path := unmatched.get(value):
                yield path, fragments[ident]

    def file_goals(self) -> dict[str, tuple[tuple[str, str], ...]]:
        """For each discovered file, the roles and questions its tests are."""
        by_answer: dict[str, set[str]] = {}
        for path, fragment in self._discovery_fragments():
            if fragment.get("state") == "satisfied" and is_address(
                answer := fragment.get("answer")
            ):
                by_answer.setdefault(answer, set()).add(path)
        return {
            path: tuple(
                (role, ident)
                for role, ident in entries
                if role.partition("::")[0] == path
            )
            for answer, entries in self._goals(by_answer).items()
            for path in by_answer[answer]
        }

    def _goals(self, answers: Iterable[str]) -> dict[str, tuple[tuple[str, str], ...]]:
        """The goals each of these discovery answers lists."""
        manifests = {
            answer: node.object["value"]["digest"]
            for answer, node in self._read_objects(answers).items()
            if node.object["kind"] == "answer"
            and node.object["value"].get("type") == "question-group"
        }
        frontier = set(manifests.values())
        groups = {}
        while frontier:
            layer = self._read_objects(frontier)
            if any(node.object["kind"] != "group" for node in layer.values()):
                raise ProtocolError("discovery returned a non-group manifest")
            groups.update(layer)
            frontier = {
                child
                for node in layer.values()
                for role, child in node.edges
                if role.startswith("page:") and child not in groups
            }

        def leaves(root):
            pending = [root]
            seen = set()
            while pending:
                ident = pending.pop()
                if ident in seen:
                    continue
                seen.add(ident)
                for role, child in groups[ident].edges:
                    if role.startswith("page:"):
                        pending.append(child)
                    else:
                        yield role, child

        return {answer: tuple(leaves(root)) for answer, root in manifests.items()}

    def settled_manifests(self) -> dict[str, tuple[str, ...]]:
        """Use accepted discovery only when its whole file has no remaining work."""
        by_answer: dict[str, set[str]] = {}
        self.proven = 0
        for path, fragment in self._discovery_fragments():
            self.proven += fragment.get("state") == "satisfied"
            if fragment.get("state") == "satisfied" and is_address(
                answer := fragment.get("answer")
            ):
                by_answer.setdefault(answer, set()).add(path)
        if not by_answer:
            return {}
        pruned = {}
        for answer, entries in self._goals(by_answer).items():
            aggregates = [
                ident for role, ident in entries if role.endswith(":aggregate")
            ]
            bodies = [ident for role, ident in entries if role.endswith(":call")]
            cases = sorted(
                role.removesuffix(":aggregate")
                for role, _ in entries
                if role.endswith(":aggregate")
            )
            if entries and (not aggregates or len(aggregates) != len(bodies)):
                continue
            if all(
                self.plan.fragments.get(ident, {}).get("state") == "satisfied"
                for ident in aggregates
            ):
                self.omitted_aggregates.update(
                    {
                        role.removesuffix(":aggregate"): identity
                        for role, identity in entries
                        if role.endswith(":aggregate")
                    }
                )
                for path in by_answer[answer]:
                    pruned[path] = tuple(
                        case for case in cases if case.partition("::")[0] == path
                    )
        return pruned
