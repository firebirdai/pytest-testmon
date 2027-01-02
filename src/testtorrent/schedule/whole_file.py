"""A file whose every test passed here or is proved is a proof too, named `path::<all passed>`.

Its record is the file's test ids and the union of what those tests depend on outside the file itself;
the fingerprint binds the whole content of the file, so the union does not grow with the number of tests.
"""

import json

from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.selection_testmon import Selection

from .shared import Deps


def name_of_all_passed(path: str) -> str:
    """The name under which all tests of a file are proved together."""
    return f"{path}::<all passed>"


def failed_proofs(path: str, records: list[str], content: str, selection: Selection) -> list[Proof]:
    """A failure of one test, said of its file: `failed` at every recorded fingerprint that is current."""
    found = []
    for body in records:
        try:
            fingerprint = selection.whole(json.loads(body)["deps"], content)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # the decision cannot read it either
        if fingerprint is not None:
            found.append(Proof(name_of_all_passed(path), ProofVerdict("failed"), fingerprint=fingerprint))
    return found


class WholeFile:
    """The good ends of the one file now running: a count and what other files its tests depend on."""

    def __init__(self):
        # Per file collected whole: its test ids (the ones pytest holds) and its content as collected.
        self.files: dict[str, tuple[list[str], str]] = {}
        self._path = self._last = ""
        self._good = 0
        self._union: dict[str, set[int]] = {}

    def ended(self, test: str, observations: list[Deps], selection: Selection) -> Proof | None:
        """Note a test that passed or is proved; the file's proof once this was the last one."""
        path = test.split("::")[0]
        if path != self._path:
            self._path, self._good, self._union = path, 0, {}
        if test == self._last or path not in self.files:
            return None
        self._last = test
        self._good += 1
        for deps in observations:
            for file, checksums in deps.items():
                if file != path:
                    self._union.setdefault(file, set()).update(checksums)
        ids, content = self.files[path]
        if self._good != len(ids):
            return None  # a file with a test that ended otherwise, or not at all, never gets here
        del self.files[path]
        union = {file: sorted(checksums) for file, checksums in self._union.items()}
        fingerprint = selection.whole(union, content)
        if fingerprint is None:
            return None
        record = json.dumps({"tests": ids, "deps": union})
        return Proof(name_of_all_passed(path), ProofVerdict("passed"), fingerprint=fingerprint, record=record)
