"""Sentences C1 to C11 of docs/design/collection.md."""

import json
import re
from pathlib import Path

from test_schedule import ONE, TWO, change, fresh

A = "test_a.py::<collected>"


def line(result):
    return [l for l in result.out.splitlines() if l.startswith("collection: ")]


def decided(result, files, skipped, tests, store="ok"):
    [found] = line(result)
    assert re.fullmatch(
        rf"collection: files={files} not-collected={skipped} tests-proved-without-collecting={tests} "
        rf"decide-seconds=\d+\.\d+ store={store} decide-requests=\d+", found), result.out


def collection_proofs(store, name=A):
    return [p for p in store.proofs() if p["test"] == name]


def another_file(project):
    project.write(test_b="import lib\n\ndef test_b1():\n    assert lib.one() == 1\n")


def test_c1_a_collected_file_is_published_passed_with_its_test_ids_before_any_deselection(project, store):
    result = project.run("-k", "test_one")
    [proof] = collection_proofs(store)
    assert (proof["verdict"], bool(proof["fingerprint"])) == ("passed", True), result.out
    assert json.loads(proof["record"])["tests"] == [ONE, TWO]


def test_c1_a_file_not_collected_whole_is_not_published(project, store):
    project.run(ONE)
    project.run("--lf")
    assert collection_proofs(store) == []


def test_c2_a_file_whose_collection_raised_is_published_as_failed(project, store):
    project.write(test_b="raise ValueError\n")
    result = project.run()
    assert [p["verdict"] for p in collection_proofs(store, "test_b.py::<collected>")] == ["failed"], result.out


def test_c3_the_decision_is_made_once_per_job_and_every_worker_ignores_the_same_files(project, store):
    another_file(project)
    first = project.run("-n", "2", "--dist", "loadfile")  # the documented mode of a job
    assert len(collection_proofs(store)) == 1, first.out
    change(project, "test_b", "== 1", "== 2 - 1")
    store.requests.clear()
    result = project.run("-n", "2")
    assert result.code == 0 and (result.executed, result.proved) == (1, 0), result.out
    decided(result, 2, 1, 2)
    asked = [b for p, b, _ in store.requests if p == "/records" and A in b["tests"]]
    assert len(asked) == 1, result.out


def test_c4_a_file_whose_collection_and_every_test_are_proved_is_not_collected(project, store, tmp_path):
    marker = tmp_path / "imported"
    project.write(test_b=f"open({str(marker)!r}, 'a').write('x')\n\ndef test_b1():\n    pass\n")
    project.run()
    marker.write_text("")
    for args in ((), ("-n", "2")):
        result = fresh(project, tmp_path, f"fresh{len(args)}").run(*args)
        assert result.code == 0 and (result.executed, result.proved) == (0, 0), result.out
        decided(result, 2, 2, 3)
        assert marker.read_text() == "", result.out


def test_c5_a_file_with_no_record_is_collected(project, store):
    project.run()
    another_file(project)
    result = project.run()
    assert (result.executed, result.proved) == (1, 0), result.out
    decided(result, 2, 1, 2)


def test_c6_a_file_whose_text_changed_is_collected(project, store):
    project.run()
    with open(project.root / "test_a.py", "a") as file:
        file.write("# a comment\n")
    result = project.run()
    assert (result.executed, result.proved) == (0, 2), result.out
    decided(result, 1, 0, 0)


def test_c7_a_file_with_one_test_that_has_no_passed_proof_is_collected(project, store):
    # Each state is reached through jobs, as in an append-only store.
    # No case removes a verdict by hand: no job can do that.
    project.write(test_a="import os\nimport lib\n\ndef test_one():\n    assert lib.one() == 1\n\n"
                         "def test_two():\n    assert lib.two() == 2\n    assert not os.path.exists('flag')\n")
    project.run()
    (project.root / "flag").write_text("")  # not a Python file: no fingerprint changes
    store.override = "unknown"  # the second job asked before the first had published
    assert project.run(TESTTORRENT_JOB="second").code == 1
    store.override = None
    (project.root / "flag").unlink()
    result = project.run(TESTTORRENT_JOB="third")
    decided(result, 1, 0, 0)
    assert (result.executed, result.proved, result.reason(TWO)) == (1, 1, "answer failed"), result.out
    change(project, "lib", "return 2", "return 1 + 1")  # no fingerprint for TWO's observation
    decided(project.run(), 1, 0, 0)


def test_c8_when_the_store_cannot_be_reached_every_file_is_collected(project, store):
    project.run()
    for path in ("/records", "/ask"):
        store.broken = {path}
        result = project.run()
        assert result.code == 0, result.out
        decided(result, 1, 0, 0, store="unreachable")


def test_c9_a_file_named_on_the_command_line_is_collected(project, store):
    project.run()
    result = project.run("test_a.py")
    assert (result.executed, result.proved) == (0, 2), result.out
    decided(result, 0, 0, 0)


def test_c10_the_line_is_printed_with_its_five_numbers(project, store):
    decided(project.run(), 1, 0, 0)
    decided(project.run(), 1, 1, 2)


def test_c11_the_plugin_names_no_internal_of_the_parallel_runner():
    banned = re.compile(r"\b(item_index|nextitem_index|torun|WorkerInteractor|make_scheduler|xdist\.scheduler)\b|make_scheduler")
    source = Path(__file__).parents[2] / "src/testtorrent"
    assert [str(p) for p in source.rglob("*.py") if banned.search(p.read_text())] == []


def test_the_requests_and_bytes_a_job_reports_include_every_call_it_made_the_collection_decisions_too(project, store):
    project.run()  # something recorded, so the next runs decide about the collection
    for answer in (None, "unknown"):  # the file left out, then collected and run
        for args in ((), ("-n", "2")):
            store.override = answer
            store.requests.clear()
            store.moved = 0
            result = project.run(*args)
            words = next(l for l in result.out.splitlines() if " executed, " in l and "by proof" in l).split()
            reported = int(words[5]) + int(words[7]) + int(words[9]), int(words[11])  # asks + publishes + records, bytes
            assert reported == (store.count(), store.moved), (answer, args, reported, result.out)
