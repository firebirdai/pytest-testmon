"""Sentences M1 to M4 of docs/design/memory.md: a worker holds nothing that grows with the number of tests."""

import json

FIRST, LAST = 200, 1000  # smaller than M1's 1,000 and 10,000, to keep this file under a minute

# Measures inside the run: traced bytes and the size of every container the plugin object reaches.
PROBE = """import collections, gc, json, tracemalloc
import pytest

tracemalloc.start()
seen = 0


def walk(value, name, sizes, done):
    if id(value) in done:
        return
    done.add(id(value))
    if isinstance(value, (dict, list, set, collections.deque)):
        sizes[name] = len(value)
    elif type(value).__module__.startswith("testtorrent"):
        slots = [s for cls in type(value).__mro__ for s in getattr(cls, "__slots__", ())]
        held = getattr(value, "__dict__", {}) | {s: getattr(value, s) for s in slots if hasattr(value, s)}
        for key, inner in held.items():
            walk(inner, name + "." + key, sizes, done)


def pytest_configure(config):
    global CONFIG
    CONFIG = config


@pytest.hookimpl(trylast=True)
def pytest_runtest_logfinish(nodeid):
    global seen
    seen += 1
    if seen in (%d, %d):
        gc.collect()
        row = {"traced": tracemalloc.get_traced_memory()[0], "sizes": {}}
        plugin = CONFIG.pluginmanager.get_plugin("testtorrent-run")
        if plugin:
            walk(plugin, "run", row["sizes"], set())
        with open("probe.jsonl", "a") as log:
            log.write(json.dumps(row) + "\\n")
""" % (FIRST, LAST)


def probe(project, *args, **env):
    (project.root / "probe.jsonl").unlink(missing_ok=True)
    result = project.run("test_a.py", "-p", "no:cacheprovider", *args, **env)
    assert result.code == 0, result.out[-3000:]
    return [json.loads(line) for line in (project.root / "probe.jsonl").read_text().splitlines()]


def toy(project):
    (project.root / "conftest.py").write_text(PROBE)
    # One file, parsed before the first test: what is kept per file does not count as growth per test.
    project.write(test_a="import lib\n" + "".join(f"\ndef test_{i}():\n    assert lib.one() == 1\n" for i in range(LAST)))


def test_m1_a_worker_keeps_at_most_64_bytes_per_test_more_than_testmon_alone_keeps(project, store):
    """Bytes per test, traced, tests 200 to 1,000 (2027-01-01): with the plugin 2,652 (a second run 3,203),
    pytest-testmon alone 6,225, plain pytest 2,072."""
    toy(project)
    slopes = []
    for args, env in (((), {}), (("--testmon",), {"TESTTORRENT_STORE": ""})):
        first, last = probe(project, *args, **env)
        slopes.append((last["traced"] - first["traced"]) / (LAST - FIRST))
    ours, testmon = slopes
    assert ours - testmon < 64, f"with the plugin {ours:.0f} bytes per test, testmon alone {testmon:.0f}"


def test_m2_a_worker_keeps_nothing_about_a_test_after_its_verdict_is_published(project, store):
    toy(project)
    first, last = probe(project)
    assert first["sizes"], "the plugin object was not found"
    # A container that gained entries with the number of tests holds something per test.
    grown = {name: (size, last["sizes"].get(name)) for name, size in first["sizes"].items()
             if last["sizes"].get(name, 0) - size >= (LAST - FIRST) // 10}
    assert grown == {}


def test_m3_a_worker_asks_about_a_test_only_just_before_it_runs_it(project, store):
    project.run("test_a.py")
    for args in ((), ("-n", "2")):
        store.requests.clear()
        result = project.run(*args, "test_a.py")  # named: no collection decision, only the worker's calls
        assert result.code == 0 and result.proved == 2, result.out
        carried = [body.get("tests") or [q["test"] for q in body["questions"]]
                   for path, body, _ in store.sent_by("worker")
                   if path == "/ask" or path == "/records" and body["tests"]]
        assert carried and all(len(tests) == 1 for tests in carried), (args, carried)


def test_m4_a_publish_that_fails_keeps_nothing_in_the_worker(project, store):
    project.write(conftest="""import pytest

@pytest.hookimpl(trylast=True)
def pytest_runtest_logfinish(nodeid):
    worker = CONFIG.pluginmanager.get_plugin("testtorrent-run")
    open("held", "a").write(f"{worker.in_hand is None}\\n")

def pytest_configure(config):
    global CONFIG
    CONFIG = config
""")
    refused = []

    def refuse(path, body):
        if path == "/publish" and any(p["test"] == "test_a.py::test_one" for p in body["proofs"]):
            refused.append(body)
            store.fail = 1

    store.on_request = refuse
    result = project.run("test_a.py")
    assert result.code == 0 and result.executed == 2 and "store unreachable" in result.out, result.out
    assert (project.root / "held").read_text().split() == ["True", "True"]
    assert len(refused) == 1  # not sent again
    assert [k for k in store.verdicts if k[0] == "test_a.py::test_one"] == []
    assert [k for k in store.held() if k[0] == "test_a.py::test_one"]  # it expires by itself
