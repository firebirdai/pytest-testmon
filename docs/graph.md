# The graph

This page is the desired system. Read it before any other page. The other pages describe features; this one says what every feature builds and why. A behaviour that is not stated here is not in the system.

## The principle

**A test is a question over a versioned graph of facts. Running the test is only one way to establish the answer.**

If someone, anywhere, has already answered the same question over the same facts, the answer is known. The whole system is the consequence of taking that sentence literally.

## The promise

Adding another hundred pull requests whose graphs mostly overlap costs about the sum of what is distinct in them. Work follows the change. It never follows the size of the suite, the number of pull requests, or the age of the history. No test whose observed facts changed is ever reported without being run; [Limits of observation](#limits-of-observation) says what is not observed.

## Principles

Each principle is followed by what it forbids, because that is how it is used.

1. **A question is about a fact, never about a run.** Its identity is the rule, its parameters, and the content of exactly what it consumed. A pull request, a machine, a process, the order of tests and the clock are context. *Forbidden: an answer that differs because of which run, worker or order produced it.*
2. **A revision is a root.** A revision is one combination of input values: a tree of names, each bound to content. Two revisions share every binding they have in common. An earlier root may make a comparison cheap; it never decides reuse. When another directory holds the same inputs, its run reports the same answers without running the tests. *Forbidden: any per-revision copy, branch or replay; any work proportional to history.*
3. **Answers compose.** A dependency is either a name bound in the revision or another question's answer. A question consumes the answers beneath it and is consumed by those above it. *Forbidden: a flat list of inputs standing in for the graph; one question copying what another one read.*
4. **Consume precisely.** A file is a container. What was consumed may be one function, one key, one environment name, one package, or the fact that a name is absent. The dependency is what was consumed and nothing wider. When that cannot be isolated, the smallest sound enclosing input is bound and the reason recorded. *Forbidden: a lock file, a config file or a directory as an input when one entry was read.*
5. **Dependencies are observed, and observed again.** The edges of an answer describe one evaluation. When a guard changes and the code reads something it never read before, that new read is found by evaluating again, never by consulting the old list. *Forbidden: selecting work from a stored list of files; treating a previous observation as the dependency set of a changed question.*
6. **Obligations are separate.** Which tests exist, what a fixture establishes, whether a test passed, and whether clean-up succeeded are different facts with different validity. One can change without the others. A manifest can plan work; it cannot prove a test passed. A live resource is never rebuilt from history. *Forbidden: holding results until a session ends; one verdict for a bundle of obligations.*
7. **Prove once, publish at once.** A complete answer is published the moment it exists and serves every run that asks. An announcement that work has started changes scheduling only. No worker waits behind another's start. A duplicate is acceptable when it keeps a worker busy; a replayed pass over a newer failure never is. When a newer run has failed a test that an older run passed over the same facts, the next run reports it failed. *Forbidden: exclusive claims; batching results to the end; waiting.*
8. **Three things live at different speeds.** The input graph of a run is fixed when the run opens. The evidence keeps growing while it runs. The plan is recomputed from the two as evidence arrives: it shrinks, and a newer failure returns a question to what is left. *Forbidden: a plan fixed at collection; evidence that rebinds inputs.*
9. **Workers are disposable.** A worker pulls a bounded piece of work, answers it, publishes and forgets. When one peer of a run is killed, the remaining peers answer every test and the run exits with the tests' own code. Memory follows live work. *Forbidden: state that must survive in a worker; memory that grows with the suite.*
10. **Each thing has one owner and one source.** The client observes and fingerprints. The server holds evidence and decides. The application owns its checks. The wire is generated from one document. Pytest alone decides what is collected. *Forbidden: a second copy of any rule, contract or decision.*

## The model

### Names and content

A name is a slot, and is bound to content or bound to *absent*. Content is named by its hash.

| Name | Content |
|---|---|
| `file:<path>` | the file's bytes; read from the root when it holds them, absent when the root does not name the file, bound when the file is left out |
| `python-function:<path>:<name>` | the text of one function: its signature, decorators and body |
| `python-function:<path>:<module>` | the module body: the file's top-level code without its function and class definitions |
| `python-function:<path>:<declarations>` | what the file declares: every function and class name with its signature and decorators, without the bodies |
| `listing:<directory>` | the sorted names of all the directory's entries; read from the root, bound when the directory is left out; a check that a path exists consumes it |
| `env:<NAME>` | the value of an environment name, outside the directory |
| `config:<file>:<key>` | the value of one key, a name inside the split of a `.toml`, `.ini` or `.cfg` file's content |
| `package:<distribution>` | the installed version of a distribution and the hash of its record, outside the directory |

A name owns its own text, so adding a test to a file changes the file's declarations and its discovery, and no other test in it.

The **root** is the directory the suite runs in, as it is on disk when the run starts: a tree of paths and content. A file's digest is the SHA-256 of its bytes. A directory is held as the names of all its entries, a subdirectory's name ending in `/`, and its digest is the SHA-256 of their canonical JSON; the directory the suite runs in is `listing:.`. No version control takes part.

The root **leaves out** the content of paths that would make each run pay for their size. A left-out path is held by its name only:

- what the `testtorrent_exclude` option of pytest's configuration names;
- virtual environments, which are the directories that hold a `pyvenv.cfg`;
- what a symbolic link to a directory leads to, so no link is walked. A symbolic link to a file is held with the bytes it reaches.

The directories that tools write for themselves are not named at all: `__pycache__`, `.pytest_cache`, `.git`, `.hg` and `.svn`.

Each entry of `testtorrent_exclude` is a pattern for a path relative to the directory, with `/` between names. `*` matches any characters within one name, `?` matches one, and `**` matches any number of directories. A pattern with no `/` matches a name at any depth. A pattern ending in `/` matches directories only.

So every name is in one of three cases:

1. **The root holds it.** A `file:` or `listing:` name with content is read from the root. A file that was edited, added or deleted is simply what the root now holds, so the run sends nothing extra for it. When a file a test read is deleted, the next run runs that test again. When a file appears in or disappears from a directory a test listed, the next run runs that test again.
2. **The root shows it is absent.** A directory the root holds names every entry it has, so a path it does not name is missing. When a test looks for a file its directory does not name, the run binds nothing for it, and when the file later appears the next run runs the test again. When a test found a file missing and the file then appears, left out or not, the next run runs the test again.
3. **The root cannot answer it.** A left-out file that exists is named but its content is not held: it matches nothing until the run binds it, and its content is bound when it is read. When a test reads a left-out file, the run binds it and counts it in the last line, and when its content changes the next run runs the test again. A path under a left-out directory is neither held nor shown absent: it is bound when read, missing or not, unless it is a file of an installed distribution, which is consumed as its `package:` name. A name outside the directory, `env:` or `package:`, is bound too.

When a left-out file appears in a directory a test listed, the next run runs that test again. When only `.git`, `__pycache__` or `.pytest_cache` appears in a listed directory, the next run reports the test as answered earlier.

A left-out file may hold secrets: its bind has the keyed digest and it is consumed whole. A file the root holds is named by the unkeyed SHA-256 of its bytes, from which a short secret can be guessed, so a file that holds secrets belongs among the left out. When any line of a left-out file a test read changes, the next run runs that test again. An **outside name** below is any name a run binds.

A `.toml`, `.ini` or `.cfg` file read through a reader that reports the keys it returned is consumed by key. When a key a test did not read changes in a configuration file it read by key, the next run reports the test as answered earlier. When any byte changes in another data file a test read, the next run runs that test again.

A file can change after the root is made and before a test reads it. The client hashes what each question actually read, and when that is not what the run's root holds for the name, it does not report the answer, and the server refuses such a report too. The test counts as run, and the last line says how many answers were not shared for this reason. When a file changes after a run starts and before a test reads it, the last line ends with `1 answers not shared: a file changed during the run`, and the next run runs the test again.

A run's root never changes. Everything finer than a file is not in it; it is an answer. A name the root holds is read from it: `file:` and `listing:` directly, `python-function:` and `config:` inside the split of the file's content. A name the root shows to be absent is absent. Any other name (`env:`, `package:`, a left-out file that exists, a path under a left-out directory) is a question, **Bind**, whose answer holds for that run: the digest of the name's present value, or of its absence; a file's value is its bytes. It consumes nothing, and the server keeps a bind answer to the run that made it, so every run asks again; what depends on it is asked again only when the answer differs. This is Shake's oracle rule. The value is not sent. The digest is HMAC-SHA-256, with the project's `digestKey` from the run receipt, of the byte 1 followed by the value, or of the single byte 0 when the name is absent, so a weak secret cannot be guessed from its digest without that key.

### Questions

A question is a rule, a rule version and parameters. When a `conftest.py` that parametrises tests is added above a test file, the next run runs the new cases. An answer is a typed value plus the dependencies consumed while computing it. When a collection setting such as `python_functions` changes, the next run collects again and runs any test that was not collected before. An answer is stored under the hash of its question and of the content of those dependencies. To find an answer for a revision, take the few dependency sets ever seen for the question, read their current content in this revision, and look up the hash. When a run filtered with `-k` was the first to collect a file, a later unfiltered run still runs every other test in it. The cost is the number of dependencies, never the size of the store. When a case is added to a parametrised test, the next run runs only the new case.

| Question | Parameters | Value | Consumes |
|---|---|---|---|
| **Split** | a file's content | each name inside it and that name's own digest: functions, methods, classes, the module body, the declarations; for a `.toml`, `.ini` or `.cfg` file, each key | nothing; it is a pure function of content |
| **Import** | a module name | the hash of what it consumed | the module-body name from its file's split; the names executed while it was imported (class bodies, functions called at import, decorators and defaults); the import answers of the modules it imports; the bind answer of the package it belongs to when it is not in the directory; every file and config key, and the bind answer of every environment name, its top-level code read; what each memoised value it was given was computed from |
| **Discover** | a test file's path | every test the file contains, with markers and parameters | the import answers of the test module and of each `conftest.py` above it; the declarations of those files and of every module a test or fixture is taken from; each `conftest.py` above the file that is absent, as an absent file name; collection settings actually read |
| **Set up** | a fixture's name and definition site, with its parameters | passed or failed, and the hash of what it consumed | the names its function executed; the import answers of the modules those names live in; the set-up answers of the fixtures it requests; what set-up read; what each memoised value it was given was computed from |
| **Call** | a test's id | passed, failed or skipped, and the name of its report | the names the call executed; the names of the fixtures it requests; the import answer of the test's own module and of the modules those names live in; the set-up answers of the fixtures it requested; the bind answers of the environment names and packages it read; config keys read; what each memoised value it was given was computed from |
| **Clean up** | a fixture's name and definition site, with its parameters | passed or failed | the set-up answer it cleans up; the names the finaliser executed; what the finaliser read; what each memoised value it was given was computed from |
| **Test** | a test's id | the verdict a person sees, derived by the server from what the test requires; no run answers it | its call answer and the set-up and clean-up answers of every fixture it requested, at every scope |
| **Bind** | a slot the root cannot answer: `env:<NAME>`, `package:<distribution>`, a `file:<path>` that is left out and exists, or a `file:<path>` or `listing:<directory>` under a left-out directory | the keyed digest of the present value, or of its absence | nothing; the server keeps its answer to the run that made it |

The value of an import or a set-up is the hash of what it consumed, so a consumer is asked again exactly when something beneath it changed. An import statement, `importlib.import_module` and an import of a module already loaded all consume that module's import answer. When what a module does at import changes, every test that imported it runs again, whether by an import statement, by `importlib.import_module` or after it was already loaded. In an import cycle the inner module consumes the outer module's body and not its unfinished import answer. When two modules import each other and the body of either changes, the next run runs the tests that imported them.

A failed answer is an answer. The same question over the same facts failed before and is reported as failed without running. When a test answered as failed passes in a run with `--testtorrent-again`, the next run reports it passed.

### What the shape buys

- **Shared once.** A module imported by four thousand tests is one import answer with four thousand references. When many tests import one module for the first time, the last line counts that import once however many tests use it. A session fixture is one set-up answer. Their reads are stored once and sent once.
- **Early cut-off.** A test depends on the digest of the function it executed, not on the file. Editing another function in the same file changes the split and nothing that consumed the unchanged name. When another function in the same file is edited, the next run reports a test that executed only an unchanged function as answered earlier. When a module is only reformatted, the next run reports every test that used it as answered earlier.
- **Order cannot matter.** Reads made while a module is imported belong to the import answer. Whichever test triggered the import, every test that uses the module points at the same answer. When two tests that use one module are run in either order, the next run computes nothing.
- **Lock files stop mattering.** A test consumes the packages it loaded. Upgrading one of 489 packages asks again only the tests that loaded it.
- **Absence is a fact.** A test that looked for an environment name and did not find it consumed *absent*. When a test found an environment name unset and the name is then set, the next run runs that test again. When an environment name no test looked for is set, the next run reports every test as answered earlier.
- **New reads are found.** A guard that now reads B where it read A is a changed name, so the question is evaluated again, and the new evaluation records B. A later change to B is then seen. A later change to A is not, because A is no longer consumed.
- **Results stream.** Each call's answer is published when that call ends. While a run is still going, a second run reports as answered earlier the tests without clean-ups that the first has finished. It does not wait for a fixture's clean-up, because that is a different fact. If the clean-up fails, that failure is published as its own answer and fails the tests whose calls it covers.
- **The report travels with the verdict.** A failed test answered earlier shows the same report a person would have seen. The report is text named by its content, sent with the answer and fetched only when it will be printed.
- **Imports are shared although every process imports.** A conftest or module is imported in every process that uses it, because a live module cannot be rebuilt from history. Its answer is computed once: later processes confirm it by name and publish nothing.

## Fixtures

A test requires the set-up and the clean-up of every fixture it requested, at every scope (function, class, module, package and session), whether it named the fixture, another fixture did, or the fixture is automatic. Its call requires those set-ups. When the clean-up of a fixture that a test requested fails, whether the test named it, another fixture did or it is automatic, the run reports that test failed.

- **A call is answered before its test.** The call's answer is published when the call ends. The test is answered only when the clean-ups it requires are.
- **A live resource is made and released together.** Set-up and clean-up run whenever any call under the fixture runs. When one test under a fixture runs again, the fixture's set-up and clean-up run too. When no test under a fixture runs, neither its set-up nor its clean-up runs.
- **What a clean-up answer covers.** A clean-up is a question with `phase: cleanup`. Its observation carries one edge `covers` to a group whose roles are the call questions it ran after, each leading to the observation of that call it judged. Only the run that made a call observation cleans up after it.
- **A result belongs to the observation it judged.** A clean-up result stands for a call only while the target under that call's role is the call's standing observation. A call that changed and ran again has no clean-up result until a clean-up covers the new observation.
- **It judges only what it covers.** It satisfies or fails a test only if `covers` holds that test's call. One that judged nothing satisfies nothing. When a fixture's clean-up fails in a run where only one of its tests ran, the run reports only that test newly failed by it.
- **A failure stands for its observation.** No later clean-up result replaces it, so a pass after other calls leaves it. The call's own answer is still reused, and the test stays failed until the call runs again and a clean-up covers the new observation. When a clean-up failed a test and a later run of the fixture's other tests passes, the next run still reports that test failed.
- **A call with no result is run again** under the fixture, even when the call itself is answered. A killed run leaves its calls like this. The plan lists the clean-up as left until every call of the run that requires it has a result.
- **The server trusts `covers`.** It cannot see what ran.
- **What this is sound for.** A test with a finaliser takes a pass only from a clean-up that covers the observation of its standing call, so every pass comes from a finaliser that ran after that call as it now stands. That is sound for a finaliser that judges each call by what that call did, such as a leak; for any other, see [Limits of observation](#limits-of-observation). Nobody declares anything about a fixture.
- **What it costs.** One set-up and one clean-up for each fixture with a changed test, and never the unchanged calls, except that a killed run's calls with no clean-up result run again. A failure stays until its call runs again, because what the call consumed changed or because of `--testtorrent-again`. When one test under a session fixture changes, the next run runs that test and the fixture's set-up and clean-up, and none of the unchanged tests.
- **A failed set-up** is an answer with its report. When a fixture's set-up fails, the tests that require it are not run, are reported failed and show the set-up's report. When a run repeats a failed set-up over the same facts, it reports the tests that require it failed without running the set-up. A test whose set-up answer is failed is failed by that answer: its call is not run and is not required, and neither is the clean-up of the fixture whose set-up failed. Clean-ups of fixtures that did set up run; they cover no call, so they judge nothing. Such a run ends with nothing left.
- **A fixture requested while the call runs,** with `request.getfixturevalue`, is not known to discovery. The requirement is observed, so it travels with the call's answer: the call's observation carries an edge `requires:setup:<fixture>@<site>` and an edge `requires:cleanup:<fixture>@<site>` for each fixture requested while it ran, naming the fixture by name and definition site so that two fixtures of one override chain cannot collide. A test's requirements are its own `requires:` edges and those on the standing answer of each call it requires, in every run that reuses the answer; the edges of a replaced answer stop counting. When a test requests a fixture with `request.getfixturevalue` and that fixture's clean-up fails, the run reports the test failed, also in a later run that reuses its call. The edges order and judge; they do not decide reuse, so the call also depends on `answer:<set-up question>`.

## Ideas that are new here

Most of this is assembled from known work: Merkle's content-named trees, the constructive traces of Shake and Salsa with their early cut-off, ccache's manifest, a remote action cache, BitTorrent's swarm. What is new is the combination and four moves.

1. **Dependencies observed at run time, at the granularity of a name.** Build systems declare dependencies or observe files. Here the dependency is the function a test actually executed, the key it actually read, the name it failed to find.
2. **The bookkeeping is itself a set of questions.** Splitting files, importing modules, discovering tests and setting up fixtures are the overhead of a test run. Each is a question with an answer, so the system proves its own overhead once and shares it. Collection of sixty thousand tests is real work, done once, by whichever workers get there first, together.
3. **A live swarm in place of a cache.** A cache is read before work and written after. Here every worker in every pull request is a peer during the run: it announces what it has started, publishes each answer as it lands, and drops work the moment a peer answers it. The plan of a running pull request shrinks while it runs, and a newer failure returns a question to what is left.
4. **A test's verdict is composed.** Discovery, set-up, call and clean-up are separate facts joined by the test question. A body proven once is reused independently of an unrelated clean-up.

## The conversation

There are three exchanges, and no others.

1. **Pin.** "This is my root." "I lack these nodes." "Here they are." A run sends its root and receives the names of what the server lacks. Shared children travel once. With a warm server, a changed file sends that file's node and the path to the root. When the same change is made to one file in a directory of ten files and in a directory of a thousand files, each on a warm server and with the same tests using that file, the two last lines count the same number of nodes sent.
2. **Ask.** "These are my goals." "This is what is left to do." The reply lists what is not yet answered and what is answered failed, and counts the rest. The reply follows what is left and what failed, not the size of the suite. When the dependency sets of the goals asked name outside names this run has not bound, the server lists those bind questions and counts what depends on them as blocked. Until the run has answered the bind questions its plan needs, the reply lists only those. The run answers them in one batch and the server decides what waited. The cost is the number of distinct outside names, never the size of the suite. When a suite grows tenfold and reads no new outside name, the last line counts as many bound names as before.
3. **Work.** "I started A." "A peer answered B." "I answered A." "Stored." Starts are advisory. Answers are immediate. The stream of other peers' starts and answers runs for the life of the run and resumes after a disconnect without losing an event.

## What it costs

| Event | Questions computed | Nodes sent |
|---|---|---|
| First run ever | every question, once across all runs taking part | every node, once |
| The same files again | none; each outside name is bound | the bind answers; the reply counts what is answered |
| A left-out file written again with the same bytes, such as CI's `.env` | none; it is bound as in every run | the bind answers |
| That file written with other bytes | the questions that read it | its bind answer and those answers |
| One function edited | the split of its file; the calls that executed that name | that file's split and the path to the root |
| One function edited, behaviour of its file's other names unchanged | nothing else | nothing else |
| A module's import-time read changed | that import; the imports above it whose consumed values changed; the questions that consume them | those answers |
| One package upgraded | the questions that loaded it; its name is bound as in every run | the bind answer and those answers |
| A run killed before its clean-ups, then run again | the calls left with no clean-up result, and those clean-ups | those answers |
| A test added to a file | that file's discovery; the new call | those answers |
| Ten times more unrelated history | nothing | nothing |

Real work takes real time. A cold graph for sixty thousand tests is large. The claim is that no part of it is done twice.

## What the code looks like

These follow from the principles and make the wrong program impossible to write.

- **One way to make an answer.** `answer(question, scope, value)`. A scope is opened for one question and closed when its computation ends. Reads land in the innermost open scope. A question computed inside another appears in the outer scope as one dependency on its answer. No code assembles a dependency list.
- **One module per question.** Each takes the question's parameters and nothing else. Discovery is handed a path. It cannot see the run's filters, because they are not passed to it.
- **One place sees the run's options.** The plugin, which also holds every pytest hook, and what it runs for a person. It chooses among answers; it never shapes one. A question never receives a config object.
- **One definition of a node.** Its types are generated from the server's API document and its name is computed one way, for every part of the code.
- **One place talks to the server.** The generated wire. The core speaks to a store of three verbs: is this answered, publish this answer, what is left.
- **No state outlives a question** except the answers themselves.

## Counterexamples every change must pass

Each names a case a wrong program gets wrong.

1. When two overlapping pull requests run together and a newer run fails a test a peer had passed, the run reports that test failed. The input root never changes.
2. When a guard that read A starts to read B, never seen before, a later change to B runs the test again and a later change to A does not.
3. When an unused sibling, the consumed value and the guard are each changed alone, only the last two run the test again.
4. When two unrelated revisions each produced one input of a question and a third holds both inputs, its run answers the question without running either producer again.
5. When a producer changes and the value its consumer reads stays the same, the tests of the consumer are answered earlier.
6. When a session fixture's clean-up fails after four thousand tests passed, the four thousand call answers stay published and the run reports the tests that require the clean-up failed.
7. When the connection to the server drops and returns during any of these transitions, the run ends with the same report and exit code as without the drop.
8. The same run, with ten times more unrelated history, does the same work.
9. When a run of main opened with `keep` `main` is run again after a pull request that shared a test with it has closed and 14 days and a removal pass have gone by, it finds the shared test answered and computes nothing for it. The pull request's own test and its nodes are gone, and the stored bytes are fewer than before. *(Server: tested by the server.)*
10. When two tests call a memoised function and what it read changes, both run again whichever of them ran first.
11. When CI writes a left-out `.env` with other bytes, only the tests that read it run. An unchanged run computes nothing.

## Limits of observation

These are places where a read is not seen, or a verdict is not judged again. The first two rest on an assumption about the project: tests share state only through fixtures, imports and memoised functions.

- **A check that a path exists** raises no event. A question that calls one consumes `listing:<directory>` for the directory it looked in. When a file that a test only looked for with `os.path.exists` appears, the next run runs that test again.
- **A value memoised in the process** is used later without its code running. Observation never replaces a class that code outside the plugin can see, because libraries such as pydantic tell classes apart by identity. `functools.cached_property` therefore stays the [standard class](https://docs.python.org/3/library/functools.html#functools.cached_property): the plugin watches its `__get__` and gives it `__set__` and `__delete__`, so that every access comes through `__get__` ([descriptors](https://docs.python.org/3/howto/descriptor.html)). The functions `functools.lru_cache` and `functools.cache` are replaced before the project is imported. Beside each value is kept what computing it consumed. Computing it is not a question of its own: every question that is given the value, the first one included, consumes what computing it consumed. When what a memoised value was computed from changes, the next run runs every test that was given the value, not only the one that computed it.
- **A cache the project wrote itself,** such as a module-level dictionary, is not seen: only the question that fills it consumes what filling it read. *Assumed:* the project keeps no such cache between tests. *A wrong pass:* a test that was given the cached value is still reported passed after what filled the cache changes, and run alone on the new facts it would fail.
- **A finaliser's verdict on several calls together,** such as at most ten queries across a session. A run of some of the calls judges only those. *Assumed:* a finaliser judges each call by what that call did. *A wrong pass:* the changed calls pass among themselves although all the calls together would now fail.
- **Fixture set-up and clean-up** are observed through pytest's own hooks for them, and through nothing private where a hook exists.
- **Environment names that pytest or the terminal set for the process itself** (`COLUMNS`, `LINES`, `PYTEST_CURRENT_TEST`) are consumed by the question that read them like any other name. When only `COLUMNS` differs between two runs and no test read it, the second run reports every test as answered earlier.

Both wrong passes are caught with standard means: a scheduled run of main with `pytest --testtorrent-again`, in a random order from a plugin such as pytest-randomly. Every test runs, so the finaliser judges all its calls together. A test that reads a cache meets the new facts in the orders that fill the cache from them, so random orders find it over time, not on every run. A failure found there is the answer every later run finds. When a test is still reported passed from a project's own module-level cache although it would now fail alone, a run with `--testtorrent-again` that selects it alone reports it failed, and the next ordinary run reports it failed. When a finaliser that judges all calls together has passed on only the changed calls although all of them would fail it, a run of all of them with `--testtorrent-again` reports them failed, and the next ordinary run reports them failed. `--testtorrent-why <test id>` then prints what that answer consumed and who answered it.

## What is kept

Storage follows reachability, the same way work follows the change. Age alone removes nothing that can still be reached: an old answer is a valid answer. When a test was last run more than 14 days ago and a kept run still reaches its answer, the next run reports it as answered earlier.

A **kept run** is one of these:

- every open run;
- every closed run, for 14 days after it closed;
- the newest closed run of each kept line, for as long as it is the newest. A run joins a line by opening with `keep`; the CI of the line you keep opens with `keep` and that line's name, such as `main`, so the line keeps its current graph however rarely it runs.

A kept run keeps its root, its goals, its plan and every node they reach, and for each question it asks, the answers its inputs find, with their observations, report text and dependencies, including the answers those depend on. So an answer outlives the pull request that produced it: closing a pull request removes that run's interest and nothing else. When the run of a closed pull request is repeated within 14 days, it computes nothing.

An open run that reports nothing for 24 hours is cancelled, so an abandoned run keeps nothing for ever. When a run has been killed and silent for more than 24 hours, a new run still reports as answered earlier the tests it had finished.

Everything no kept run keeps is removed by a pass that runs every 60 minutes, outside any request's path. When 14 days and a removal pass have gone by since the only run of a pull request's own test, a new run of it runs the test again. A node shared with a kept run stays.

A person watches it in the server's metrics: `testtorrent.store.bytes`, `testtorrent.store.nodes`, `testtorrent.retention.removed_nodes` and `testtorrent.retention.last_pass`.

The server keeps this promise. Its settings, its measure of bytes and its tests are on its [retention page](https://github.com/firebirdai/testmon-server/blob/feat/live-graph-answers/docs/retention.md), on the server's branch until it is merged.
