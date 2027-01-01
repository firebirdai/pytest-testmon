# What each operation costs

This table is a promise. A test asserts each row. A row that says "the whole run" or "all history" is a defect and is listed under the table.

| Operation | Reads | Writes | Memory |
|---|---|---|---|
| Open a run | The offered root and the nodes on changed paths | Those nodes, one run record | One request |
| Exchange | The names offered | The missing nodes | One request |
| Ask | The questions asked | The same | One request |
| Start | One question | One start record | One request |
| Report a batch | The questions in the batch and their dependents | The same, plus one event per live run affected | One request |
| Read the plan | One page of the plan | Nothing | One request |
| Follow | Events after the reader's cursor | Nothing | At most 256 events per live run |
| Close | One run record | The same | One request |
| Retain | Everything reachable from live roots | A copy of what is reachable | Bounded by the page being copied |

Client:

| Operation | Reads | Memory |
|---|---|---|
| Launcher | The checkout once, to pin it; the plan's open files | The pinned nodes while sending them, then the open file list and N process handles |
| Peer process | One batch of files and what they read; the rest of the checkout by the pinned name | One batch |
| Fingerprint | The reads of the running test | One test |
| Publish | One batch of results | One batch |

Pinning sends only the nodes the server lacks; on a checkout the server has mostly seen, that is the changed files.

## Known defects against this table

| Row | Today | Scenario that fails |
|---|---|---|
| Read the plan, for an idle run | Reads every entry recorded since it last looked | Ten times the unrelated history: planning an unchanged run stays within budget |
| Retain | Not run by the server | Retention after a run closes: reachable answers are kept, the rest physically removed |
| Report a batch | Per-batch bytes still rise with run size: 8.7 MB at 500 tests, 21.6 MB at 10,000 | 16 runs at once: memory grows with work in flight |
| Fluree | One run of 3,000 tests reaches the 4 GiB limit | 16 runs at once |
| Client under `-n` | Every worker imports the whole suite; collection takes 335 s against 43 s | Peer memory does not grow with the size of the suite |
