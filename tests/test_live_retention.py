import gc
import weakref

from testmon.live_results import CompletedObservations
from testmon.testmon_core import TEST_BATCH_SIZE
from tests.test_live_results import phase


class Filename(str):
    """Track how long a finalizer's dependency graph stays alive."""


def record_pass(observations, name, required=(), closed=()):
    observations.record(phase(name, "setup", required=required))
    observations.record(phase(name, "call", required=required))
    observations.record(phase(name, "teardown", closed=closed))


def fingerprint(path, digest="first"):
    return dict(deps=[dict(filename=path, fsha=digest, method_checksums=[7])])


def test_pending_results_share_equal_inputs_and_keep_distinct_coverage():
    observations = CompletedObservations()
    references = []
    for index in range(10):
        path = Filename("shared.py")
        references.append(weakref.ref(path))
        name = f"case_{index}"
        record_pass(observations, name, ("session",))
        assert not observations.accept({name: fingerprint(path)})
        del path
    gc.collect()
    assert sum(ref() is not None for ref in references) <= 1

    record_pass(observations, "other", ("session",), closed=("session",))
    different = fingerprint("shared.py")
    different["deps"][0]["method_checksums"] = [8]
    results = observations.accept({"other": different})
    assert results["other"]["deps"][0]["method_checksums"] == [8]
    for index in range(10):
        assert results[f"case_{index}"]["deps"][0]["method_checksums"] == [7, 8]


def test_shared_closer_lives_until_its_last_consumer_finishes():
    observations = CompletedObservations()
    record_pass(observations, "early", ("module",))
    record_pass(observations, "late", ("class", "module", "session"))
    record_pass(observations, "close", closed=("class", "module"))
    path = Filename("finalizer.py")
    reference = weakref.ref(path)
    results = observations.accept(
        {
            "close": fingerprint(path),
            "late": fingerprint("late.py"),
            "early": fingerprint("early.py"),
        }
    )
    assert set(results) == {"early", "close"}
    assert results["early"]["completed"]
    del results, path
    record_pass(observations, "last", closed=("session",))
    late = observations.accept({"last": fingerprint("last.py")})["late"]
    assert late["completed"]
    assert sorted(dep["filename"] for dep in late["deps"]) == [
        "finalizer.py",
        "last.py",
        "late.py",
    ]
    del late
    gc.collect()
    assert reference() is None


def test_session_close_bounds_publication_and_preserves_conflicting_identities():
    observations = CompletedObservations()
    names = [f"test_{i}" for i in range(TEST_BATCH_SIZE + 1)]
    for name in names:
        record_pass(observations, name, ("session",))
        digest = "changed" if name == names[-1] else "first"
        assert not observations.accept({name: fingerprint("shared.py", digest)})
    record_pass(observations, "last", closed=("session",))
    batches = list(observations.accept_batches({"last": fingerprint("shared.py")}))
    assert all(len(batch) <= TEST_BATCH_SIZE for batch in batches)
    assert sum(map(len, batches)) == len(names) + 1
    results = {name: row for batch in batches for name, row in batch.items()}
    assert all(results[name]["completed"] for name in names[:-1])
    conflict = results[names[-1]]
    assert {dep["fsha"] for dep in conflict["deps"]} == {"changed", "first"}
    assert "completed" not in conflict


def test_session_fixture_releases_distinct_graphs_before_finalization():
    observations = CompletedObservations()
    references = []
    for index in range(12):
        name = f"case_{index}"
        path = Filename(f"unique_{index}.py")
        references.append(weakref.ref(path))
        record_pass(observations, name, ("session",))
        assert not observations.accept({name: fingerprint(path)})
        del path
    gc.collect()
    assert all(ref() is None for ref in references)

    record_pass(observations, "end", closed=("session",))
    results = observations.accept({"end": fingerprint("end.py")})
    for index in range(12):
        result = results[f"case_{index}"]
        assert result["completed"]
        assert {dep["filename"] for dep in result["deps"]} == {
            f"unique_{index}.py",
            "end.py",
        }
