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

### TestTorrent

TestTorrent is pytest proof sharing: a client and a server. Its flags, ini options
and environment variables keep their `testmon` and `tmnet` names for now.

The PyPI quickstart above covers local selection. For collaboration install
the Firebird build with graph API 1.2 support and check that
`python -m pytest --help` lists `--tmnet-transport`. The server must support
the same API before you switch a project.

Install the client in the environment that runs pytest. Set the TestTorrent
server's base URL in pytest configuration and provide the project key via the
`TMNET_API_KEY` environment variable.

```ini
[pytest]
tmnet_url = https://testmon.example.net
```

Use ordinary pytest arguments. The controller runs the collaborative protocol.

#### What changes under `--tmnet`

- **A test whose recorded pass applies does not run.** It is reported as skipped
  with the reason `reused by TestTorrent`, in the terminal and in JUnit XML.
- **An unchanged file is not imported**, and is reported by file, not by test,
  so that a run costs what changed rather than what exists:
  - When nothing changed, each file is one skipped case named for the file. The
    service's plan summary does not count tests, so no count is given.
  - When part changed, each unchanged file is one skipped case named for the file,
    and the selection line counts the reused tests from the plan. Only the
    questions the plan shows unfinished are read, so the cost follows the
    unfinished work, not the size of the suite.
- **What pytest does not fail a session for is a recorded answer.** An
  unconditional `skip` or `xfail` mark written in the test file, and a passing
  `xfail`, are reused like a pass; the selection line counts them.
  `--testmon-list-reused` reports a reused xfail as xfailed.
- **A conditional skip is never reused.** `skipif` and `xfail(condition)` that
  applied, `pytest.skip()`, `importorskip` and marks a hook adds depend on
  something that is not recorded, so each such test runs again, and costs one
  lease and report, on every run.
- **A failed import is an input.** A test that ran `import missing` and carried on
  is reused until that name can resolve: a file or package of that name appears in
  the checkout, or a module of that name becomes importable. Names are hashed into
  256 groups, so an unrelated new name reruns it with a chance of 1 in 256. Where
  Git ignores the missing path, the test runs every time.
- **Answers are shared across selections and reporting options.** `-m`, `-k`,
  `--deselect`, `-v`, `-q`, `-r`, `--junitxml`, `--tb`, `-x` and `--maxfail` do not
  change a test's answer, so a run reuses what another proved with different ones.
  A test that was selected out is not proven.
  A run that selects nothing (`--testmon-noselect`, or `-m`/`-k` without
  `--testmon-forceselect`) runs every test it was asked for and shares what it
  ran. A test it sees fail replaces a pass already published; this needs a server
  that leases answered questions.
- **Environment variables are not recorded inputs**, as in plain testmon. A
  recorded pass is reused when only an environment variable changed.
- **`--testmon-list-reused`** (or `TESTMON_LIST_REUSED=1`) reports every reused
  test by name instead. It reads the recorded test lists. It does not change
  what is reused.
- A file whose source shows no `def test` or `class Test` is collected even when
  nothing changed, so that pytest itself reports that there are no tests. Any
  tests it produces are skipped as reused. A file that shows one but yields none
  is still reported as reused.
- **File order under xdist differs from run to run**, so runs that start
  together work on different files and can take each other's answers. Tests
  keep their order within a file. The selection line prints the order seed,
  which comes from the run id; `--testmon-order-seed=N` or
  `TESTMON_ORDER_SEED=N` repeats an order.
  Without xdist, or without the service, pytest's own order applies.
- **The service never fails the test run.** If it cannot be reached, or keeps
  answering 5xx, 408 or 429 or timing out after a short bounded retry, pytest
  carries on by itself, one line says that the run was not published, and the
  exit code is pytest's. Tests not yet reported as reused run in the same
  session. Under xdist, a test still reused when the service fails at completion,
  after the workers have stopped, stays reused on the answer already given.
  Other 4xx answers are errors.
- **A run the service will not complete does not pass.** pytest exits 1 and the
  unfinished tests are named.
- **A reused test must still be proven at completion.** If the service refuses
  completion and no longer shows a reused test as passed, the test runs in the
  same session. Under xdist, if the workers have already stopped, the run fails
  and names the tests to run again.
- **Reuse needs API version 1.9.0 or newer** (`GET /openapi/json`), the first
  that checks the inputs below a group. Below it nothing is reused, and the
  selection line says so.

