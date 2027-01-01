"""Each file read under the package directories, named as its distribution."""

import importlib.metadata
import os
import sysconfig
from functools import lru_cache
from pathlib import Path


def site_directories() -> tuple[str, ...]:
    paths = sysconfig.get_paths()
    return tuple(
        sorted({os.path.realpath(paths["purelib"]), os.path.realpath(paths["platlib"])})
    )


@lru_cache(maxsize=1)
def _owners() -> dict[str, str]:
    """File or directory to distribution; grows with what is installed."""
    owners: dict[str, str] = {}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata["Name"]
        # Resolved once for the distribution: a system call for every part of every file costs a second.
        top = os.path.realpath(str(distribution.locate_file("")))
        for file in distribution.files or ():
            path = Path(os.path.normpath(os.path.join(top, str(file))))
            owners[str(path)] = name
            # A directory of the package is its own too.
            for parent in path.parents[: max(len(file.parts) - 1, 0)]:
                owners.setdefault(str(parent), name)
    return owners


def package_slots(installed: list[str]) -> list[str] | None:
    """`package:<name>` for each path read; None when a file belongs to none."""
    sites = site_directories()
    names: set[str] = set()
    for read in installed:
        path = os.path.realpath(read)
        site = next((s for s in sites if path.startswith(s + os.sep)), None)
        if path in sites:
            continue
        if site is None:
            return None
        if "__pycache__" in path and path.endswith(".pyc"):
            cached = Path(path)
            path = str(cached.parent.parent / f"{cached.name.split('.')[0]}.py")
        owner = _owners().get(path)
        if owner is not None:
            names.add(owner)
        elif not os.path.exists(path):
            # Looked for and absent: the bind says this machine has none.
            names.add(path[len(site) + 1 :].split(os.sep)[0].split(".")[0])
        elif os.path.isfile(path):
            return None
    return sorted(f"package:{name}" for name in names)
