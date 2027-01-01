# The conversation

A run and the server have three exchanges, and no others: pin, ask and work. Routes and shapes
are those of the server's API document. Every request carries the project's key in the
`X-API-Key` header. A refusal is a problem document (RFC 9457) with `type`, `title`, `status` and
`detail`. Every JSON example on this page is a file under `docs/examples/`, validated against the
schema of the API document that its directory is named for. Limits and the status codes a client does
not act on are on the server's [conversation page](https://github.com/firebirdai/testmon-server/blob/feat/live-graph-answers/docs/proof-api.md), on the server's
branch until it is merged.

| Exchange | Request | Reply |
|---|---|---|
| Pin | `PUT /v2/runs/{run}`, `POST /v2/runs/{run}/exchanges` | run receipt, exchange receipt |
| Ask | `GET /v2/runs/{run}/plan?state=remaining` | plan snapshot |
| Start | `PUT /v2/runs/{run}/attempts/{batch}` | attempt receipts |
| Report | `POST /v2/runs/{run}/exchanges`, `PUT /v2/runs/{run}/observations/{batch}` | observation receipts |
| Feed | `GET /v2/runs/{run}/events` | server-sent events |
| Fetch a node | `POST /v2/runs/{run}/exchanges` | the node |
| End | `PUT /v2/runs/{run}/completion`, `DELETE /v2/runs/{run}` | completion receipt, nothing |

## Nodes

Everything sent is a node: a `kind`, a `value` and `edges`, each edge a `role` and a `target`.
A node is named by the SHA-256 of the UTF-8 text `proof-graph-v1`, a zero byte, then the node's
RFC 8785 canonical JSON. Edge roles are unique and sorted. The node types are generated from the
schemas of the API document; see [the reference](reference/nodes.md).

| Kind | Value | Edges |
|---|---|---|
| `input` | `slot`, `type`, `presence` (`present`, `absent` or `withheld`), and `digest` when present | none |
| `group` | `purpose`, `count` | one for each member; a group over 128 members splits into `page:<digit>` children |
| `question` | `rule`, `ruleVersion`, `phase`, `parameters`, `outputs` | what the question is handed, such as `content` |
| `answer` | `output`, `type`, `digest` | `value` to the group that holds the value, or `report` to a text |
| `observation` | `attempt`, `generation`, `outcome` (`pass`, `fail`, `inconclusive` or `withdrawn`) | `question`, `dependencies`, `output:<name>`, on a call `requires:<name>` for what it requested while it ran, and on a clean-up `covers` to a group whose roles are the call questions it ran after, each leading to the observation it judged |
| `text` | `text`, at most 65,536 bytes | none |

### A name

An input's `slot` is a name from [the graph](graph.md#names-and-content): `file:<path>`,
`python-function:<path>:<name>`, `listing:<directory>`, `env:<NAME>`,
`config:<file>:<key>` or `package:<distribution>`. A name that was looked for and not found has `presence: absent` and no
digest.

### The root

A file's digest is the SHA-256 of its bytes, and a file input has `type: file`. The root holds, for
every directory it walks, `listing:<directory>` with `type: directory`, whose digest is the SHA-256 of
the canonical JSON of the sorted names of all its entries, a subdirectory's name ending in `/`;
`listing:.` is the directory the suite runs in, and paths are relative to it, with `/` between names.
It holds `file:<path>` with the digest for each file whose content it holds. Each name it
[leaves out](graph.md#names-and-content) is an input with `presence: withheld` and no `digest`:
`file:<path>` for a file, `listing:<directory>` for a directory. The directories that tools write for
themselves are not named. A `file:` or `listing:` name that has no input in the root, under a
directory whose listing the root holds, is absent: an input with `presence: absent` matches it. A
withheld name, and a path under a withheld directory, matches nothing until the run binds it.

The root here is a directory holding `shop/tax.py` and a `.env` that is left out.

```json
{% include "examples/many/GraphObject/root.json" %}
```

The digest of a bound name (`env:`, `package:`, a left-out file, or a path under a left-out
directory; a left-out file may hold secrets and is consumed whole) is HMAC-SHA-256 with the run
receipt's `digestKey`, the same for every run of the project, of the byte 1 followed by the value (a
file's bytes, the canonical JSON of a directory's sorted names), or of the single byte 0 when the name
is absent. The value is not sent.

### A dependency on another answer

