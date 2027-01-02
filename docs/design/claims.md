# Claims: pick up other work when a test is already held

Status: BUILT 2 Jan (client claim, release, exit code 75, `python -m testtorrent.job`; server accepts a claim of 0 seconds as a release). Graded locally on the fake store only: two jobs, 1,000 tests: 1,002 from empty, 1,000 after an edit. Not yet graded against the real server.

Named deviations: a test with no record has no fingerprint before it runs, so its claim key is the fixed word `unrecorded`; a claim lasts 600 seconds unless `TESTTORRENT_CLAIM_SECONDS` says otherwise; publishing a verdict releases the claim on its key; a claim the publish does not cover (the `unrecorded` one) is released after it by a claim of 0 seconds.

## The same logic as Lambda + SQS
| SQS + Lambda | Here |
|---|---|
| Message | One unproved test at one fingerprint |
| Receive: the message becomes invisible to other workers | Claim granted |
| Visibility timeout: a dead worker's message reappears | The claim expires in the server |
| Delete after success | Publish the verdict |
| Delivery is at least once, so the handler is idempotent | A test may run twice; publishing the same verdict twice changes nothing |
| Workers hold nothing and poll until the queue is empty | A job holds nothing and passes until no test is held elsewhere |

## Known solution: BitTorrent, unchanged
| BitTorrent | Here |
|---|---|
| A peer does not request a block another peer is fetching | A job does not run a test another job holds |
| The request times out; the block is free again | A claim expires in the server; the test is free again |
| A peer keeps requesting until the torrent is complete | A job keeps passing until no test is left without a verdict |
| Endgame: the last blocks are requested from everyone | Not adopted by default |

## The rule
A **pass** is one ordinary pytest run. Just before each test:
1. passed -> skip by proof (as today).
2. claim it. Granted -> run, publish the verdict.
3. held by another job -> skip, reason "held elsewhere". Remember nothing.
Wire error -> run (as today).

A **job** repeats the pass, each in a new process, until a pass reports no test held elsewhere. The repeat is a small command in the client package; the pass signals "held tests remain" with its own exit code (pytest documents plugin exit codes; repeated sessions in one process are documented as not recommended).

## What a person sees
`E executed, S by proof, ... , H held elsewhere` on the job's count line, once per pass; a pass that left tests to their holders exits with code 75.

## Sentences (tests named by these, written before code)
- K1. A test held by another job is not run in this pass.
- K2. A test this job claimed is run and its verdict published.
- K3. Two jobs claiming one test: exactly one runs it.
- K4. A pass with a held test exits with the "work remains" code; with none, as plain pytest would.
- K5. The job command runs passes until one does not report held tests, and exits as that pass did. A pass with a failure ends the job with that failure: the job is already failed, so it does not wait for tests held elsewhere.
- K6. A claim whose job died is granted to the next asker after it expires.
- K7. A pass keeps no file and no list between passes.
- K8. Store unreachable: every test runs, one pass, exit as plain.

## Grader
Two jobs, 50 unproved: executed <= 52 in 5 of 5 runs (today 55 to 78). Two cold jobs, 240 unproved: executed <= 250 (today 365). Unsafe 0. Wall of each job <= today's.

## Not doing
Our own scheduler; waits or timers in the client; peer-to-peer messages; remembering skipped tests.
