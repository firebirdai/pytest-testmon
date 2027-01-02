# Worker memory

Workers stay stateless and their memory bounded. Tests: `tests/schedule/test_memory.py`.

## Sentences

- M1. A worker with the plugin keeps no more than 64 bytes per test beyond what pytest-testmon alone keeps.
- M2. A worker keeps nothing about a test after that test's verdict is published.
- M3. A worker asks about a test only just before it runs it: no worker holds answers, records or fingerprints for tests it has not reached.
- M4. With the store down, proofs waiting to be sent are bounded; past the bound the oldest are dropped and the tests they covered simply stay unproved.