#### How tests reach xdist workers

Every worker collects the same files. The controller leases tests in windows of
128, at most 512 beyond those already handed out, and holds the queue: a worker
has only the test it is running and the next one. A test that someone else
answers while the controller holds it does not run; one already on a worker runs
and repeats the answer. A worker does not sit idle waiting for a lease: while every lease
so far has granted every test, it runs tests whose lease is still on its way,
and their results are sent once it arrives. At most 16,384 tests wait for a
lease this way. The first test reported as already answered ends it.

`--dist` keeps xdist's
[documented modes](https://pytest-xdist.readthedocs.io/en/stable/distribution.html).
Under `load` and `worksteal` any worker takes any test. Under `loadfile`,
`loadscope` and `loadgroup` a whole file, scope or group belongs to one worker,
is sent to it a test at a time, and is never split; which worker is decided when it is handed out, and the largest
go first. `--dist=each` is refused, because every worker would run every test.

Each run prints one line with the number of tests selected and reused.

Once a run is open, a request the service does not answer is sent again, unchanged,
for 60 seconds, so that a restart or a dropped connection loses no result. Set
`testtorrent_retry_seconds` in the pytest ini file to change it. After that the run
carries on by itself and says it was not published.

```sh
pytest --tmnet --tmnet-transport=v2
pytest --tmnet --tmnet-transport=v2 -n 16 --dist=loadfile
```

A configured self-hosted `tmnet_url` also selects v2 when you invoke `pytest --tmnet`.

Choose a stable, distinct `--testmon-env` label where configuration changes
the meaning of a test. Python compatibility and installed package information
are inputs in addition to this label. Select stock hosted Testmon by using
`--tmnet` without the v2 transport selector. Local `--testmon` continues to
store its state in `.testmondata`.

#### Finding a slow worker

Install the `telemetry` extra and configure your OpenTelemetry traces endpoint.
In the controller trace, `pytest.worker.collection` counts the items discovered
by one worker.

After startup, `pytest.worker.phases` groups completed reports by worker.
Compare `pytest.setup.seconds`, `pytest.call.seconds` and
`pytest.teardown.seconds` with their respective report counts. The longest
phase and case in each interval identify where to look first. Parameter values
are omitted. Workers can overlap, so summing those durations measures worker
time. A phase that is still running appears only after its report arrives.

#### What the controller establishes

The controller opens a run with an immutable input root and file-scoped
discovery goals. Discovery records actual runnable case identities. A
compatible discovery manifest can be reused on a later checkout. When the plan
summary shows nothing unresolved and nothing failed, the run completes without
reading the plan.

Tests another controller has announced are leased after the rest. Announcements
that arrive after a test's window is leased do not reorder it.
Only an accepted result can remove a pending obligation. A later failure can
reopen it before completion.

Discovery uses pytest's effective ini settings, plugin settings and command-line
overrides. Other sections of a project configuration file affect the graph
only when execution actually consumes the file.

Workers report setup, body and cleanup separately. A body result can be
published while a shared fixture remains open. A failed required teardown
fails each aggregate that consumed the fixture. When a body already has
accepted evidence and the run has acquired no resource for it, the native
plan can omit its setup and cleanup obligations.

TestTorrent captures actual project source and runtime reads. On a Git checkout,
the controller pins clean files by Git object identity and validates observed
reads against the immutable blob when needed. A changed such read binds a new
input. Installed-package records follow their own source: a module that
imports an installed package depends on that package's record.
Files in `site-packages` that no installed distribution lists, such as the hook
`uv venv` writes, a hand-written `.pth` file or `sitecustomize.py`, are
fingerprinted by content as part of the environment. A change to one reruns the
tests. A `.pth` file that holds a checkout's absolute path, and that no
distribution lists, keeps checkouts from sharing results. Unresolved ambient
inputs can accompany results from this execution as run-local evidence, which
a later run cannot use to skip work. A test failure is a result, not a
transport failure. A run whose terminal result cannot be confirmed reports
that separately from pytest's case results.

#### Client modules

The graph client is one package per responsibility. A package imports only
packages in rows below its own, and `uv run lint-imports` checks that.

| Package | Responsibility |
| --- | --- |
| `testmon.app` | The pytest plugin that composes the packages below |
| `testmon.recovery` | Stand-ins for unchanged files, and running reused tests when the service is lost |
| `testmon.scheduling` | Leasing tests, and xdist dispatch in xdist's distribution modes |
| `testmon.discovery` | Declaring the questions of what was collected |
| `testmon.run` | Opening, completing and cancelling a run |
| `testmon.plan` | The resumable plan stream and what it says about each file |
| `testmon.evidence` | Turning phase reports into published observations |
| `testmon.run_api` | The eight run-scoped API 1.2 operations |
| `testmon.import_graph` | The import-time behaviour each test depends on |
| `testmon.revision` | Checkout pinning, pytest configuration and installed packages |
| `testmon.consumption` | What a test phase read |
| `testmon.python_code` | Python definitions, observed functions and import resolution |
| `testmon.http` | Authenticated requests, pages and problem details |
| `testmon.read_guard` | Marking the client's own reads |
| `testmon.graph` | Canonical content-addressed nodes |

The client uses authenticated HTTP, bounded retries of idempotent requests,
and one SSE stream per controller. Graph exchange sends only requested
objects. Page cursors and event positions are opaque. After interruption the
controller resumes from its last applied event. It refreshes the plan if the
position has expired. Workers use the controller's run and do not fetch or
maintain their own plan.

For a development receiver implementing API 1.2, run the native smoke
from this checkout and pass a project key file.

```sh
python experiments/native_graph_smoke.py \
  --url http://127.0.0.1:56036 \
  --api-key-file /path/to/test-project-key
```

The smoke uses a temporary checkout and exercises ordinary pytest and xdist,
a branch switching between file inputs, an accepted warm manifest, and a
required shared teardown failure. It makes no application changes.

A crash does not retry the crashed item or certify the dead worker's cleanup.

Run the native worker-loss control with
`python experiments/native_recovery_smoke.py --url URL --api-key-file PATH`.

#### Measurements

**Reuse between two runs that start together** depends on the lease horizon,
the number of tests leased ahead of execution (512). Two runs of the same 2,000
tests with 500 ms bodies, 16 workers each, against a stand-in service that
answers at once and whose leases cost nothing. At most 2,000 test runs can be
reused between the two. One pair per row, load average 3 to 6.

Measured with a queue of up to 32 on each worker; it is now 2.

| `--dist` | lease horizon | worker queue | reused |
| --- | --- | --- | --- |
| `loadfile` | 512 | 32 | 1,025 (51%) |
| `load` | 512 | 32 | 777 (39%) |
| `load` | 64 | 32 | 1,411 (71%) |
| `loadfile` | 64 | 32 | 1,289 (64%) |
| `load` | 512 | 2 | 1,196 (60%), with 11 to 15 worker-seconds idle |

At 512, about 390 answers per run arrive for tests already leased; at 64, 30
to 100. A real service's leases are not free, so the horizon is unchanged
until it is measured there.

**Two cold runs started together share little** until the service accepts results
faster. A run can only reuse what the other has published. Two runs of 3,000 tests,
4 workers each, started together against an API 1.9.0 service in local containers,
a new server for each pair, one pair per row:

| Test body | Bodies run, of 6,000 | Wall | Published per run |
| --- | --- | --- | --- |
| 10 ms | 5,667 | 73 s | about 42 tests/s |
| 100 ms | 4,556 | 86 s | about 28 tests/s |

One observations request took about 0.6 s plus 7 ms per test in it, and slowed
further as the server held more results. These figures describe this server
release; they are to be measured again on the next one.

**An unchanged run**, 2,000 tests in 100 files against an API 1.9.0 service in
local containers, 8 workers, one measurement each:

| Mode | Requests | Sent | Received | Wall |
| --- | --- | --- | --- | --- |
| default | 4 | 1.6 KB | 1.1 KB | 5.2 s |
| `--testmon-list-reused` | 19 | 290 KB | 4.8 MB | 8.2 s |

#### Known limitation: pytest live logging

pytest's live logging (`--log-cli-level`) is not safe with records from
background threads, and TestTorrent uploads on background threads. Log lines can go
missing, and pytest can stop with `OSError: [Errno 9] Bad file descriptor`
([pytest#13693](https://github.com/pytest-dev/pytest/issues/13693),
[pytest#15589](https://github.com/pytest-dev/pytest/issues/15589)). Use
`--log-file` to keep a log, with `--log-file-mode=a` under xdist.
