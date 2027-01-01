# The TestTorrent client, from first principles

A test is a question over a versioned graph of facts. Running it is one way to establish an answer.
The client is a swarm of peers: it finds the answers already held and asks only the rest.
It is BitTorrent with parts removed and nothing added ([the mapping](../MAPPING.md)).

## 1. The model in ten lines

1. A **root** is one project state: a tree of facts naming every file, directory listing and their content.
2. A **fact** is true forever and named by its content. The client **ensures** facts: only missing ones travel.
3. A **question** is one test. Its name does not change when what it consumes does.
4. An **answer** is an outcome plus what was **consumed** to get it.
5. An answer **holds** under a root when every fact it consumed is the same in that root. Its outcome is then
   trusted without asking: that is the work saved. The only risk is an incomplete fingerprint of what was
   consumed, never the trust itself. The server decides what holds; the client never does.
6. A **peer** is one prover process with its own run. It finds, picks, answers, reports and leaves.
7. The **swarm** is every live peer whose root shares questions, on one machine or across PRs. Peers never talk to
   each other: they meet only at the server.
8. A peer needs no earlier peer's memory or disk. If it dies, nothing it reported is lost and anyone may ask the rest.
9. Duplicate work is allowed. Waiting behind another peer's start is not.
10. Apart from the ids of what it asked, nothing a peer holds grows with the project.

Two processes are **not peers**. The **ensure step** runs once for each copy of the project, before any peer: it
builds the root and the goals, ensures them, and exits. It is the only part that reads the whole project, streaming. The **parent** starts one peer for each processor core,
waits for them and prints. It holds their exit codes and counts.

## 2. The swarm and the prover

The swarm's loop, what it holds and what it asks are in the swarm's `docs/swarm.md` and `docs/prover-protocol.md`.
A prover lists a file's tests (`collect`), runs the asked tests of one file once (`ask_piece`) and names each
file's current blocks (`blocks`). It has no discovery, split, set-up or clean-up question.

## 5. What "consumed" means

**Consumed is every fact that, had it been different, could have changed the answer. That includes what was looked
for and not found.** A peer shares an answer only if its observer saw all of it.

**The one rule:** if something consumed cannot be observed reliably, the answer is not shared, the question is asked
every time, and the user is told how many and why.
**An answer whose consumption was not fully observed is never shared**: it is not reported at all.

**Sharing requires the file trace.** A run without one (no permission, unsupported system) asks every question,
shares nothing, sends nothing and says so: pytest runs the tests as it always does.

