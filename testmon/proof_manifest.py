"""Resolve complete file-level proof inputs to the cases pytest actually collects."""

from pathlib import PurePosixPath

from _pytest.junitxml import mangle_test_address

INPUT_FIELDS = {"scope", "recipe", "revision", "inputs"}
CASE_FIELDS = {"fact", "classname", "name"}


def valid_manifest(document: object) -> bool:
    if not isinstance(document, dict):
        return False
    for key, entry in document.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            return False
        if not INPUT_FIELDS <= entry.keys():
            return False
        if "::" in key:
            if not CASE_FIELDS <= entry.keys():
                return False
        else:
            path = PurePosixPath(key)
            if (
                path.suffix != ".py"
                or path.is_absolute()
                or ".." in path.parts
                or path.as_posix() != key
                or CASE_FIELDS & entry.keys()
            ):
                return False
    return True


def expand_file_manifests(document, nodeids):
    cases = {key: entry for key, entry in document.items() if "::" in key}
    if len(cases) == len(document):
        return cases
    for nodeid in nodeids:
        filename = nodeid.partition("::")[0]
        if filename not in document or nodeid in cases:
            continue
        *parents, name = mangle_test_address(nodeid)
        cases[nodeid] = {
            **document[filename],
            "fact": nodeid,
            "classname": ".".join(parents),
            "name": name,
        }
    return cases
