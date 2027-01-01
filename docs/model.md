# The TestTorrent client, from first principles

A test is a question over a versioned graph of facts. Running it is one way to establish an answer.
The client is a swarm of peers: it finds the answers already held and asks only the rest.
It is BitTorrent with parts removed and nothing added ([the mapping](../MAPPING.md)).

## 1. The model in ten lines

1. A **root** is one project state: a tree of facts naming every file, directory listing and their content.
2. A **fact** is true forever and named by its content. The client **ensures** facts: only missing ones travel.
3. A **question** is what discovery, a split, a bind, a set-up, a call or a clean-up asks. Its name does not change when what it consumes does.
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

## 2. A peer's life: the BitTorrent loop

A peer **reads** one plan page at a time: at most 1,000 questions. It **works** one piece at a time.
A **piece** is the open questions of one test file that the page lists, or that a discovery the peer has just
answered found. They share an import. A **block** is one question.

| Step | BitTorrent idea | What the peer does | Server request |
|---|---|---|---|
| Ensure the root | metainfo, Merkle tree (BEP 52) | Ensure step, not the peer: open its own run with the root and goals ids, then ask about the root id, walk down only under missing ids, send missing facts children first | `PUT /v2/runs/{run}`, `POST …/exchanges` |
| Join the swarm | tracker announce | Open its own run with the root and goals ids | `PUT /v2/runs/{run}` |
| Bind outside names | handshake: say what you have | Answer each bind the plan lists: environment names, package versions, withheld files | `bind.process`: start, exchange, report |
| Read the bitfield | bitfield | Read what is left, one page at a time, each page once | `GET …/plan?state=remaining&limit=…` |
| Hear haves | `have` | Drop answered questions from the page and piece in hand | `GET …/events` |
| Pick | random first piece; strict priority | Fetch the page's question facts; take a random file nobody is on; finish it before taking another | `want` |
| Announce | `request` | Start the piece's questions. `already answered` means drop it, unless the plan still lists it open | `PUT …/attempts/{batch}` |
| Answer | download a block | Discover, set up, call, clean up. Each is its own question | none |
| Share | `have` | As each answer that may be shared lands: ensure its facts, then report. Batch only what is already waiting | `exchanges`, `PUT …/observations/{batch}` |
| Endgame | endgame mode | When every open question has been started, start one anyway. The first answer retires it for everyone; which of two stands on record is the server's (highest-numbered start) | same |
| Leave | seeder leaves, pieces stay | Clean up what it set up, report it, complete the run or release it. Answers stay | `PUT …/completion`, `DELETE /v2/runs/{run}` |

Rules of the loop:
- **Haves are hints; the start is the check.** A have that never arrives costs at most a duplicate start.
- A feed that fell behind (`410`, or a `reset` event) is not a reason to read the plan again. The peer takes a new
  `eventCursor` from a page of one and goes on. **No page is read twice to refresh.**
- When its pages are used up and questions are still open, a peer reads what is left again.
- A clean-up covers only the calls its own run made. **A call that has an answer no clean-up covers is still open**,
  as the server lists it. A peer asks it last, when nothing else is left. So if a peer dies before cleaning up,
  those calls are open again and another peer asks them.
- A peer asks a question at most once. It leaves when every question still open is one it asked.
- A peer completes its run. If the server refuses because questions it asked are still open there (not shared, or
  another answer not yet cleaned up), it releases the run instead. Its own outcomes are its verdict.

### Discovery is a proof like any other

The **goals** are one discovery question per test file. A discovery consumes the file's module-level part,
the `conftest.py` files and configuration keys it read, the packages it loaded and the listings it looked in.
Its answer is the file's questions. A body edit leaves the discovery held. A changed or new file asks only the
discoveries that consumed it. The swarm discovers a cold project together, one file per piece.

### What the client calls things on the wire

- Its rules are `testtorrent.discover`, `testtorrent.setup`, `testtorrent.call` and `testtorrent.cleanup`, version 1.
  A question's parameters name its test file. A change to what a rule means raises its version.
- No set-up answer says `fixturePolicy: pure`, so every set-up is established in the peer that needs it.
- The root leaves `.git` out and marks what version control ignores as withheld.
- Every answer binds the interpreter (`package:cpython`) and the platform (`env:TESTTORRENT_PLATFORM`: system,
  architecture, C library, zone file). Locale and time zone are always bound (`LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`).
- A run's `environment` is a label for people: system, architecture, Python version. No answer depends on it.
- Every run names the branch as its kept line (`keep`), and no `base`.

### Where answering happens

From the swarm's view a peer is one run. Inside it, answering uses short-lived children so that nothing leaks:

- A **holder** has the session set-ups. It forks a **piece holder** for one file: import and file-level set-ups.
- The piece holder forks a child for **each call**. The child reports what it consumed and exits.
- A child's consumed is what it inherited from its holders plus what it read itself.
- A piece holder exits with its piece.
- A piece holder starts from a holder that has imported no other test file, so import order follows only what was consumed.
- Calls fork after imports. A set-up that opens connections or threads runs inside the call's child.

**A process that has run a call never runs another**, so no patched value, global or imported module reaches a later test.

## 3. What a peer holds

