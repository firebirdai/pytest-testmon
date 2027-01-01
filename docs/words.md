# The domain's words: names and output must show the insight

Owner, verbatim: "we have to align with the domain and the core insight - the aha should show what is happening". / "A test is a question over a versioned graph of facts. A test execution is merely one way to establish an answer." / "Creating Root B should require storing W and the changed references. X and Y already exist." / "adding another 100 PRs with substantially overlapping dependency graphs costs approximately the sum of their distinct changes and genuinely new work." / "why is the verb 'write' and not 'ensure' given the thesis is that most prs change only a small part of the graph"

## The only words (server, client, docs, wire, logs, test names)
| Word | Meaning | Never |
|---|---|---|
| fact / node | something true forever, named by its content | object, blob, record (for nodes), entry |
| root | one project state: a tree of facts | revision, snapshot, commit, checkout |
| held / missing | the server has this fact, or not | exists, stored, cached, uploaded |
| ensure | make sure facts are held; costs only what was missing | add, write, save, put, upload, publish, store, insert |
| question | what a test, set-up, clean-up, split or bind asks | job, task, item |
| answer | an outcome plus what was consumed to get it | result, record, observation (keep `observation` only where the wire already names the node kind) |
| consumed | what establishing an answer read | deps, inputs, tracked |
| holds (an answer holds under a root) | every fact it consumed is the same in that root | valid, fresh, cache hit |
| found / asked | an answer that holds was found, or the question must be asked by running | hit, miss, skip, deselect |
| change (a fact on a run, plan or start) | retract and assert only what changes, under its guard | save, update record, overwrite |

## Every operation shows held against new (this is the insight, made visible)
- ensure replies: `{held: N, new: M}` and nothing else needed by the caller; server log line per request the same.
- opening a run: `root: 13,496 facts held, 4 new`.
- the plan: `questions: 56,990 found, 10 to ask`.
- the client's last line: `N found, M asked (K facts new of T)`; never "passed" for a test that did not run, never "answered earlier" for one that ran.
- metrics: facts held, facts new per run, questions found, questions asked. A run whose `new` and `asked` do not follow its change is the bug, visible without a profiler.

## Test for a name
Read the verb aloud against the thesis: would it be right if 99% were already held? `write` fails; `ensure` passes.