A dependency names another question's answer with an input of slot `answer:<question id>`,
`type: name-answer`, `presence: present`, and the digest of that question's answer. The server
looks it up in the run like a name inside a file, so a changed answer changes it. A question the
run has no answer for matches nothing.

## Questions

A question node is `rule`, `ruleVersion` `1`, `phase`, `parameters` and `outputs`.

| Rule | Parameters | Phase | Output (type) |
|---|---|---|---|
| `split.python` | none; one edge `content` to the input `content` of type `file` | `intermediate` | `names` (`name-group`) |
| `split.config` | `format`: `toml` for `.toml`, `ini` for `.ini` and `.cfg`; the same edge `content` | `intermediate` | `names` (`name-group`) |
| `import.python` | `module` | `intermediate` | `consumed` (`digest`) |
| `discover.pytest` | `path` | `discovery` | `goals` (`question-group`) |
| `setup.pytest` | `fixture`, `site`, `parameters`, `fixturePolicy` `pure` | `setup` | `consumed` (`digest`) |
| `call.pytest` | `test`; an edge `requires:setup:<fixture>@<site>` to each set-up | `body` | `verdict` (`verdict`) |
| `cleanup.pytest` | `fixture`, `site`, `parameters`, `fixturePolicy` `pure` | `cleanup` | `verdict` (`verdict`) |
| `test.pytest` | `test`; an edge `requires:<name>` to its call and to each set-up and clean-up | `aggregate` | none |
| `bind.process` | `slot` | `setup` | `value` (`digest`) |

A clean-up's phase is `cleanup`, which is what makes `covers` apply. The parameter `fixturePolicy`
`pure`, with no output of type `live-resource`, is what lets other runs reuse a set-up or clean-up
answer. A test is `aggregate`: the server derives its state from the questions it
requires, which are its own edges plus the `requires:` edges on its call's standing answer,
`satisfied` when all passed and `failed` when one failed, so no client answers it and no
run sends anything for a test whose parts are answered.

A bind question has phase `setup`.

Rule names are the client's. The server reads three: `split.python` and `split.config`, whose
questions it names itself to look a `python-function` or `config` name up inside a file, and
`bind.process`, whose answers belong to one run. Every other rule is opaque to it.

Discovery outputs `goals`, because the server adds a file's tests to a run's plan only from a
discovery's `goals` group.

## Answers

| Output | Digest | Edges |
|---|---|---|
| `names` | the name of a group | `value` to the group, whose roles are `python-function:<name>`, including `<module>` and `<declarations>`, each leading to that name's input; for `split.config` the roles are `config:<key>` |
| `goals` | the name of a group with purpose `goals` | `value` to the group, one edge to each `test.pytest` question |
| `value` | HMAC-SHA-256 with `digestKey` of the byte 1 followed by the present value, or of the single byte 0 when the name is absent | none |
| `consumed` | the name of the group of dependencies | `report` to a `text` node, for a failed set-up |
| `verdict` | SHA-256 of the canonical JSON of `"passed"`, `"failed"` or `"skipped"` | `report` to a `text` node, for a failed or skipped test that printed one |

A `text` node holds the report a person saw. It is named by its content, sent by exchange and
fetched by name only when it will be printed.

The dependencies of an answer are the `dependencies` group of its observation: names in the
root and `answer:<question id>` inputs, each edge's role being the input's slot. A `file:` or
`listing:` name the root holds is there as itself. A name the run had to bind, and found present, is
there as the bind question's answer.
A missing file is there as its absent `file:` input. A set-up,
call or clean-up that failed reports the observation `outcome` `fail`; every other reports `pass`.

## Each question and its answer

Each example of an answered question is the question, its answer, the nodes they name and the
dependencies group, for the
file `shop/tax.py` and the test `tests/test_tax.py::test_vat`.

### Split

```json
{% include "examples/many/GraphObject/split.json" %}
```

### Bind

```json
{% include "examples/many/GraphObject/bind.json" %}
```

### Split a configuration file

```json
{% include "examples/many/GraphObject/split-a-configuration-file.json" %}
```

### Import

```json
{% include "examples/many/GraphObject/import.json" %}
```

### Discover

```json
{% include "examples/many/GraphObject/discover.json" %}
```

### Set up

```json
{% include "examples/many/GraphObject/set-up.json" %}
```

### Call

```json
{% include "examples/many/GraphObject/call.json" %}
```

