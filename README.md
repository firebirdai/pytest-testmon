<img src=https://user-images.githubusercontent.com/135344/219700265-0a9b152f-7285-4607-bbce-0c9aeddd520b.svg width=300>

This is a pytest plug-in which automatically selects and re-executes
only tests affected by recent changes. How is this possible in dynamic
language like Python and how reliable is it? Read here: [Determining
affected tests](https://testmon.org/blog/determining-affected-tests/?ref=readme)

## Quickstart

    pip install pytest-testmon

    # build the dependency database and save it to .testmondata
    pytest --testmon

    # change some of your code (with test coverage)

    # only run tests affected by recent changes
    pytest --testmon

To learn more about different options you can use with testmon, please
head to [testmon.org](https://testmon.org/local/?ref=readme)

## CI

Millions of CI jobs use testmon to make testing more efficient. To learn how
to set it up, head to [testmon.org](https://testmon.org/ci/?ref=readme).

### Firebird v2 sessions and proofs

Run pytest with `--tmnet`, set `tmnet_url` to the deployed Firebird Testmon
server's base URL, and provide `TMNET_API_KEY`. That URL uses the Firebird
v2 session API. Leave `tmnet_url` unset to use the hosted Testmon service
with the upstream protocol.

Ordinary xdist runs using `--dist loadfile` automatically check for matching
observations as they schedule tests. The controller also reports tests already
assigned to its workers and asks about upcoming work. A fresh peer hint lets
it start with a different unassigned file. Each file keeps its worker affinity.
If every file has a peer hint, or the server can't provide one, dispatch
continues. Skipping a test still requires matching completed evidence.

A required v2 call allows 60 seconds to connect and five minutes per
response read. Optional work hints and live lookups use a separate
three-second connection. Final confirmation of reused results uses the
required call budget.

The v2 transport uses urllib3 connection pools with exponential backoff
and jitter. Required lookups, result uploads and finish calls retry temporary
HTTP failures (408, 429, 500, 502, 503 and 504). The retry budget is eight
additional attempts, including up to two read retries. The per-attempt
timeouts still apply. Peer hints use a separate connection without retries
so a slow peer cannot hold up execution.

A repeated upload sends the same JSON body, execution ID and request ID.
This requires a server that deduplicates accepted result events within
an open execution, as Firebird's Fluree server does. Registration, attribute
replacement and deletion retry connection establishment only. Authentication
failures, invalid messages and RPC faults surface to the caller.

For result uploads, Testmon splits large batches before transmission,
targeting 4 MiB per request and keeping each test and its dependencies
together. One large result may exceed the target but must fit the server's
64 MiB request limit. The client reports encoded bytes in the
`http.request.body.size` span attribute.

The controller uses the test names returned at selection when registering
new cases, avoiding a second historical lookup after collection.

#### Trace a slow pytest startup

Install `pytest-testmon[telemetry]` on the controller. The plugin uses
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` or `OTEL_EXPORTER_OTLP_ENDPOINT`
for OTLP over HTTP. The job log prints the trace ID and elapsed time as
each milestone arrives. Search for that trace ID or the GitHub run ID
(`cicd.pipeline.run.id`) in your trace viewer.

The `pytest.startup` trace covers initial configuration, dependency discovery,
Testmon initialization and selection, then worker startup, collection and
dispatch through the first reported test start. Worker intervals show when
the controller received each ready and collection message. Compare their
overlap to find the slowest worker. The `testmon.backend` attribute records
whether selection used local or remote storage. Spans omit test names,
source paths, request payloads and credentials.

#### Publish proofs for a declared manifest

On a runner publishing shared proofs, load
`-p testmon.proof_events` and set
`TESTMON_V2_PROOF_URL`, `TESTMON_V2_PROOF_MANIFEST`, and the existing
`TMNET_API_KEY`. Each manifest entry is keyed by a pytest node ID or a relative
Python test file path. For a node ID, declare `scope`, `recipe`, `revision`,
`inputs`, `fact`, `classname`, and `name`. The fact equals the node ID and the
classname and name match the pytest JUnit identity. CI must collect explicitly
declared node IDs.

A file entry declares `scope`, `recipe`, `revision`, and `inputs`. Pytest
supplies the identities of the cases it collects from that file. The declared
inputs must cover every case that can be selected from the file, including
shared fixtures, discovered resources and the execution environment. Use an
explicit node entry when its inputs differ. The client supports serial pytest
and xdist with `--dist loadfile`. The xdist controller plans and publishes
results for all its workers.

A result can be reused when the server has a verified certificate. This
controller observes joined proofs in the background. Each file stays on one
worker, and the controller sends only enough tests for xdist’s lookahead. A
proof can remove a test from the file’s undispatched remainder. Files containing
independent tests run ahead of files containing only joined tests. When xdist
reorders files, each controller shuffles similarly sized files that are fully
covered by its proof manifest. Overlapping runs can then cover different files
first. If a proof is still missing at dispatch, the worker runs the test. A
controller publishes an owned result after setup, call, and teardown pass
and every shared fixture used by the test has closed successfully.
After a joined test passes, the publisher
can request a backup claim for its planned fingerprint and publish the result.
The worker does not wait for that request. Serial pytest can also request a
speculative claim at test setup.

After an interrupted watch, the controller reconnects with the fingerprints
it still needs. The server starts each watch from current evidence, so a proof
published during the gap can still save a test that is waiting to be dispatched.
Repeated reports for the same fingerprint are delivered to the scheduler once.

If planning is unavailable, the tests remain runnable. A failed managed test
is reported so the server can withdraw its proof. Before returning success,
the controller reconfirms the fingerprints it skipped. A missing, withdrawn or
unverifiable result fails the run, and the optional proof receipt lists those
node IDs under `invalidated`.

The trial can use `python -m testmon.proof_runner --junit results.xml --` followed
by its normal pytest options and targets. The launcher loads the proof plugin
and, if this was the sole reason for failure, runs only the invalidated tests
with the original pytest options and shared reuse disabled. The final JUnit
includes the original results and the rerun. A skipped or missing rerun, or a
failure elsewhere in the combined report, keeps the command red.
Successful reruns also appear under `repaired` in the
optional receipt. The rerun leaves native Testmon history alone because it
collects only the requested nodes.

For ordinary PR consumers using a linked publisher project, set
`TESTMON_V2_PROOF_SOURCE=published`. This uses the existing Testmon project key
for lookup and watching, and sends no claim or certification requests. The
publisher keeps its own key. The manifest producer is responsible for listing
every input. The runner logs `ci_testmon_proof_usage` with counts for initial
reuse, later reuse, invalidations, repairs, and the final exit code.

### Track a file read outside Python coverage

Tests on the Firebird client can import the following reader to include a
repository file in the current test's selection inputs:

```python
from testmon.file_inputs import read_text

workflow = read_text(".github/workflows/ci.yml")
```

Testmon records the file's bytes and checks them on the next run. A file that
was missing is treated as a different input from an empty file. Reads outside
the checkout and reads that return different content within a test keep that
test eligible to run. This reader covers the file it reads. Directory discovery
and reads by subprocesses still need their own input tracking.

Use the matching directory reader when a test discovers inputs by filename:

```python
from testmon.file_inputs import glob_paths, read_text

for workflow in glob_paths(".github/workflows", "*.yml"):
    validate(read_text(workflow))
```

The glob tracks matching direct members and their file kinds. Unrelated names
do not change the selection input. Explicit reads during a pytest collector
also become inputs to the cases it collects. That lets Testmon revisit a
collector when a new file can add a parameterized case. Reads made by a
subprocess still need separate tracking.

For an inventory defined by Git's index, use `git_tracked_paths` with the
pathspecs your check uses:

```python
from pathlib import Path
from testmon.file_inputs import git_tracked_paths, read_text

for dockerfile in git_tracked_paths(Path.cwd(), "Dockerfile", "**/Dockerfile"):
    validate(read_text(dockerfile))
```

Adding or removing a matching tracked path changes the inventory input.
Untracked paths leave it unchanged. Use `read_text` for the contents of each
returned file.

### Collaborative results with xdist

When remote Testmon selection is active and pytest uses xdist's
`--dist loadfile`, the controller checks upcoming tests for completed results
from other live sessions. It matches observed inputs, keeps each file on one
worker, and runs ready work without waiting for another session. Reuse does
not require a runner profile or a second collection. An explicit full run
continues to execute all selected pytest items. Tests restored by collection
hooks and tests carrying `# testmon: always-run` execute even when a result
matches. Observed checkout file reads and directory listings enter the graph.
An observed subprocess, connection, or untracked external read during
execution leaves the result incomplete for reuse.

Workers release coverage and import data after xdist sends each report.
If a shared fixture is still open, the controller writes the waiting result
to a compressed temporary file. It reads results back in batches after
teardown and closes the file when the backlog drains or pytest exits.
The controller uses an unnamed SQLite scratch file so it can recycle space
for each released record. Only the server stores reusable history.

In ordinary live v2 sessions, Python and the pytest runner and plugin
versions identify the environment. Testmon tracks application packages as
inputs to the tests that use them. The controller hashes the resolved
top-level package, including native extensions and data files, and includes
the versions of its declared dependencies. It also checks for missing
optional imports. An explicit `--testmon-env` still separates histories, so
use a stable value across compatible installations. Sessions without live
capture keep the installed-package list in their environment key.

Testmon follows imports in covered code, including shared fixtures and
literal calls to `import_module`. A dynamic import with an unresolved name
prevents reuse. Use `# testmon: always-run` for tests that depend on custom
loaders, undeclared dependencies accessed only inside third-party code, or
external state read by native code. Workers must use the controller's
installation.

For live v2 sessions over directories with local xdist workers, Testmon assigns each file to
one worker for collection and execution. It combines the workers' collections
before scheduling tests. A replacement worker recollects its predecessor's
files and finishes the remaining tests. Pytest retains the worker crash in its
results. Collection hooks see the files assigned to their worker. Targeted
file or test invocations keep standard xdist collection.

Package inputs include imports referenced by collection hooks in the test
module and its ancestor conftest files. For example, changing an installed
list used by `pytest_generate_tests` can introduce a new failing case.
The new input policy starts a fresh history once because old observations
lack these edges. Later library upgrades use the recorded dependencies.

A complete collection stores a digest of each test file and its discovered
test IDs in the project's existing session attributes. Later checkouts can
skip importing the file when the digest matches, the dependency graph is
unchanged and every known case is stable. A new file still goes through
pytest. Missing discovery metadata causes collection. A concurrent writer
can replace the latest digest and cost a later run a cache hit.

A shared fixture can keep a result pending until its finalizer runs. The
controller shares identical dependency records, releases finalizer inputs
when no test needs them and publishes at most 250 results per batch.

The controller confirms results skipped through the live lookup before
reporting success. Testmon records passes for reuse once pytest has reported
their setup, call, teardown, and shared fixture finalizers.
