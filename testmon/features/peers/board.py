"""What the service says about each test file: answered, started by a peer, or open.

Holds in memory: the launcher's run, its plan and each discovered file's
questions, until the launcher ends.
"""


class Board:
    """The queue every launcher shares, read from the plan of this launcher's run."""

    def __init__(self, controller):
        self.controller = controller
        self.root = controller.config.rootpath
        self.run = controller.run
        self._goals: dict[str, tuple[tuple[str, str], ...]] = {}

    def name(self, file: str) -> str:
        path = (self.controller.config.invocation_params.dir / file).resolve()
        return path.relative_to(self.root).as_posix()

    def answered(self) -> set[str]:
        return self.controller.answered_files()

    def questions(self, files: list[str]) -> dict[str, tuple[set[str], set[str]]]:
        """For each file, every question a peer may start, and those still open."""
        if any(self.name(file) not in self._goals for file in files):
            self._goals.update(self.run.file_goals())
        fragments = self.run.plan.fragments
        result = {}
        for file in files:
            declared = self.run.discoveries.get(name := self.name(file))
            every = {declared.id} if declared is not None else set()
            bodies = {
                ident
                for role, ident in self._goals.get(name, ())
                if role.endswith(":call")
            }
            result[file] = (
                every | bodies,
                {
                    ident
                    for ident in bodies or every
                    if fragments.get(ident, {}).get("state") != "satisfied"
                },
            )
        return result

    def start(self, questions: set[str]) -> None:
        """Tell the other peers what this one is about to run."""
        declared = {node.id: node for node in self.run.discoveries.values()}
        nodes = [declared[i] for i in questions if i in declared]
        nodes += self.run.read_objects(questions - declared.keys()).values()
        self.run.reserve(nodes)

    def under_way(self, questions: set[str]) -> bool:
        return any(map(self.run.plan.under_way, questions))

    def close(self) -> None:
        self.run.cancel()
