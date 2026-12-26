<img src=https://user-images.githubusercontent.com/135344/219700265-0a9b152f-7285-4607-bbce-0c9aeddd520b.svg width=300>

This is a pytest plug-in which automatically selects and re-executes
only tests affected by recent changes. How is this possible in dynamic
language like Python and how reliable is it? Read here: [Determining
affected tests](https://testmon.org/blog/determining-affected-tests/)

## Quickstart

    pip install pytest-testmon

    # build the dependency database and save it to .testmondata
    pytest --testmon

    # change some of your code (with test coverage)

    # only run tests affected by recent changes
    pytest --testmon

To learn more about different options you can use with testmon, please
head to [testmon.org](https://testmon.org)

## Call for opensource projects: try testmon in CI with no effort or risk.

We would like to run testmon within your project, collect data and improve!
We'll prepare the PR for you and set everything up so that no tests are deselected initially.
You can start using the full functionality whenever the reliability and time savings seem right!
Please <a href="https://www.testmon.net/">SIGN UP</a> and we'll contact you shortly.


### Firebird v2 proof trial

The existing native Testmon protocol stays enabled. On a runner that has the
reviewed v2 server deployment, load `-p testmon.proof_events` and set
`TESTMON_V2_PROOF_URL`, `TESTMON_V2_PROOF_MANIFEST`, and the existing
`TMNET_API_KEY`. The manifest maps exact pytest node IDs to their full proof
input declarations. Each fact must equal its node ID and its classname and name
must match the pytest JUnit identity. The pilot supports serial pytest and xdist
with `--dist loadfile`. The xdist controller plans and publishes results once
for all its workers. CI must collect the declared nodes. Use an
explicit target and `--testmon-noselect` for that target.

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

In GitHub Actions, the xdist controller writes one `ci_testmon_startup` line
after collection. The JSON includes preparation, observation setup, selection,
worker startup and collection, and collection-sync times in seconds. It records
whether remote selection was requested and which backend actually supplied the
selection, along with the collected case count.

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

Use `git_tracked_paths` when what counts is membership in Git's index.

```python
from pathlib import Path
from testmon.file_inputs import git_tracked_paths, read_text

for dockerfile in git_tracked_paths(Path.cwd(), "Dockerfile", "**/Dockerfile"):
    validate(read_text(dockerfile))
```

Testmon tracks matching paths added to or removed from the index. The tracked
reader also records each Dockerfile's contents.
