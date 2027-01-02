"""Run pytest passes, each in a new process, until no test is held by another job."""

import subprocess
import sys

from testtorrent.schedule.controller import WORK_REMAINS

# SHORTCUT: a claim lasts at most an hour, so a pass every second ends well inside this. Upgrade: none needed.
_MOST_PASSES = 3600


def main(args: list[str]) -> int:
    """Each pass gets the arguments with the text `{pass}` replaced by its number, from 1."""
    for number in range(1, _MOST_PASSES + 1):
        own = [a.replace("{pass}", str(number)) for a in args]
        code = subprocess.call([sys.executable, "-m", "pytest", *own])
        if code != WORK_REMAINS:
            return code
    return WORK_REMAINS


def cli() -> int:
    """The console script: the arguments are pytest's."""
    return main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(cli())
