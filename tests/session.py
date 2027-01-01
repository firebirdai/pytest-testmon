"""A Session the parent is passed in tests: the same Protocol, with chosen counts."""

import os
from pathlib import Path

from testtorrent.parent import Left, Standing, Trouble, invoke
from testtorrent.settings import Settings
from testtorrent.types import Opened, Receipt


class Fake:
    def __init__(
        self,
        *,
        trace: bool = True,
        asked: int = 0,
        shared: int | None = None,
        total: int = 10,
        duplicates: int = 0,
        new: int = 0,
        failures: tuple[tuple[str, str], ...] = (),
        troubles: tuple[Trouble, ...] = (),
        dies: bool = False,
        broken: bool = False,
    ) -> None:
        self.trace, self.total, self.failures = trace, total, failures
        self.dies, self.broken = dies, broken
        shared = asked if shared is None else shared
        receipt = Receipt("peer-run", "completed", asked, shared, {})
        self.left = Left(receipt, troubles, duplicates, new)
        self.lines: list[str] = []
        self.released: list[str] = []

    def traceable(self) -> bool:
        return self.trace

    def say(self, line: str) -> None:
        self.lines.append(line)

    def ensure(self) -> Opened:
        return Opened("ensure-run", "root", "goals", "key", "0", 96, 4)

    def standing(self, opened: Opened) -> Standing:
        if self.broken:
            raise ConnectionError("no server")
        return Standing(self.total, 0, self.failures)

    def peer(self, opened: Opened) -> Left:
        if self.dies:
            os._exit(3)
        return self.left

    def release(self, run: str) -> None:
        self.released.append(run)


def run(fake: Fake, peers: int = 1) -> tuple[int | None, list[str]]:
    status = invoke(Settings("http://server", "key", Path.cwd(), peers), fake)
    return status, fake.lines
