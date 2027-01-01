# TestTorrent pytest prover

A prover is a child process of the `testtorrent` swarm. It reads one JSON request per line on stdin and
writes one JSON reply per line on stdout. The swarm owns sharing: the graph, who proves what and the peers.
The prover knows pytest only.

```sh
TESTTORRENT_ENVIRONMENT=<image digest> python -m testtorrent.prover [--environment VALUE] [PYTEST OPTION ...]
```

- `goals` names the files that hold tests; `collect` lists the tests of many files in one pytest session.
- A piece (one test file and the tests asked of it) runs once, in a forked process under `strace`. Each
  test's answer names the Python blocks it executed, found by stock testmon (`testtorrent/blocks.py`), and
  the other files and named values the run consumed.
- The messages are the swarm's `docs/prover-protocol.md`: one line an item, what answers share sent once in sets.
- A test depends on what it used inside the project tree, observed per test, and on the environment, which one
  value names: give it as `--environment` or `TESTTORRENT_ENVIRONMENT` (on CI, the image digest). The same value
  means the same image; that is the operator's word. With none, nothing is shared. The protocol page has the rest.
- What a run writes in the tree is its output: named in `wrote` lines, never a reason not to share.
- `blocks` may be asked about any file. A file with no blocks (another language, binary, unparsable,
  unreadable) is held whole. No question makes the prover raise: its process's death is a reply.
- A skipped test is `skipped`: it ran its skip decision, so it is an answer like any other.
- A test that did not run is `not_run`, never `pass`.

Sharing needs Linux with `strace`. The prover runs itself again under `strace -D -f --seccomp-bpf`, so the kernel
stops it only for the traced calls.

## Tests

`tests/run.sh` runs them in Docker on Python 3.11 and 3.12.
