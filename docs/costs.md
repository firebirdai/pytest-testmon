# What it costs

Work follows the change. It never follows the size of the suite, the number of pull requests or
the age of the history.

## How the numbers are counted

Every run prints them as its last line:

```text
testtorrent: computed 204 questions, bound 3 names, sent 1,118 nodes, 41 requests
```

**Questions computed** is the number of answers this run produced and published, bind answers not
included. **Names bound** is the number of names it [bound](graph.md#names-and-content): environment names,
packages, left-out files that were read, and paths under left-out directories. **Nodes sent** is the number of nodes it uploaded. **Requests** is the number of requests it
made. A run with nothing left to do, nothing failed and no outside name makes three: one opens the
run, one asks what is left, one ends the run. Binding names adds five: fetch the bind questions, start
them, send their answers, record them and ask again. Each bound name sends two nodes: its answer and
its observation. A cost is checked on that line, as a person reads it. See
[the conversation](conversation.md).

## Stored bytes

Retention is the server's: it removes what nothing reaches on a schedule of its own and reports
stored bytes and removed nodes on its metrics. The server's documentation and tests own it, and
the client has no test of it. See [what is kept](graph.md#what-is-kept).

## The events

| Event | Questions computed | Nodes sent | How it is counted |
|---|---|---|---|
| First run ever | every question, once across all runs taking part | every node, once | When two runs start together on an empty project, the sum of their last lines counts no question and no node twice, apart from the duplicates a busy worker is allowed. |
| The same files again | none; `bound N names` | the bind answers, two nodes a name | When a directory whose every test passed is run again with 3 outside names, the last line is exactly `testtorrent: computed 0 questions, bound 3 names, sent 6 nodes, 8 requests`. |
| A left-out file written again with the same bytes | none; `bound N names` | the bind answers, two nodes a name | When `env_example.txt` is copied to a left-out `.env` that a test reads and the suite is run twice, the second run computes 0 questions. |
| One function edited | the split of its file; the calls that executed that name | that file's split and the path to the root | When one function is edited and the suite is run, the last line counts one split and the calls of the tests that execute it. |
| One function edited, behaviour of its file's other names unchanged | nothing else | nothing else | When one function of a file is edited, the run reports a test that executes only the other names in that file as answered earlier. |
| A module's import-time read changed | that import; the imports above it whose consumed values changed; the questions that consume them | those answers | When a file that a module reads as it is imported is changed, the last line counts that import and its consumers, and every other test is answered earlier. |
| One package upgraded | the questions that loaded it | the bind answer and those answers | When one installed distribution is upgraded, only the tests that loaded it run and the last line counts them. |
| A run killed before its clean-ups, then run again | the set-ups of those clean-ups, the calls left with no clean-up result, and those clean-ups | those answers | When a run is killed after its calls end and before its session fixture's clean-up and the suite is run again, the last line counts those calls, the set-up and the clean-up. |
| A test added to a file | that file's discovery; the new call | those answers | When one test is added to a file, the last line counts one split, one discovery and the new call, and no other test runs. |
| Making the root, in every run | none | none | No line counts it. Making the root reads every file the root holds, 0.9 seconds for ten thousand files: the one cost that follows the directory's size. |
| Ten times more unrelated history | nothing | nothing | When ten times as much unrelated work has been run in the project and the same directory is run again, its last line equals that of an unchanged run. |

Real work takes real time. A cold graph for sixty thousand tests is large. The claim is that no
part of it is done twice.

The duplicates a busy worker is allowed, between two runs that start together on one test file,
are at most 4 questions: the file's split, its discovery and the first test, which both take before
either has heard of the other, and the last test, which the run that finishes first runs again.
