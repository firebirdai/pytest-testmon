# Collection as a proof

Known solution: pytest-testmon 2.4.3b4, the engine already adopted, skips collecting a file when all its known tests are stable and its `<file>::<collected>` record matches the file. pytest's own `--lf` does the same for files without failures. We copy testmon's rule and make the store, not a local data file, the memory.

## Mapping onto the model (nothing new is stored, no new verb)
| Model | For a test | For collecting one test file |
|---|---|---|
| Test (a name) | `path::test_id` | `path::<collected>` (testmon's own name for it) |
| Fingerprint | what the test depended on | the whole file's checksum, plus the environment part every fingerprint has |
| Verdict | passed / failed | collected without error / collection error |
| Record (opaque, stored once by content) | the test's observation | the list of the file's test ids, as collected, before any deselection |
| Rule 6 | a current pass at a trusted rung skips; any fail runs | a current pass lets the file go uncollected; any fail collects |
| Rule 10 | empty or unknown is never a pass | no record, or any doubt: collect |
Verbs used: `records` (fetch the file's record), `ask`, `publish`. Unchanged.

## What a job does
1. Once, before collecting, ON THE CONTROLLER ONLY: for each test file, fetch its collection record, and decide. Workers get the decision through `workerinput` and never decide themselves (workers of one job must collect identical tests).
2. A file is NOT collected only when all hold: its collection proof is passed for today's fingerprint; and every test id in its record is proved passed for today's fingerprint of that test (made from the stored observation, as a fresh checkout does today).
3. Everything else is collected as always.
4. When a file is collected, its proof and record are published, once per job.
It prints: `collection: files=F not-collected=K tests-proved-without-collecting=T decide-seconds=S store=ok|unreachable`.
Tests of an uncollected file do not appear in pytest's own counts (as with testmon and `--lf`); the line above is their report.

## Layers
`schedule` only, plus one function on the selection seam if the file checksum must come from the engine. It must not read or set internals of the parallel runner. The hook is the documented `pytest_ignore_collect` (return True or None, never False).

## Sentences (one test each, named by the sentence, failing first)
C1. A file collected without error is published as `path::<collected>` passed, with the file's fingerprint and a record listing its test ids as collected, before any deselection.
C2. A file whose collection raised is published as failed.
C3. The decision is made once per job, before collection, and every worker ignores exactly the same files.
C4. A file is not collected when its collection proof is passed for today's fingerprint and every test in its record is proved passed today.
C5. A file with no record is collected.
C6. A file whose text changed is collected.
C7. A file with one test that has no current passed proof (none, failed, or cannot be fingerprinted) is collected.
C8. When the store cannot be reached, every file is collected.
C9. A file named on the command line is collected.
C10. The line is printed with its five numbers.
C11. Whole-word grep for `item_index|nextitem_index|torun|WorkerInteractor|make_scheduler|xdist.scheduler` in src/testtorrent prints nothing.

## Accepted limits (the adopted rule's)
A new `conftest.py`; ids built from the clock, network, database, environment, or another module's data; modules imported by computed name; a `pytest_collection_modifyitems` hook elsewhere that needs to see every test.

## A file's tests as one proof

Deciding which files to leave out used to fetch and fingerprint every test of every file, one by one, which is slow for a large suite. Collecting a file was a proof; "every test of this file passed" was not.

It becomes a proof, with no change to the model: a Group with a Fingerprint and a verdict.

- Name: `path::<all passed>`.
- Record: the test ids of the file and the union of what those tests depend on (file and checksums), as the engine reports it.
- Fingerprint: the engine's fingerprint of that union, so it is current exactly when every dependency of every test of the file is unchanged.
- Who publishes: the controller of any job, once every test of a file has ended well, passed here or proved elsewhere. Never when a test of the file failed, was held elsewhere, was deselected, or has no record.
- Who reads: the controller, once, before collection. One record and one ask per file.

Sentences:
- F1. A file whose `<all passed>` proof is current is left out without asking about any of its tests.
- F2. A file is left out only if its `<all passed>` proof is current: an edit to anything one of its tests depends on collects the file again.
- F3. No `<all passed>` proof is published for a file with a failed, held, deselected or unrecorded test.
- F4. With every file proved, the requests of the collection decision grow with the number of files, not tests: 10,000 tests in 200 files make no more requests than 200 tests in 200 files.
- F5. With every file proved, the time of the collection decision for 10,000 tests in 200 files is within twice that for 200 tests in 200 files.
- F6. A dependency shared by many files is read and checked once per decision.
- F7. Without a current `<all passed>` proof a file is collected and its tests are asked about one at a time, as before; nothing is asked per test before collection.
- F8. When a test fails, the job publishes a failed verdict for its file's `<all passed>` name at every fingerprint of that name that is current for it; a file with a failed verdict at its current fingerprint is collected.
- F9. Under `--dist load`, a file whose tests were split between workers gets its `<all passed>` proof: the controller publishes it from the store's records when the last test has ended well.

Not built yet: a proof per directory or for the whole run. Measure F5 first.
