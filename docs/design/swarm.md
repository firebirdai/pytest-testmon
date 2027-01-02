# Jobs split the work

Known solution: BitTorrent (BEP 3, https://www.bittorrent.org/beps/bep_0003.html): every peer takes pieces in its own random order and checks what the swarm already has before fetching one. Inside one job the parallel runner is pytest-xdist, used only through documented hooks.

## Mapping
| BitTorrent | Here |
|---|---|
| Piece, checked by its hash | One test at one fingerprint; done when a verdict is published |
| Peer | One job |
| Tracker | The store |
| Each peer picks pieces in its own random order | Each job runs the test FILES in its own order, seeded by the job name; a file's tests stay together and in order |
| Check `have` before requesting | Just before a test runs, the worker asks the store about that one test; passed means skip |
| Announce a finished piece at once | Publish the verdict as soon as the test ends |
| Two peers fetching the same piece at the same moment both finish it | Two jobs running the same test at the same moment both run it: the only duplication, bounded by the tests in flight |
Claims were removed with the first build and built again on 2 Jan without a scheduler (claims.md). Removed, and why: putting a test off inside one pass (it needs our own scheduler inside the parallel runner, on an interface its owner says may change); rarest first; choking; peer-to-peer wire; seeding.
Added: nothing.

## What a person sees
Several jobs run plain `pytest` on the same code together, with whatever `--dist` mode the repository chose. Together they run each unproved test about once. Kill any job: the rest finish everything. Each worker prints `swarm: unproved=N run-here=A proved-elsewhere=B store=ok|unreachable`.

## Layers
`schedule` is the only layer involved. It must not read or set any internal of the parallel runner.
Named deviation: `loadfile` re-sorts files by size unless `--no-loadscope-reorder` is given; the plugin turns that re-sort off for its own job and says so in its first line of output. Measured cost on a sample suite: none (88.6 s against 87.3 s plain).

## Sentences (one test each, named by the sentence)
B1. Two jobs with different names order the test files differently; every worker of one job sees the same order.
B2. Tests of one file stay together and in their collected order.
B3. The chosen distribution mode is not replaced.
B4. A test not already proved when the job started is asked about just before it runs; a passed answer skips it by proof.
B5. A failed answer, or none, runs it.
B6. A verdict is published before the next test's question is asked.
B7. A wire error runs the test and the job carries on; the line says `store=unreachable`.
B8. Each worker prints the line.
B9. Whole-word grep for `item_index|nextitem_index|torun|WorkerInteractor|make_scheduler|xdist.scheduler` in src/testtorrent prints nothing.
B10. One run has one job name, with or without workers, whether or not `TESTTORRENT_JOB` is set.

## Grader (a 240-test sample, real server, jobs started together; 1 Jan 2027)
| Case | Before | Now |
|---|---|---|
| G1 two jobs, 50 unproved | 100 executed | 58, 59, 62 |
| G2 three jobs, 240 unproved | 511 | 295 |
| G3 one job killed | not handled | survivor reports all 240 |
| G4 store stopped mid-run | not tested | finishes, exit code as plain |
| G5 safety harness | 9 of 9 | 9 of 9 |
| G6 `-n 16 --dist loadfile`, two jobs, 50 unproved | not run | 76 executed, 0 tests differ from plain |
Unsafe skips: 0 in every case.

## Known and accepted
Duplication grows with the number of tests in flight relative to the number unproved. A test proved when the job started is not asked about again: a failure published later for the same inputs makes it a flaky test, which the next job runs.
