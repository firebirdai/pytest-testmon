# Protocol additions

For folding into the prover contract and the worker. Everything not named here is unchanged.
`ask` (one file, one answer) is replaced by `ask_piece`.

## Which tests a file holds

`goals` still names the files that hold tests. For a file never run, `collect` imports that one file only:

```json
> {"type":"collect","file":"tests/test_sum.py"}
< {"type":"collected","file":"tests/test_sum.py","tests":["tests/test_sum.py::test_sum","tests/test_sum.py::test_n[1]","tests/test_sum.py::test_n[2]"]}
```

A file that does not collect adds `"error": "<text>"` and has `"tests": []`.

## A piece: one run, one answer per test

A question is one test; its name is pytest's node id, relative to the root. The swarm gives each an id.

```json
> {"type":"ask_piece","piece":"tests/test_sum.py","asks":[{"id":"9c1e","test":"tests/test_sum.py::test_sum"},{"id":"77b0","test":"tests/test_sum.py::test_wrong"}]}
< {"type":"answers","piece":"tests/test_sum.py","answers":[{"id":"9c1e","outcome":"pass","consumed":[{"kind":"env","name":"LANG"},{"kind":"block","name":"app/sum.py#-1290817812"},{"kind":"block","name":"app/sum.py#912004417"},{"kind":"block","name":"tests/test_sum.py#55102938"}]},{"id":"77b0","outcome":"fail","report":"assert 2 == 3","consumed":[{"kind":"block","name":"app/sum.py#-1290817812"}]}],"unasked":["tests/test_sum.py::test_other"]}
```

- `unasked`: tests in the file that were not asked; they did not run.
- `outcome`: `pass` only if the test ran and passed. A skipped, xfailed or missing test is `not_run`,
  with no `consumed`. A file that does not collect gives `fail` and `not_shared`.
- `not_shared` (one line) replaces `consumed`, as before. It is decided for the run, so it covers every test.
- The per-answer `tests` list of `ask` is gone.

## A new consumed kind: `block`

| `kind` | Field | Meaning |
|---|---|---|
| `block` | `name`: `<path>#<checksum>` | a block with this checksum still exists in that file |

A block is a function body, or the module with the bodies blanked, as stock testmon cuts it. The checksum
is a signed decimal. The answer holds while each named checksum is among the file's current ones. The path
ends at the last `#`.

A test's blocks are those it executed, plus what the file executed as a whole: imports, collection and
fixtures wider than one test. The other entries (`read`, `absent`, `exists`, `listing`, `env`, `package`) come
from the run of the whole file and are the same for each of its tests. A Python file that testmon gives no
block for (no syntax, empty) keeps its `read` entry.

## `blocks`: what each file holds now, for the state

```json
> {"type":"blocks","files":["app/sum.py","app/broken.py","app/gone.py"]}
< {"type":"blocks","files":{"app/sum.py":[{"kind":"block","name":"app/sum.py#-1290817812"},{"kind":"block","name":"app/sum.py#912004417"}],"app/broken.py":[{"kind":"read","path":"app/broken.py"}],"app/gone.py":[{"kind":"absent","path":"app/gone.py"}]}}
```

The worker asks this for each Python file that a `block` entry names, and lists the names it gets in the state.

## What follows from testmon

- A comment or formatting edit changes no checksum.
- A module-level edit changes the module block, which every test that executed code in the file holds.
  Adding a function is such an edit (its `def` line is module code).
- Checksums differ between Python minor versions. Every answer already binds `package:cpython`, and the
  `blocks` question must be asked of a prover on the same interpreter.
- A `.py` file that a run both executes and reads as data is held by its blocks only.
