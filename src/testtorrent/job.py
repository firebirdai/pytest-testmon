"""Run pytest passes, each in a new process, until no test is held by another job."""

import subprocess
import sys

from testtorrent.schedule.plugin import WORK_REMAINS

# SHORTCUT: a claim lasts at most an hour, so a pass every second ends well inside this. Upgrade: none needed.
_MOST_PASSES = 3600


def main(args: list[str]) -> int:
    for _ in range(_MOST_PASSES):
        code = subprocess.call([sys.executable, "-m", "pytest", *args])
        if code != WORK_REMAINS:
            return code
    return WORK_REMAINS


def cli() -> int:
    """The console script: the arguments are pytest's."""
    return main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(cli())
