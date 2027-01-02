# Roles: who may know what (designed and built 2 Jan 2027)

Known solution: a queue with stateless workers (SQS and Lambda). One placement rule decides every responsibility.

## The documented rules this design follows (AWS, read 2 Jan 2027)

Sources: [Implement statelessness in functions](https://docs.aws.amazon.com/lambda/latest/operatorguide/statelessness-functions.html), [Lambda best practices](https://docs.aws.amazon.com/lambda/latest/dg/best-practices.html), [Using Lambda with SQS](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html), [SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html).

| # | Documented rule (quoted) | Here | How the client keeps it |
|---|---|---|---|
| L1 | "you should assume that the environment exists only for a single invocation" | One invocation = one test. A worker replaced by a new process before any test must behave the same. | `worker.py`: the worker holds only the test in hand (`in_hand`), set at setup and cleared at its teardown report (R0, R1) |
| L2 | "It should not rely on any existing data structures or temporary files" | Nothing from an earlier test is read | `worker.py`: `identify` reads each test's records from the store; nothing of an earlier test is read (deviations D3 and D4 below) |
| L3 | "It should commit any permanent data changes to a durable store ... before exiting" | The verdict and its record are published before the test's report ends | `worker.py`: `_publish` runs before the teardown report leaves the worker; there is no queue of unsent proofs |
| L4 | "you can take advantage of static initialization" / "you should not store any variables or data used in the function within this global scope" | Kept between tests: the store connection, the settings, the engine and its parse of the unchanging checkout. Nothing else. | `worker.py`: `__slots__` names the store, the settings, the engine and the left-out list, and nothing else between tests |
| L5 | "Don't build ad-hoc orchestration in Lambda functions." | A worker knows one test. Files, batches, counts, exit codes are the coordinator's. | `controller.py`: file proofs, collection proofs, counts and the exit code; `worker.py` has none of them |
| L6 | "functions should be designed to be idempotent" | Publishing the same verdict twice changes nothing (server rule) | `store.py`: a publish is sent once; the store makes a repeat harmless |
| L7 | "When your function successfully processes a batch, Lambda deletes its messages" / on failure "the message reappears in the queue" after the visibility timeout | Publish releases the claim. A crashed worker's claim expires and the test is unproved again. | `worker.py`: the publish releases the claim on its key; a claim taken as `unrecorded` is released just after it; after a failed publish the claim expires |
| L8 | "make sure the value of the function's expected invocation time does not exceed the Visibility Timeout" | A claim must outlast its test | `settings.py`: one length (600 s unless `TESTTORRENT_CLAIM_SECONDS`) for every test; a longer test may run twice (known limit) |
| L9 | "return them in `batchItemFailures` instead of throwing an exception" | A store error for one test affects that test only: it runs, unproved | `store.py`: a failed call gives no answer and raises nothing; `worker.py` then runs that test, unproved |

Consequence of L3 with L7: the queue of unsent proofs goes. If a publish fails the worker keeps nothing; the claim expires and the test is simply unproved, as the documented failure path says.

The grader that follows from L1, and replaces every indirect memory check: **replace the worker process before each test (one test per worker process) and compare with one long-lived worker: same requests in the same order per test, same verdicts, same reports.** If they differ, the worker relied on something that persisted.

## The rule

A fact belongs to the narrowest scope that has all of its inputs, and to no narrower one.

| Scope | Lives in | May hold |
|---|---|---|
| One test | Worker | Nothing from an earlier test. Only a cache of its unchanging input: the checkout and the job's settings. |
| One job | Controller (the pytest process that starts the workers; in a run without workers, a separate object in the same process) | What the job is doing now: files in flight, counts. Dropped when the file or the pass ends. |
| Across jobs | Store | Every durable fact: proofs, records, claims. |
| Across passes | Job command | Nothing. It repeats a pass while the exit code says work remains. |

Aggregates (a whole file passed, counts, "work remains") are derived by the owner of that scope from the store or from the stream of test reports. A narrower scope never accumulates them.

## Mapping

| Queue and Lambda | Here |
|---|---|
| Message | One test at its fingerprint |
| Queue and result table | The store (four verbs, unchanged) |
| Receive, with a visibility timeout | Ask, then claim |
| Message no longer needed | Skip by proof |
| Process | Run the test, observe what it depended on |
| Delete | Publish the verdict (this releases the claim) |
| Worker's memory between messages | None |
| "Is the batch complete?" | Asked of the results by a coordinator, never remembered by a worker |
| Coordinator | Controller |

## Worker: the lifecycle of one test, and nothing else

identify (this test's records, its current fingerprints) -> ask -> skip, or claim -> run and observe -> publish -> release the claim the publish did not cover (`unrecorded`). Each request names one test (R2). Its pytest report carries the reason (ran, by proof, held elsewhere). After the report nothing about the test remains. (built)

On a failed verdict the worker also voids its file's `<all passed>` proof: it fetches that proof's records, fingerprints them, and sends one publish with the test's failure and the failed file verdicts (sentence F8). Voiding needs only this one test's verdict, so it is part of this test's commit (L3); two requests would leave a gap in which a passed file proof stands beside a failed test and later jobs skip the file. Forming the passed file proof needs every test of the file, so it is the controller's. A publish that fails keeps nothing in the worker (sentence M4).

Not a worker's: anything about a file, a count, a collection proof, an exit code.

## Controller: the job

- Before collection: decides which files to leave out (one record and one ask per file). Unchanged.
- Collection proofs: the parallel runner's node hook gives ids after deselection and forwards no passed collection report, so a worker puts the file's fingerprint and test ids on the setup report of the file's first selected test, fixed at collection end; the controller publishes from that. A failed collection arrives as the runner's own report. A file whose tests are all deselected gets no collection proof. Without workers the controller reads pytest's collection hooks. (built)
- Consumes the report stream. Per file in flight it keeps the test ids, the file's fingerprint and, for each test ended well, its fingerprint. When every test has ended well it reads their records from the store, picks for each the one with the reported fingerprint, forms the union and its fingerprint, and publishes `path::<all passed>`. The entry is then dropped. (built)
- Counts for the printed lines and the "work remains" exit code come from the reports.

## Removed from the worker by this design

`WholeFile` (file ids and content per collected file, the running count, the union), `Recorder`, the run/skipped/held counters, publishing collection proofs from the first worker.

## Sentences (each gets a test before code)

- R0. A job run with one worker process per test sends the same requests per test, publishes the same proofs and reports the same outcomes as the same job run with one long-lived worker (rule L1).
- R1. Between two tests a worker's plugin object is unchanged, except for the caches of unchanging input named in the code.
- R2. Every request a worker sends names one test; on a failed verdict it also names the whole-file proof that contains that test.
- R3. The worker module imports the store, the record formats and the engine seam and nothing else of ours (and the job's settings). (built)
- R4. A file's `<all passed>` proof is published by the controller, from the store's records, when its last test has ended well: also when its tests ran on different workers, or some were proved by another job.
- R5. The controller's requests for this grow with files, not tests; its memory is flat in the number of files already completed.
- R6. The counts on the printed lines equal the reports the controller received.
- R7. A run without workers uses the same two objects; the worker object passes R1 there too.
- R8. After 3 consecutive failed calls a process sends nothing to the store: its tests run, unproved. (built)
- R9. 30 seconds after that it tries again. (built)
- All existing safety sentences (C, F, K, M, N) keep their assertions.

## Named deviations

1. Every worker collects and orders the files itself, because the parallel runner requires identical collection in each worker. The order is a pure function of the job name: no memory.
2. Workers keep the engine's parsed-file cache: unchanging input, grows with files, not tests.
3. D3, of rule L2: the store client's circuit breaker (R8, R9). It is about the connection, not a test; httpx offers none, and without it a down store costs a timeout per request for every test. The worker reads the flag `unreachable` only to mark its report. (built)
4. D4, of rule L2, inside the engine seam only: every 100 finished tests testmon's name memo is replaced. It bounds the engine's own cache and changes no result. (built)

## Open

- A self-skipped test has no verdict in the model (passed, failed only), so it is run by every job.
- Cost of the controller reading a file's records at completion: to be measured on the toy and against the real server before anything is claimed.

## Build notes (decided 2 Jan, so the design is complete before code)

- **What a report carries.** The reason (ran, by proof, held elsewhere) and the fingerprint the verdict was published or found under, as user properties; on the first selected test of a file also its collection header; and a mark when the store was unreachable. Nothing else crosses from worker to controller. (built)
- **Order (rule L3).** The worker publishes the verdict before the test's last report leaves it. So when the controller hears that a test ended, its record is already in the store.
- **The file proof, on the controller.** When the last test of a file has ended well the controller reads that file's records (one request, and a second when they name shared groups), picks for each test the record with the reported fingerprint (a string comparison: the record holds it under the key `""`), forms the union, asks the engine seam for its fingerprint once, and publishes. Cost grows with files. If a record is missing, nothing is published; the next job simply collects the file. (built)
- **No tallies in the worker.** The printed counts (executed, by proof, held elsewhere, store reachable) are summed by the controller from the reports. The request and byte counts leave the client's summary: the server already counts requests.
- **No queue of unsent proofs.** A failed publish is dropped; the test stays unproved and its claim expires (rule L7).
- **Release.** Publishing releases the claim on the published (test, fingerprint). A claim under `unrecorded` is released after the publish; a test that ends without a verdict to publish releases what it claimed. (built)
- **Files.** `worker.py`, `controller.py`, `decision.py`, `file_proof.py`, `records.py` (record texts and names), `store.py` (the four verbs), `settings.py`, `plugin.py` (wiring). The worker class declares its attributes with `__slots__`: the store connection, the settings, the engine, the left-out list, and the test in hand, cleared when it ends. A worker keeps no shared group, so it fetches one again per test. (built)
- **Cheap guards kept in the suite** (not a ritual before the change: the code as read already breaks them): the attribute list of the worker class is exactly the one in this page; one worker process per test equals one long-lived worker.
