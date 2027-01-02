# How jobs split work

Each job takes the test files in its own shuffled order, seeded by the job name, so every worker of one job sees the same order. Every test is asked about again just before it runs, and then [claimed](claims.html): a test another job holds is not run.

[Start](index.html). The text below is all of `docs/design/swarm.md`, copied at build time. Its sentences and their tests are on [the sentences page](sentences.html).

