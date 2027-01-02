# How a proof is decided

A proof says: this test, with these dependencies, passed or failed. A test is skipped only when the proof matches what is checked out now.

[Start](index.html). The text below is sections 1 to 5 of `docs/design/model.md`, copied at build time; section 10, what is not built, is on [the limits page](limits.html).

**Sections 1 to 3 are the model, which is wider than the client.** Versions, edges and groups in it are not client features; sections 4 and 5 say what is built. The client also [claims](claims.html) a test before running it. Publishing and asking are in [`schedule/asking.py`](reference/testtorrent/schedule/asking.html) and [`schedule/plugin.py`](reference/testtorrent/schedule/plugin.html).