### Clean up

```json
{% include "examples/many/GraphObject/clean-up.json" %}
```

### Test

Nobody answers it: its edges name what it requires, and the server derives its state.

```json
{% include "examples/many/GraphObject/test.json" %}
```

### A call that failed

```json
{% include "examples/many/GraphObject/failed-call.json" %}
```

## A fixture requested during the call

The call asked for `db` with `request.getfixturevalue`. Its observation carries an edge
`requires:setup:db@tests/conftest.py` and an edge `requires:cleanup:db@tests/conftest.py`, each to
that fixture's question, and its dependencies hold the answer of the set-up: the edges order and
judge, the dependency decides reuse. The server derives a test's requirements as its own edges plus
those on its call's standing answer.

```json
{% include "examples/many/GraphObject/requested.json" %}
```

```text
PUT /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/observations/1
```

```json
{% include "examples/one/ObservationBatch/requested.json" %}
```

## Pin

"This is my root." "I lack these nodes." "Here they are."

Open the run with its root, the group of questions it asks, and where it runs. `keep` names a kept
line, taken from `TESTTORRENT_KEEP`: the CI of the line you keep sends that line's name, such as
`main`, and the server keeps the graph of the newest closed run of it. A run without the variable sends no `keep`. `base` is an
earlier root this client knows, the last one it opened in this directory, if any: a hint that makes
opening a run cost the change, and a wrong hint only costs more. When the earlier root given as a
hint is wrong, the run still reports the same answers.

```text
PUT /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7
```

```json
{% include "examples/one/RunRequest/open.json" %}
```

```text
201 Created
```

```json
{% include "examples/one/RunReceipt/syncing.json" %}
```

When the receipt's state is `active` the server holds the root and the goals, and there is no
exchange. When it is `syncing`, the run exchanges.
A request names `ids` to check, `objects` to add, each `{"id", "node"}`, and `want`, the ids to
fetch, at most 1000 of each and 1 MiB in all. The reply lists `need`, the ids asked about or refused
that the server does not hold, `accepted`, the objects it took, and `object`, one for each `want` it
holds. A node the server holds means everything under it is held.

```text
POST /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/exchanges
```

```json
{% include "examples/one/ExchangeRequest/pin.json" %}
```

```text
200 OK
```

```json
{% include "examples/one/ExchangeReceipt/need.json" %}
```

The client walks its own tree by id: it asks about its roots, then about the children of each node
the server needs, and never below a node the server holds. It then sends the needed nodes as
`objects`, children first, because an object is accepted only when each child it names is held or
accepted before it. Shared children travel once. With a warm server, a changed file sends that
file's node and the path to the root.

## Ask

"These are my goals." "This is what is left to do."

```text
GET /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/plan?state=remaining&limit=1000
```

```text
200 OK
```

```json
{% include "examples/one/PlanSnapshot/remaining.json" %}
```

