# TestTorrent client

A test is a question over a versioned graph of facts. Running it is one way to establish an answer.
This pytest plugin finds the answers already held and asks only the rest.
Each copy of the project ensures its root: facts the server holds do not travel again.
Several peers share the asking, here or on other machines, and meet only at the server.
A peer that dies loses nothing it reported.

## Install

```sh
pip install testtorrent
```

Sharing needs Linux with a file trace, and Python 3.12 or later to consume one function instead of a whole file.
Without a file trace a run asks every question, shares nothing, sends nothing and says so.

## The one command

```sh
TESTTORRENT_URL=<server> TESTTORRENT_API_KEY=<project key> pytest --testtorrent
```

It has one option, `--testtorrent`, and starts one peer for each processor core. With `-n` it stops and says to drop it. Without a key the run stops and says which variable is unset.
A refusal by the server is printed with its type and detail.

## What it prints

Every count shows held against new, and found against asked.

```text
root: 13,496 facts held, 4 new
questions: 56,990 found, 10 to ask
FAILED tests/test_plan.py::test_open  (found: failed under this root)
not shared: 3 (2 network, 1 subprocess environment)
56,990 found, 10 asked (31 facts new of 13,531)
```

| Line | It says |
|---|---|
| `root:` | facts of this root the server held, and facts that were new |
| `questions:` | questions whose answer holds, and questions to ask |
| `FAILED … (found: …)` | an answer that holds says this test fails; its report text follows and the run fails |
| `not shared:` | questions asked whose answers no other run may use, by reason |
| last line | questions found and asked, and facts new of all facts |

- A found test is never reported as passed, and an asked one never as found.
- A found test produces no pytest test report. A test that ran reports its own outcome.
- Duplicate starts are shown when there are any.
- A duplicate that fails while the standing answer passes fails the run and is named a disagreement.
- The run fails if a peer exits without its completion receipt, if a report was refused, or if
  asked does not equal shared plus not shared. It names the peer, the question and the reason.

## What is never shared, and why

If something consumed cannot be observed reliably, the answer is not shared, the question is asked every
time, and you are told how many and why.

| Never shared | Why |
|---|---|
| The whole environment listed; environment read by native code or a child program | not observable |
| A thread or process still alive when the answer closes | it may still read |
| A file outside the root that the question did not create | no fact names it |
| A network, or a service the run did not start | no fact names it |
| Anything asked where no file trace is possible | nothing was watched |

## What is not seen

These are stated holes, not guarantees.

- Native code that reads the environment may not be seen. Locale and time zone are always bound.
- The clock, randomness and a file's times are not consumed. A test that depends on one is already unreliable.
