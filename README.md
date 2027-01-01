# TestTorrent pytest prover

A prover is a child process of the `testtorrent` swarm. It reads one JSON request per line on stdin and
writes one JSON reply per line on stdout. The swarm owns sharing: the graph, who proves what and the peers.
The prover knows pytest only.

```sh
python -m testtorrent.prover [PYTEST OPTION ...]
```

- `goals` names one discovery question for each test file; its answer names one question for each test.
- Each question runs in its own forked process under `strace`, and its answer names what was consumed.
- What could not be observed is not shared: a subprocess, a network, a live thread, a file outside the
  root, the whole environment listed, or any pytest option on the prover's command line.
- A test that did not run is `not_run`, never `pass`.

Sharing needs Linux with `strace`. Python 3.12 or later consumes single functions instead of whole files.

## Tests

`tests/run.sh` runs them in Docker on Python 3.11 and 3.12.
