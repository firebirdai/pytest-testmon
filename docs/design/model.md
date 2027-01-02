# TestTorrent: the model

## 1. Promise (what a user sees)

- A test runs only when something it depends on has changed since it last passed. A failed test always runs.
- Jobs share proofs while they run. A result one job publishes is used by another job seconds later.
- The repository under test holds no orchestration. It gets one dependency.
- Every decision can be explained: proved by which proof, or unproved by which changed node.
- Every selection limit is named and measured. An unnamed miss is a bug.
- Faults in the tests (shared state, per-test processes, wide setup) are reported, never worked around.

## 2. Things

| Thing | Is | Named by | Changes? |
|---|---|---|---|
| Node | A piece a test can depend on | Its name | Never |
| Version | A node at one content | Name + content hash | Never; stored once |
| Edge | This version refers to that node | Part of the version | Never |
| Group | Versions that were seen together | Hash of its members | Never |
| Fingerprint | What one run of a test depended on, at one rung | Hash of its members (versions and groups) | Never |
| Proof | Test + fingerprint + verdict | Those, in the store's order | Never; more are added |
| State | What a job has checked out | Not stored; sent | n/a |

Node kinds, coarse to fine: file (module-level code) and function body (built); directory listing, data file, environment (built); module-level name (rung 3).
Not things: commits, branches, PRs, runs that own data, per-test lists of names.

## 3. Rules

1. Everything stored is immutable and named by content. The only storing verb is ensure.
2. A change adds only the versions it made and what follows from them.
3. A fingerprint points at versions and groups. It never copies a list.
4. Only verdicts have history. For one test and fingerprint: failed if ANY failed verdict is held; passed only if every verdict held is passed; unknown if none. The order in which verdicts arrive never changes the answer. A pass and a fail at one fingerprint is a flaky test: it runs every time until its inputs change, and it is reported.
5. A proof is current when every version it points at is the state's version of that node.
6. A test is skipped only on a current pass at a TRUSTED rung. Any current fail at any rung makes it run.
7. A run that started a process has no fingerprint. Reported with the reason.
8. The store does not know what a node means.
9. Membership comes from observation. Source text (import lines) may group members, never add or remove them.
10. An empty or unknown fingerprint is never a pass.
11. A directory listing made by project code is a node whose content is the sorted names.
12. Group members are added with the store's add-only write. Verdicts are single-valued with history.

## 4. Selection is adopted, not ours
What a test depended on, and whether that is unchanged today, is decided by pytest-testmon 2.4.3b4, used as it is behind one file (`selection_testmon.py`, the only file that imports it). It gives name-level grain: an unused new function re-runs nothing. Its limits are ours by adoption: code only shared setup loads; a value cached by an earlier test; a script run as a child process; a `.py` file added to a listed directory; CRC32 block checksums; private internals of a pre-release. Rules 7, 9 and 11 above describe our earlier engine and do not hold for the adopted one: they are kept as history of what was tried. Swapping the engine means replacing that one file; the store, the contract and the rest of the client do not change.

## 5. Verbs as built
- `ask`: (test, fingerprint) -> passed | failed | unknown. Rule 4 decides.
- `publish`: finished verdicts with their record. Repeating one adds nothing.
- `records`: the stored records of a test (its observation; for `path::<collected>`, the file's test ids).
- `claim`: a job holds a test while it runs it, and releases it with a claim of 0 seconds when the test ends; another job leaves a held test alone (claims.md).

## 10. Not built
Full-suite validation (in progress on 2 Jan 2027). Telemetry out (flaky tests, unfingerprinted tests, bytes and requests per job). `why` explanations. Versions, edges and groups held in the ledger with the store answering from a job's state (Stage B). Sharing the tracking work itself. Checks (not tests) through Cacheweld.