`state=remaining` lists what has no answer and what is answered failed, for this run's goals
(while names are unbound it lists only the [bind questions](#when-names-must-be-bound)): a
`satisfied` question is not listed, and failures are few and a person must see them. A failed answer
is still an answer: the question is not run again. The reply follows what is left and what failed. The `summary` counts every question as
`discover`, `blocked`, `runnable`, `satisfied` or `failed`, and `summary.rules` holds the same
counts for each rule name, which is where the counts of tests come from. A fragment holds
`question`, `state` and `dependencies`, with `answer` and `evidence` once answered and `active`
while a peer works on it.
The plan lists a clean-up as left until every call of the run that requires it has a result.
A test is answered when its `test.pytest` question is satisfied; a plan lists the questions still to
run. Those are its set-ups, calls and clean-ups, so a test question that is not listed says nothing
about its test: the test is to run while its call is listed as unanswered.
With `since`, the reply holds what changed, and a question answered since is listed as
`{"type": "remove", "question"}`.

A listed `failed` call, set-up or clean-up fragment names its `answer`, and the reports of those
answers are fetched by exchange, all in one request.

### When names must be bound

A run whose goals depend on `env:` or `package:` names, on left-out files, or on paths under a
left-out directory asks twice. Until the run
has answered the bind questions its plan needs, the reply lists only those, and a question waiting on
one is counted `blocked`:

```text
GET /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/plan?state=remaining&limit=1000
```

```text
200 OK
```

```json
{% include "examples/one/PlanSnapshot/bind.json" %}
```

The run fetches the listed question nodes by exchange to learn their slots, reads each value, starts
them in one batch, sends and records their answers in one batch, as under [Work](#work), and asks
again. The server then decides the dependents. The number of bind questions is the number of
distinct outside names in the dependency sets of the goals asked, never the size of the suite. A
name first read while a test runs is bound by that run before it reports the answer that used it. When a test reads an environment name that no earlier run saw, the run binds it and counts it in the last line.

## Work

"I started A." "A peer answered B." "I answered A." "Stored."

### Start

```text
PUT /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/attempts/1
```

```json
{% include "examples/one/AttemptBatch/start.json" %}
```

```text
201 Created
```

```json
{% include "examples/one/AttemptReceiptPage/start.json" %}
```

Batches are numbered from 1 with no gaps, and a batch sent again returns the same receipts, so a
lost reply is answered by sending it again. When the reply to a sent batch is lost, the run sends the batch again and ends with the same report as a run that lost nothing. A batch the server refuses keeps its number for the next one. When the server refuses one batch, the run's later answers are still shared. `disposition` is `start`, `already answered` or
`rediscover`. A start claims nothing: no worker
waits behind another's start. When a peer starts a test and then stalls, another peer runs that test without waiting for it. A live run names a question its plan does not list by sending the
question's nodes by exchange and starting it; the question joins the plan.

### Report

The client sends the observation and every node it names by exchange, then records it. The
observation's `question` edge leads to the question it started.

```json
{% include "examples/many/GraphObject/observation.json" %}
```

```text
PUT /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/observations/1
```

```json
{% include "examples/one/ObservationBatch/report.json" %}
```

```text
201 Created
```

```json
{% include "examples/one/ObservationReceiptPage/report.json" %}
```

`disposition` is `applied`, `superseded` or `rediscover`. Batches are numbered from 1, and the same
batch sent again returns the same receipts. The result from the highest-numbered start stands; a
clean-up result instead stands for the call observation it judged, see [Fixtures](graph.md#fixtures).

### Feed

```text
GET /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/events?after=e1
```

```text
id: e2
event: plan
data: {% include "examples/one/PlanEvent/answered.json" %}

id: e3
event: activity
data: {% include "examples/one/ActivityEvent/started.json" %}

event: terminal
data: {% include "examples/one/TerminalEvent/finished.json" %}
```

A `plan` event holds what changed. An `activity` event is a peer's start, a hint that expires.
`terminal` ends the stream, `reset` asks for the plan again and `error` holds a problem document.
`after`, or the `Last-Event-ID` header, resumes the stream after a disconnect without losing an
event. A `410` means the cursor is older than what the server holds: the run reads the plan again
and follows from that plan's `eventCursor`. When the server no longer holds the run's feed cursor, the run reads the plan again and finishes with every test answered.

### Fetch a node

A node is fetched by its id in `want`. A report is fetched through its answer, only when it will be
printed.

```text
POST /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/exchanges
```

```json
{% include "examples/one/ExchangeRequest/fetch.json" %}
```

```text
200 OK
```

```json
{% include "examples/one/ExchangeReceipt/report.json" %}
```

`--testtorrent-why` reads the same way: the fragment's `evidence` is the observation, its
`dependencies` group holds every name and answer consumed, and its `attempt` and `generation` say
who answered. A test has no evidence of its own: what it consumed is read from the evidence of the
questions it requires.

## End

```text
PUT /v2/runs/7c9e6679-7425-40de-944b-e07fc1f90ae7/completion
If-Match: "p2"
```

```json
{% include "examples/one/CompletionRequest/end.json" %}
```

```text
201 Created
```

```json
{% include "examples/one/CompletionReceipt/end.json" %}
```

Completion is accepted only when `If-Match` is the current plan version, `eventCursor` is not older
than the last change the run was shown, `finalBatch` is the number of observation batches the server
holds, nothing is left to discover, blocked or runnable, and `outcome` is `pass` exactly when no
required question failed. A `412` carries the current `version`, `eventCursor` and `summary`: the run
reads what changed and sends again. When a peer changes a result just before the run completes, the run reads what changed and its report shows that result. A `428` means `If-Match` was not sent.

`DELETE /v2/runs/{run}` releases a run that will not finish; the reply is `204 No Content`.
Answers already published stay.