| Thing | Bound | Comes from |
|---|---|---|
| Run id, root id, goals id, digest key, event cursor, batch numbers | constant | ensure step, open reply |
| One plan page and the question facts it names | one page: at most 1,000 | `plan`, `want`, thinned by haves |
| The piece being worked | one file's questions | the page, or its own discovery |
| Imported modules and set-ups of the piece | per file it works on; gone with the piece | the project |
| Session set-ups | what its own calls required | the project |
| Consumed names of the question in hand | per question | watching |
| The id of each question it asked | 32 bytes for each | itself |
| The answer id of each call awaiting clean-up (for `covers`) | 32 bytes for each | report receipts |
| Bind answers | per outside name the plan asks for | the machine |
| Counts: asked, shared, not shared by reason | constant | itself |

A peer holds **no root, no goals list, no whole plan, no index of tests or names**. It reads the files it imports
and runs, and never hashes a file it did not consume.

## 4. The client's verbs

| Verb | Asks or ensures | Cost when 99% is held |
|---|---|---|
| **ensure** | these facts are held | 1 request if nothing changed; about 4 if one file did; only new facts travel |
| **open** | which questions hold under this root | 1 request; the server decides only consumers of changed names |
| **bind** | what this machine has for a name outside the root | one question per distinct outside name used |
| **read** | what is left | pages in proportion to what is left and failed, not to the suite |
| **hear** | what peers have answered | one stream; nothing when nothing is answered |
| **start** | tell peers; learn whether it is already answered | per question asked only |
| **ensure, then report** | the consumed facts and answer are held; the question is answered | per question asked only; shared groups of names travel once |
| **complete** | nothing required is left | 1 request, repeated only if a peer changed the plan meanwhile |
| **release** | nothing: this run will not be completed | 1 request |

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
| One function; the module without function bodies | precisely | monitoring; split question. Below 3.12: the whole file |
| A configuration key | precisely for the keys pytest itself reads; otherwise the whole file | split question |
| A path looked for and absent | precisely | file trace; bound as absent |
| Directory listing | precisely | file trace; a new file or override changes it |
| Environment name read from Python | precisely | monitoring of the standard library's own read |
| Locale and time zone, also when native code reads them | precisely | always bound |
| Whole environment listed; environment read by a child program, or by native code where detected | **rule** | not observable |
| Package version; interpreter and platform | precisely | file trace maps a file to its distribution; interpreter and platform bound by every answer |
| All installed packages listed (entry points) | precisely | the listing of the package directories |
| Files read by a subprocess or thread | precisely | file trace follows them. A subprocess also reads environment unseen: **rule** |
| Thread or process still alive when the answer closes | **rule** | it may still read |
| File outside the root that the question did not create | **rule** | no fact names it |
| Network, or a service (a database too) the run did not start | **rule** | no fact names it |
| Another question's answer | precisely | `answer:<question id>` |
| Clock, randomness, a file's times | not consumed | a stated hole: logging and imports read them everywhere |

Native code that reads any other environment name without being detected is the other stated hole.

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
- **One file** walks one path of the root, asks one split if a test read a part, and asks only the affected questions.
  With fewer open questions than peers it is endgame at once, and duplicates are the price of not waiting.

Bounds the size tests hold: 13,500 files, 4,500 of them test files with 57,000 tests; "tens" is at most 100; "a few"
facts at most 10 per changed file; "about 1,000" at most 2,000; "a few MB" at most 16; "seconds" at most 10.


## 8. What the server's contract does not yet give

Each is raised with the server, never worked around. The choices behind this page are in `DECISIONS.md`.

1. **A random piece.** `GET /v2/runs/{run}/plan?state=remaining&limit=N` pages from the start, by an opaque cursor,
   in question order. Needed: a starting point (`from=<question id prefix>`, wrapping), and an order that keeps one
   file's questions together. Without them 16 cold peers collide on page one, and a file spread over pages is
   imported once per page.
2. **A have that retires a question.** A passed call stays open to other runs until its maker cleans up, possibly
   at the end of its session. Needed: "answered, waiting on another run's clean-up". Without it other peers ask it again.
3. **A question asked but not shared.** No report says "settled, do not share", so the run cannot complete. Needed: a
   report that settles it for the runs of this invocation and that no later run finds. Without it each peer asks it,
   releases its run, and a project with such a question may keep no graph on its line.
4. **Binds across peers.** Bind answers count for one run, so 16 peers send equal binds and an unchanged root still gets
   new facts. Needed: `PUT /v2/runs/{run}` naming an earlier run of the same invocation whose binds it takes.
5. **Ensure replies.** The exchange reply is `need`, `accepted`, `object`, not `{held, new}`. The ensure step counts
   `new` from what it sent; another peer's concurrent send can make that slightly high.
6. **The name of a function part.** The docs give `python-function:<name>` for split roles, not the dependency slot
   (`python-function:<file>:<name>`), nor a name for the module without its function bodies. Both need to be in the contract.
7. **The answer a report stood over.** An `applied` receipt does not name the answer it replaced, so a disagreement
   with an answer not yet heard goes unseen. Needed: the replaced answer in the receipt.
8. **Memory.** `docs/server.md` says one run of 3,000 tests reaches 4 GiB. Needed before the size tests can pass.
