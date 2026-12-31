# Client features

Each feature is one folder under `features/`. It opens with the sentence below. Its tests are named by the listed behaviours.

## peers

Keeps N peer processes busy until nothing is open. Every worker is a peer: twelve workers in one job and twelve jobs on twelve pull requests are the same thing.

A slot repeats: read the plan, claim a batch of open files nobody has started, run one ordinary `pytest <those files>` process, collect its report. When every open file is started, a slot may take a started one. The launcher merges the reports into one result and one exit code.

A peer claims a file by starting whatever is open in it: its discovery question if that is open, otherwise the bodies of its open tests. Other peers see that start, as activity on the run's event stream or as `active` in the plan, and pick another file.

A start takes a moment to reach the others. Two peers that pick the same file within that moment both run it, and the first answer wins.

The launcher pins the checkout's inputs once. A peer process is handed the pinned input and builds nothing: it opens its own run on it, and before its first test sends only what its own files read.

Pinning sends only the nodes the server lacks; on a checkout the server has mostly seen, that is the changed files.

- A peer imports only the files it runs.
- A peer starts with the environment the launcher started with.
- Pinning asks in full pages: a request for each few hundred nodes, not one for each folder.
- A file of sixty tests run a second time runs none: every answer the server names is read.
- Two peers never both start a file while another file is unstarted.
- A file already answered is imported by nobody.
- A peer that dies loses only its current batch; another peer picks it up after the lease expires.
- A peer process ends after its batch, so memory never carries from one batch to the next.
- Peer memory does not grow with the size of the suite.

Holds: the launcher holds the list of open files and N process handles. A peer process holds one batch.
Solution: pull-based work queue with the server's start as the queue; worker pool that recycles its processes; BitTorrent's piece picker and endgame.

## discover

Answers "what tests does this file contain, and what did collecting it read". Discovery is a question like any other, answered once and shared.

- A test file nobody changed is not imported.
- Two test files with the same imports share one closure node.

Reads and holds: the file being collected. Its closure is sent when the file is collected and then dropped.

## record

Notes what each test reads while it runs, using `lib/fingerprint`.

- A test that read one config key is not rerun when a sibling key changes.
- A test that took the other branch reports the newly read things with its result.
- An input is named by its slot.
- A test that looked for a name and did not find it has read that name as absent; a difference in names it never looked for changes nothing.

Holds: the reads of the test now running.

## publish

Sends each result as it happens, using `lib/wire`.

- Only a question the plan lists is started, and any other test runs unshared.
- A test finishes: its result is sent and the worker keeps nothing about it.
- The server restarts mid-run: the same numbered batch is resent and the run completes.
- The server is down for the whole run: every test runs, failures are shown, and the run says it was not shared.

Holds: the batch being sent.

## xdist

Makes `pytest -n N` share results through pytest-xdist's scheduler hook. Kept for compatibility. Every xdist worker still imports the whole suite, because xdist requires it.

- A peer's answer for a test still in the controller's queue removes it; it is never sent to a worker.
- A peer's answer for a test already on a worker changes nothing; it runs and its result is reported.
- No worker is idle while an open test is unstarted.
- The variables the runner sets for its workers are no part of what a test read.

## How it is tested

The client's tests talk to the real server running on its in-memory store. There is no second
implementation of the server's rules.

- The client sends its project key in the `X-API-Key` header.
- A finished run is completed on the server, naming the plan version it saw.
