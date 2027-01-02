# How jobs avoid running the same test: claims

Just before a test runs, a job claims it. A test that another job holds is skipped as `held elsewhere`, and `testtorrent-job` runs pytest again until no test is held. In its arguments `{pass}` is replaced by the pass number, so each pass can write its own report files (sentence J1).

[Start](index.html). The text below is from `docs/design/claims.md`, copied at build time. Its sentences and their tests are on [the sentences page](sentences.html).

**As built:** the count `H held elsewhere` is on the summary line, not on the `swarm:` line. The job command stops at the first pass that does not exit 75, so a failing pass ends the job even with tests still held.

