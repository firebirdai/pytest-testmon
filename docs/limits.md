# Limits

What the client does not catch, where it departs from the documented way, and what is not yet proven. [Start](index.html).

## Selection (the adopted engine, pytest-testmon 2.4.3b4)

- **Data files are not tracked** (text, XML, JSON, assets), as in testmon: an edit to one re-runs nothing. [What testmon tracks](https://testmon.org/local/#what-testmon-tracks). Configuration files (`.ini`, `.toml`, `.cfg`) and `conftest.py` files are part of every fingerprint.
- External services reached through the network are not tracked (same page).
- Its reliability is ["pretty much the same"](https://testmon.org/blog/determining-affected-tests/) as [coverage.py's](https://nedbatchelder.com/code/coverage/trouble.html).
- A test depends on all module-level code of a file it executed ([troubleshooting](https://testmon.org/local/)).
- Two known misses are kept as expected failures upstream: assignment order in a module the test did not execute, and a module passed to a function that reads its attributes ([commit](https://github.com/tarpas/pytest-testmon/commit/c849b956)).
- Code that runs only at import or collection is charged to no test.
- Child processes and directory listings made by project code are not tracked.
- Block checksums are CRC32: a collision is a silent skip on a shared store.
- The seam uses internals of testmon that have no documented interface, so the version is pinned.

## Collection

- A new `conftest.py`, and test ids built from the clock, network, database, environment or another module's data, are not noticed.
- Modules imported by a computed name, and a `pytest_collection_modifyitems` hook elsewhere that needs to see every test, are not handled.

## Named deviations

1. **The parallel runner's largest-first re-sort is turned off for the job.** Under `--dist loadfile` or `loadscope` the plugin sets `loadscopereorder = False` (the option behind `--no-loadscope-reorder`) and says so in the report header. Setting it from a plugin is a working convention, not a documented rail.
2. **The controller lists test files itself**, with pytest's own `python_files` and `norecursedirs` settings, to decide before anything is collected.
3. **Tests of an uncollected file do not appear in pytest's counts.** The `collection:` line is their report.
4. **One coverage collector is kept**: testmon's erase after each test is replaced by emptying the data (memory).

## Memory

- A worker with the plugin keeps about 2.7 KB per test (traced; 3.2 KB in a second run), of which plain pytest keeps 2.1 KB. The target is set against pytest-testmon alone, so growth of the plugin below testmon's own would not fail the test (sentence M1). Measured January 2027.
- A worker keeps testmon's parse of every Python file it reaches, about 119 KB per file on the toy (extrapolated, not measured: about 1 GB for a worker that reached 9,000 Python files); within a file it does not grow per test. pytest-testmon alone under `-n` parses in the controller, not in the worker, so M1's bound holds only where few files are reached.
- testmon itself keeps about 6.2 KB per test when run alone with `--testmon` (a 1,000-test toy file), and about 95 KB per parsed file (toy files, measured with the plugin).

## Processes a test starts

- A process started by a test does not take part in the job: it sees none of the job's settings (sentence N1). The first pytest run of a process takes them out of its environment, so a second `pytest.main` in the same process, or the plugin loaded again there, runs as plain pytest. `python -m testtorrent.job` keeps its own environment and hands the settings to every pass.

## Roles

- A file's collection proof travels on the report of its first selected test, because the parallel runner forwards no passed collection report. A file whose tests are all deselected gets none.
- The store client's failure breaker and the engine's name-graph renewal counter do carry from one test to the next in a worker.

## Claims

- **A test with no record is claimed under one fixed key** (`unrecorded` in place of a fingerprint). Jobs on different versions of the code therefore hold each other off for a new test.
- **A test that runs longer than its claim may run twice.** One length for every test (`TESTTORRENT_CLAIM_SECONDS`, default 600).
- Publishing a verdict releases the claim on that key. A claim the publish does not cover (a test claimed as `unrecorded`) is released just after it.
- **A publish that fails keeps nothing.** The test stays unproved and its claim expires; there is no retry.
- **A worker keeps no shared group.** Each test that names one fetches it again, and a new record sends it again.
- A test that skips itself publishes nothing, so every pass and every job runs it again.
- A failing pass ends the job; tests still held elsewhere are not waited for (by design, sentence K5).

## Not yet proven

- **Full-suite scale**: validation was still running on 2 January 2027.
- On a 240-test sample (2 January 2027), two jobs after an edit that unproved 50 tests executed 52, 52 and 53 tests; no test was skipped unsafely.