Two watchers, both of which only watch:
- **The operating system's file trace** of the answering process and every thread and process it creates. Python's
  audit events are not enough: they have no event for `stat` or for reading the environment
  ([audit events](https://docs.python.org/3/library/audit_events.html)), so an existence check would go unseen.
- **The interpreter's monitoring** (`sys.monitoring`, 3.12+): which functions ran and which environment names were asked for.

| Consumed | Observed | How, or why not |
|---|---|---|
| File content | precisely | file trace |
| One function; the module without function bodies | precisely | testmon's blocks |
| A configuration key | no: the whole file | file trace |
| A path looked for and absent | precisely | file trace; bound as absent |
| Directory listing | precisely | file trace; a new file or override changes it |
| Environment name read from Python | precisely | monitoring of the standard library's own read |
| Locale and time zone, also when native code reads them | precisely | always bound |
| Whole environment listed through `os.environ`; environment read by a child program | **rule** | not observable |
| Environment read by native code | as the whole environment | which names it read is not observable |
| Installed packages; interpreter, system files and platform | precisely | every answer binds the installed distributions and the interpreter; a system file read is bound by its content |
| All installed packages listed (entry points) | precisely | the listing of the package directories |
| Files read by a subprocess or thread | precisely | file trace follows them. A subprocess also reads environment unseen: **rule** |
| Thread or process still running when the test ends | its reads so far | what it reads later decides no outcome |
| A process the trace does not follow | **rule** | its reads are unseen |
| File outside the root that the question did not create | **rule** | no fact names it |
| Network, or a service (a database too) the run did not start | **rule** | no fact names it |
| Clock, randomness, a file's times | not consumed | a stated hole: logging and imports read them everywhere |

System calls that name no file (host name, user id, processor count) are the other stated hole.

Two more rules:
- **Watching never replaces or modifies an object that code outside the plugin can see.** No wrapped `open`,
  no swapped `os.environ`, no patched import.
- **A found question is never reported as passed, and an asked one never as found.** A found test produces no
  pytest test report. A test that ran reports its own outcome, even if a peer's answer landed first.

## 6. What the user sees

```text
root: 13,496 facts held, 4 new
questions: 56,990 found, 10 to ask
FAILED tests/test_plan.py::test_open  (found: failed under this root)
not shared: 3 (2 network, 1 subprocess environment)
56,990 found, 10 asked (31 facts new of 13,531)
```

- A found failure is printed with the report text of its answer, and fails the invocation.
- `held` is what the server already had of the facts this invocation named, `new` what it added, both as
  the server's replies count them. A second run prints every fact of the root and goals as held.
- `found` is all questions minus those this invocation asked. Duplicate starts are shown when there are any.
- The parent fails the invocation if a peer exits without a completion or release receipt, if a report was refused,
  or if `asked` does not equal `shared + not shared (with reasons)`. **It names the peer, the question and the reason.**
  A peer therefore cannot share nothing quietly.
- **Two answers to one question under the same consumed facts that disagree are detected and reported.** The peer
  compares when its report is superseded (the receipt names the standing answer) and when it hears an answer to a
  question it asked. A duplicate that fails while the standing answer passes fails the invocation and is named a
  disagreement.
- With another runner asked for (`-n`), the run stops and says to drop it: the peers are the parallelism.

## 7. Costs at real size (13,500 files, 57,000 tests, 16 peers)

Orders of magnitude the design must meet; none is measured.
| | Cold root | Unchanged root | One changed file |
|---|---|---|---|
| Ensure requests (once, not per peer) | tens | 1–2 | about 4 |
| Facts sent | about 20,000 (files, listings, pages, goals) | 0 for the root | a few, plus changed goals |
| Requests per peer | about 1,000 (a few per piece) | under 10 | tens |
| Facts sent per peer | in proportion to its answers | its bind answers only | binds plus its answers |
| Memory per peer beyond Python and the project's imports | a few MB | a few MB | a few MB |
| Time to first question worked | under 10 s | none to work; done in seconds | a few seconds |

Why:
- **Cold** must hash every file once; that is seconds, and it happens once. Everything after is the project's own test time.
- **Unchanged** opens its run already active and reads an empty plan. Any cost that grows with the suite here is a bug.
- **One file** walks one path of the root, asks `blocks` for that file, and asks only the affected tests.
  With fewer open questions than peers it is endgame at once, and duplicates are the price of not waiting.

Bounds the size tests hold: 13,500 files, 4,500 of them test files with 57,000 tests; "tens" is at most 100; "a few"
facts at most 10 per changed file; "about 1,000" at most 2,000; "a few MB" at most 16; "seconds" at most 10.


## 8. What the server's contract does not yet give

Each is raised with the server, never worked around. The choices behind this page are in `DECISIONS.md`.

1. **A have that retires a question.** A passed call stays open to other runs until its maker cleans up, possibly
   at the end of its session. Needed: "answered, waiting on another run's clean-up". Without it other peers ask it again.
2. **A question asked but not shared.** No report says "settled, do not share", so the run cannot complete. Needed: a
   report that settles it for the runs of this invocation and that no later run finds. Without it each peer asks it,
   releases its run, and a project with such a question may keep no graph on its line.
3. **Binds across peers.** Bind answers count for one run, so 16 peers send equal binds and an unchanged root still gets
   new facts. Needed: `PUT /v2/runs/{run}` naming an earlier run of the same invocation whose binds it takes.
4. **The answer a report stood over.** An `applied` receipt does not name the answer it replaced, so a disagreement
   with an answer not yet heard goes unseen. Needed: the replaced answer in the receipt.
5. **Memory.** `docs/server.md` says one run of 3,000 tests reaches 4 GiB. Needed before the size tests can pass.
