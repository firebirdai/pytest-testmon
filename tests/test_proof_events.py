import json
from collections import deque
from contextlib import contextmanager
from http.client import IncompleteRead
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from testmon.proof_events import ProofEvents

pytest_plugins = ("pytester",)


def test_proof_file_order_spreads_equal_sized_work_without_moving_fixture_groups():
    pytest.importorskip("xdist")
    from testmon.proof_scheduler import ProofLoadFileScheduling

    def tests(filename, count):
        return deque(f"{filename}::test_{index}" for index in range(count))

    files = {
        **{f"test_proof_{i}.py": tests(f"test_proof_{i}.py", 2) for i in range(12)},
        "test_independent.py": tests("test_independent.py", 2),
        "test_large.py": tests("test_large.py", 8),
    }
    managed = {
        case
        for filename, cases in files.items()
        if "proof_" in filename
        for case in cases
    }
    scheduler = object.__new__(ProofLoadFileScheduling)
    scheduler.config = SimpleNamespace(option=SimpleNamespace(loadscopereorder=True))
    scheduler.events = SimpleNamespace(
        owner="first-run", requested=managed, joined=set(), available=set()
    )
    first_order = scheduler._order_file_groups(files)
    assert scheduler._order_file_groups(files) == first_order
    assert [scope for scope, _ in first_order[:2]] == [
        "test_large.py",
        "test_independent.py",
    ]
    scheduler.events.owner = "second-run"
    second_order = scheduler._order_file_groups(files)
    assert second_order != first_order
    assert dict(second_order) == dict(first_order) == files
    scheduler.config.option.loadscopereorder = False
    assert scheduler._order_file_groups(files) == list(files.items())
    scheduler.config.option.loadscopereorder = True
    scheduler.events.requested = set()
    assert [scope for scope, _ in scheduler._order_file_groups(files)] == [
        "test_large.py",
        *[scope for scope in files if scope != "test_large.py"],
    ]


def test_published_read_does_not_claim_or_certify_and_rechecks_reuse(monkeypatch):
    node = "example.py::case"
    manifest = {"fact": node, "classname": "example", "name": "case"}
    events = ProofEvents(
        "http://localhost/v2/proofs", "test-key", {node: manifest}, published=True
    )
    requests = []

    def call(operation, payload):
        requests.append((operation, payload))
        evidence = "pass" if len(requests) == 1 else None
        return [{"fingerprint": "matching-fingerprint", "evidence": evidence}]

    monkeypatch.setattr(events, "call", call)
    events.plan([node])
    assert node in events.available
    assert not events.owned
    assert events.reuse_before_dispatch(node)
    events.publish([], node, failed=True)
    assert events.unverified_reuse() == {node}
    assert requests == [("lookup", {"manifests": [manifest]})] * 2


def test_published_serial_consumer_does_not_claim_a_missing_result(monkeypatch):
    node = "example.py::case"
    manifest = {"fact": node, "classname": "example", "name": "case"}
    events = ProofEvents(
        "http://localhost/v2/proofs", "test-key", {node: manifest}, published=True
    )
    requests = []

    def call(operation, payload):
        requests.append(operation)
        if operation == "plan":
            return [{"fingerprint": "matching-fingerprint", "state": "claimed"}]
        return [{"fingerprint": "matching-fingerprint", "evidence": None}]

    monkeypatch.setattr(events, "call", call)
    events.plan([node])
    assert node in events.joined
    events.pytest_runtest_setup(SimpleNamespace(nodeid=node))
    assert requests == ["lookup"]


@pytest.mark.parametrize("workers", [(), ("-n", "16", "--dist", "loadfile")])
@pytest.mark.parametrize("verified", [False, True])
def test_managed_cases_survive_warm_native_selection(
    pytester, monkeypatch, workers, verified
):
    if workers:
        pytest.importorskip("xdist")
    pytester.makepyfile(
        test_managed="""
            from pathlib import Path

            def test_managed():
                assert not Path("failing-input").exists()

            def test_unmanaged_in_same_file():
                pass
        """,
        test_unrelated="def test_unrelated(): pass",
    )
    pytester.runpytest_inprocess("--testmon", *workers).assert_outcomes(passed=3)
    pytester.runpytest_inprocess("--testmon", *workers).assert_outcomes(passed=0)

    node = "test_managed.py::test_managed"
    spec = {
        "fact": node,
        "classname": "test_managed",
        "name": "test_managed",
        "scope": "warm-native",
        "recipe": "test",
        "revision": "test",
        "inputs": [],
    }
    path = pytester.path / "manifest.json"
    path.write_text(json.dumps({node: spec}))
    if not verified:
        (pytester.path / "failing-input").touch()
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TESTMON_V2_PROOF_SOURCE", "published")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    requests = []

    def call(_events, operation, payload):
        requests.append(operation)
        assert operation == "lookup" and payload["manifests"] == [spec]
        return [
            {"fingerprint": "managed", "evidence": "verified" if verified else None}
        ]

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        "--testmon", "-p", "testmon.proof_events", *workers
    )
    result.assert_outcomes(passed=0, failed=int(not verified))
    assert result.ret == int(not verified)
    assert requests == (["lookup", "lookup"] if verified else ["lookup"])


def test_file_recipe_preserves_managed_cases_in_a_warm_xdist_collection(
    pytester, monkeypatch
):
    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_managed="def test_selected(): pass\ndef test_filtered_out(): pass",
        test_independent="def test_unmanaged(): pass",
    )
    workers = ("--testmon", "--testmon-forceselect", "-n", "16", "--dist", "loadfile")
    pytester.runpytest_inprocess(*workers).assert_outcomes(passed=3)
    pytester.runpytest_inprocess(*workers).assert_outcomes(passed=0)

    recipe = {
        "scope": "managed-file",
        "recipe": "complete-test-file",
        "revision": "test",
        "inputs": [{"path": "whole-file-context", "digest": "example"}],
    }
    manifest = pytester.path / "manifest.json"
    manifest.write_text(json.dumps({"test_managed.py": recipe}))
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    calls = []

    def call(_events, operation, payload):
        calls.append((operation, payload))
        return (
            [{"state": "claimed", "fingerprint": "selected"}]
            if operation == "plan"
            else {
                "state": "certified",
                "fingerprint": "selected",
            }
        )

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        *workers, "-p", "testmon.proof_events", "-k", "test_selected"
    )
    result.assert_outcomes(passed=1)
    assert [operation for operation, _ in calls] == ["plan", "certify"]
    assert calls[0][1]["manifests"] == [
        {
            **recipe,
            "fact": "test_managed.py::test_selected",
            "classname": "test_managed",
            "name": "test_selected",
        }
    ]


@pytest.mark.parametrize("reorder", [False, True])
@pytest.mark.parametrize(
    "source, expected_operation", [("published", "lookup"), ("project", "plan")]
)
def test_proof_planning_can_overlap_independent_file(
    pytester, monkeypatch, reorder, source, expected_operation
):
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_independent="""
            from pathlib import Path

            def test_start():
                Path("independent-started").touch()

            def test_end():
                pass
        """,
        test_managed="def test_cached(): assert False",
    )
    node = "test_managed.py::test_cached"
    path = pytester.path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_managed",
                    "name": "test_cached",
                    "scope": "published",
                    "recipe": "test",
                    "revision": "test",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TESTMON_V2_PROOF_SOURCE", source)
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    calls = []

    def call(_events, operation, payload):
        assert operation == expected_operation
        calls.append(operation)
        if len(calls) == 1:
            started = Path("independent-started")
            if reorder:
                deadline = monotonic() + 3
                while not started.is_file() and monotonic() < deadline:
                    sleep(0.01)
            assert started.is_file() is reorder
        return [{"fingerprint": node, "evidence": "verified", "state": "reused"}]

    monkeypatch.setattr(ProofEvents, "call", call)
    options = [] if reorder else ["--no-loadscope-reorder"]
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "16", "--dist", "loadfile", *options
    )
    result.assert_outcomes(passed=2)
    assert calls == [expected_operation] * 2


@pytest.mark.parametrize(
    "source, expected_operation", [("published", "lookup"), ("project", "plan")]
)
def test_managed_file_starts_before_later_lookup_completes(
    pytester, monkeypatch, source, expected_operation
):
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    names = [("test_a_ready", "test_start"), ("test_a_ready", "test_end")]
    names.extend(("test_b_cached", f"test_cached_{index}") for index in range(62))
    names.append(("test_c_later", "test_cached"))
    pytester.makepyfile(
        test_a_ready="""
            from pathlib import Path

            def test_start():
                Path("managed-started").touch()

            def test_end():
                pass
        """,
        test_b_cached="\n".join(
            f"def test_cached_{index}(): assert False" for index in range(62)
        ),
        test_c_later="def test_cached(): assert False",
    )
    manifest = {}
    for module, name in names:
        node = f"{module}.py::{name}"
        manifest[node] = {
            "fact": node,
            "classname": module,
            "name": name,
            "scope": "published",
            "recipe": "test",
            "revision": "test",
            "inputs": [],
        }
    path = pytester.path / "manifest.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TESTMON_V2_PROOF_SOURCE", source)
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    calls = []

    def call(_events, operation, payload):
        if operation == "certify-batch":
            return [
                {"outcome": call(_events, "certify", report)}
                for report in payload["certificates"]
            ]
        if operation == "certify":
            return {"state": "certified", "fingerprint": payload["manifest"]["fact"]}
        assert operation == expected_operation
        calls.append(len(payload["manifests"]))
        if len(calls) == 2:
            started = Path("managed-started")
            deadline = monotonic() + 3
            while not started.is_file() and monotonic() < deadline:
                sleep(0.01)
            assert started.is_file()
        return [
            {
                "fingerprint": item["fact"],
                "evidence": None if item["classname"] == "test_a_ready" else "verified",
                "state": "claimed" if item["classname"] == "test_a_ready" else "reused",
            }
            for item in payload["manifests"]
        ]

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "16", "--dist", "loadfile"
    )
    result.assert_outcomes(passed=2)
    assert calls == [64, 1, 63]


@pytest.mark.parametrize(
    "checkout",
    [
        "matching",
        "stale",
        "dirty",
        "dirty-during",
        "untracked",
        "untracked-during",
        "ignored",
    ],
)
@pytest.mark.parametrize(
    "source, operation", [("project", "plan"), ("published", "lookup")]
)
def test_ci_proof_requires_the_checked_out_revision(
    pytester, monkeypatch, checkout, source, operation
):
    from hashlib import sha256
    from subprocess import check_output

    pytest.importorskip("xdist")

    def git(*arguments):
        return check_output(
            ["git", "-C", str(pytester.path), *arguments], text=True
        ).strip()

    pytester.makepyfile(
        test_guard="""
            from pathlib import Path

            def test_value():
                assert Path("input.txt").read_bytes() == b"reviewed"
                assert not list(Path.cwd().glob("extra-*.txt"))
        """
    )
    data = pytester.path / "input.txt"
    data.write_bytes(b"reviewed")
    if checkout in {"dirty-during", "untracked-during"}:
        edit = (
            'Path("input.txt").write_bytes(b"changed")'
            if checkout == "dirty-during"
            else 'Path("extra-input.txt").write_bytes(b"changed")'
        )
        pytester.makepyfile(
            test_edit=f"""
                from pathlib import Path

                def test_edit():
                    {edit}
            """
        )
    (pytester.path / ".gitignore").write_text(
        ".pytest_cache/\n__pycache__/\nci-timing.json\n"
    )
    git("init", "-q")
    git("add", "test_guard.py", "input.txt", ".gitignore")
    if checkout in {"dirty-during", "untracked-during"}:
        git("add", "test_edit.py")
    git(
        "-c",
        "user.name=Proof Test",
        "-c",
        "user.email=proof@example.test",
        "commit",
        "-qm",
        "Reviewed inputs",
    )
    manifest_revision = git("rev-parse", "HEAD")
    if checkout in {"dirty", "stale"}:
        data.write_bytes(b"changed")
        if checkout == "stale":
            git("add", "input.txt")
            git(
                "-c",
                "user.name=Proof Test",
                "-c",
                "user.email=proof@example.test",
                "commit",
                "-qm",
                "Change the proof input",
            )

    if checkout == "untracked":
        (pytester.path / "extra-input.txt").write_bytes(b"changed")
    if checkout == "ignored":
        (pytester.path / "ci-timing.json").write_text("{}")
    node = "test_guard.py::test_value"
    path = pytester.path.with_name(f"{pytester.path.name}-manifest.json")
    path.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_guard",
                    "name": "test_value",
                    "scope": "published",
                    "recipe": "test",
                    "revision": manifest_revision,
                    "inputs": [
                        {"path": "input.txt", "digest": sha256(b"reviewed").hexdigest()}
                    ],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TESTMON_V2_PROOF_SOURCE", source)
    receipt = pytester.path.with_name(f"{pytester.path.name}-receipt.json")
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    monkeypatch.setenv("TESTMON_BACKEND", "net")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", git("rev-parse", "HEAD"))
    requests = []

    def call(_events, operation, payload):
        requests.append(operation)
        return [
            {"state": "reused", "fingerprint": "test-proof", "evidence": "verified"}
        ]

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "16", "--dist", "loadfile"
    )
    assert result.ret == int(checkout not in {"matching", "ignored"})
    result.assert_outcomes(
        passed=int(checkout in {"dirty-during", "untracked-during"}),
        failed=int(checkout in {"dirty", "stale", "untracked"}),
    )
    expected_requests = {
        "matching": [operation, operation],
        "ignored": [operation, operation],
        "dirty-during": [operation],
        "untracked-during": [operation],
    }
    assert requests == expected_requests.get(checkout, [])
    assert json.loads(receipt.read_text())["invalidated"] == (
        [node] if checkout in {"dirty-during", "untracked-during"} else []
    )


def test_watch_reconnects_for_unresolved_fingerprints_without_replaying_delivery(
    monkeypatch,
):
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
    events.joined = {"case_a", "case_b"}
    events.fingerprints = {"case_a": "first", "case_b": "second"}
    requests = []
    first = b'data: {"fingerprint":"first","evidence":"accepted"}\n'
    second = b'data: {"fingerprint":"second","evidence":"accepted"}\n'

    def interrupted():
        yield first
        raise IncompleteRead(b"")

    @contextmanager
    def open_watch(request, *, timeout):
        requests.append(json.loads(request.data)["fingerprints"])
        assert len(requests) <= 2
        if len(requests) == 1:
            yield interrupted()
        else:
            yield iter((first, b"data: \xff\n", b"data: []\n", second, second))

    monkeypatch.setattr("urllib.request.urlopen", open_watch)
    events.watch_joined()

    assert requests == [["first", "second"], ["second"]]
    assert events.notifications.get_nowait() == "case_a"
    assert events.notifications.get_nowait() == "case_b"
    assert events.notifications.empty()


def test_watch_does_not_retry_rejected_credentials(monkeypatch):
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
    events.joined = {"case"}
    events.fingerprints = {"case": "key"}
    requests = []

    def reject(*args, **kwargs):
        requests.append(args)
        assert len(requests) == 1
        raise HTTPError(
            "http://localhost/v2/proofs/watch", 403, "Forbidden", None, None
        )

    monkeypatch.setattr("urllib.request.urlopen", reject)
    events.watch_joined()
    assert len(requests) == 1
    assert events.notifications.empty()


@pytest.mark.parametrize("workers", [(), ("-n", "16", "--dist", "loadfile")])
@pytest.mark.parametrize("fixture_failed", [False, True])
@pytest.mark.parametrize("fixture_scope", ["module", "session"])
def test_shared_fixture_must_finalize_before_publishing(
    pytester, monkeypatch, workers, fixture_failed, fixture_scope
):
    from pathlib import Path

    if workers:
        pytest.importorskip("xdist")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    fixture = f"""
        from pathlib import Path
        from time import monotonic, sleep
        import pytest

        @pytest.fixture(scope="{fixture_scope}")
        def resource():
            yield
            deadline = monotonic() + 3
            while not Path("independent-published").exists() and monotonic() < deadline:
                sleep(0.01)
            assert Path("independent-published").exists()
            Path("fixture-finalized").touch()
            assert not Path("fail-fixture").exists()
    """
    if fixture_failed:
        (pytester.path / "fail-fixture").touch()
    pytester.makepyfile(
        test_fixture=fixture
        + """

        @pytest.fixture(scope="class")
        def inner_resource(resource):
            yield

        class TestSetup:
            def test_first(self, inner_resource):
                pass

        def test_second(resource):
            pass
        """,
        test_independent="def test_independent(): pass",
    )
    manifest = {}
    for node, classname, name in (
        (
            "test_fixture.py::TestSetup::test_first",
            "test_fixture.TestSetup",
            "test_first",
        ),
        ("test_fixture.py::test_second", "test_fixture", "test_second"),
        (
            "test_independent.py::test_independent",
            "test_independent",
            "test_independent",
        ),
    ):
        manifest[node] = {
            "fact": node,
            "classname": classname,
            "name": name,
            "scope": "fixture-test",
            "recipe": "test",
            "revision": "test",
            "inputs": [],
        }
    path = pytester.path / "manifest.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    passes = {}
    failures = []

    def call(_events, operation, payload):
        if operation == "plan":
            return [
                {"state": "claimed", "fingerprint": item["fact"]}
                for item in payload["manifests"]
            ]
        if operation == "certify-batch":
            return [
                {"outcome": call(_events, "certify", report)}
                for report in payload["certificates"]
            ]
        assert operation == "certify"
        item = payload["manifest"]
        if "<failure" in payload["junit"]:
            failures.append(item["name"])
            return {"state": "withdrawn", "fingerprint": item["fact"]}
        passes[item["name"]] = Path("fixture-finalized").exists()
        if item["name"] == "test_independent":
            Path("independent-published").touch()
        return {"state": "certified", "fingerprint": item["fact"]}

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        *(("-p", "xdist") if workers else ()),
        "-p",
        "testmon.proof_events",
        *workers,
        "test_independent.py",
        "test_fixture.py",
    )
    assert result.ret == (
        pytest.ExitCode.TESTS_FAILED if fixture_failed else pytest.ExitCode.OK
    )
    assert passes["test_independent"] is False
    if fixture_failed:
        assert failures == ["test_second"]
        assert set(passes) == {"test_independent"}
    else:
        assert not failures
        assert passes["test_first"] and passes["test_second"]


@pytest.mark.parametrize("workers", [(), ("-n", "16", "--dist", "loadfile")])
def test_completed_module_fixture_can_publish_during_remaining_work(
    pytester, monkeypatch, workers
):
    from pathlib import Path

    if workers:
        pytest.importorskip("xdist")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    pytester.makepyfile(
        test_closed="""
            from pathlib import Path
            from time import monotonic, sleep
            import pytest

            @pytest.fixture(scope="module", params=["first", "second"])
            def closed_resource(request):
                yield request.param

            def test_verified(closed_resource):
                if closed_resource == "second":
                    deadline = monotonic() + 3
                    while not Path("published-first").exists() and monotonic() < deadline:
                        sleep(0.01)
                    assert Path("published-first").exists()
        """,
        test_remaining="""
            from pathlib import Path
            from time import monotonic, sleep

            def test_remaining():
                deadline = monotonic() + 3
                while not Path("published-second").exists() and monotonic() < deadline:
                    sleep(0.01)
                assert Path("published-second").exists()
        """,
    )
    names = ("test_verified[first]", "test_verified[second]")
    path = pytester.path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                f"test_closed.py::{name}": {
                    "fact": f"test_closed.py::{name}",
                    "classname": "test_closed",
                    "name": name,
                    "scope": "fixture-test",
                    "recipe": "test",
                    "revision": "test",
                    "inputs": [],
                }
                for name in names
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(path))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def call(_events, operation, payload):
        if operation == "plan":
            return [
                {"state": "claimed", "fingerprint": item["fact"]}
                for item in payload["manifests"]
            ]
        if operation == "certify-batch":
            return [
                {"outcome": call(_events, "certify", report)}
                for report in payload["certificates"]
            ]
        assert operation == "certify" and "<failure" not in payload["junit"]
        item = payload["manifest"]
        parameter = item["name"].partition("[")[2].removesuffix("]")
        Path(f"published-{parameter}").touch()
        return {"state": "certified", "fingerprint": item["fact"]}

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        *(("-p", "xdist") if workers else ()),
        "-p",
        "testmon.proof_events",
        *workers,
        "test_closed.py",
        "test_remaining.py",
    )
    result.assert_outcomes(passed=3)


def test_join_does_not_block_independent_work_and_reports_after_teardown(monkeypatch):
    manifest = {
        f"example.py::{node}": {
            "fact": f"example.py::{node}",
            "classname": "example",
            "name": node,
        }
        for node in ("shared", "independent", "reused")
    }
    calls = []
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)

    def call(operation, payload):
        calls.append((operation, payload))
        if operation == "plan":
            if payload["manifests"] == [manifest["example.py::reused"]]:
                return [{"state": "reused", "fingerprint": "third"}]
            return [
                {"state": "joined", "fingerprint": "first"},
                {"state": "claimed", "fingerprint": "second"},
                {"state": "reused", "fingerprint": "third"},
            ]
        return {"state": "certified", "fingerprint": "verified"}

    monkeypatch.setattr(events, "call", call)
    deselected = []
    config = SimpleNamespace(
        hook=SimpleNamespace(
            pytest_deselected=lambda *, items: deselected.extend(items)
        )
    )
    items = [SimpleNamespace(nodeid=node) for node in manifest]
    events.pytest_collection_modifyitems(None, config, items)
    assert [item.nodeid for item in items] == [
        "example.py::independent",
        "example.py::shared",
    ]
    assert [item.nodeid for item in deselected] == ["example.py::reused"]
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(nodeid="example.py::independent", when=when, passed=True)
        )
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=0))
    assert [operation for operation, _ in calls] == ["plan", "certify", "plan"]
    assert 'name="independent"' in calls[1][1]["junit"]


@pytest.mark.parametrize(
    "outcome", ["failed_teardown", "unexpected_pass", "skipped_subtest"]
)
def test_only_clean_passes_are_published(monkeypatch, outcome):
    manifest = {"candidate": {"classname": "example", "name": "candidate"}}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)
    events.owned.add("candidate")
    calls = []

    def record(*args):
        calls.append(args)
        return {"state": "certified", "fingerprint": "verified"}

    monkeypatch.setattr(events, "call", record)
    for when in ("setup", "call", "teardown"):
        report = SimpleNamespace(nodeid="candidate", when=when, passed=True)
        if outcome == "skipped_subtest" and when == "call":
            # A skipped subtest is followed by a passing report for its parent call.
            events.pytest_runtest_logreport(
                SimpleNamespace(nodeid="candidate", when="call", passed=False)
            )
        if outcome == "failed_teardown" and when == "teardown":
            report.passed = False
        if outcome == "unexpected_pass" and when == "call":
            report.wasxfail = ""
        events.pytest_runtest_logreport(report)
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=0))
    assert calls == []


def test_ready_passes_batch_without_holding_the_first_proof(monkeypatch):
    from threading import Event

    manifests = {
        name: {"fact": name, "classname": "example", "name": name}
        for name in ("first", "second", "third", "failed", "last")
    }
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifests)
    events.owned.update(manifests)
    events.fingerprints.update({name: name for name in manifests})
    first_started = Event()
    release_first = Event()
    calls = []

    def call(operation, payload):
        if operation == "certify-batch":
            facts = [batch["manifest"]["fact"] for batch in payload["certificates"]]
            calls.append((operation, facts))
            return [
                {
                    "error": None,
                    "outcome": {"state": "certified", "fingerprint": "second"},
                },
                {"error": "ProofVetoed", "outcome": None},
            ]
        fact = payload["manifest"]["fact"]
        calls.append((operation, fact))
        if fact == "first":
            first_started.set()
            assert release_first.wait(3)
        if fact == "failed":
            assert "<failure" in payload["junit"]
            return {"state": "withdrawn", "fingerprint": fact}
        return {"state": "certified", "fingerprint": fact}

    monkeypatch.setattr(events, "call", call)
    events.publish(events.reports, "first")
    try:
        assert first_started.wait(3)
        for name in ("second", "third"):
            events.publish(events.reports, name)
        events.publish(events.withdrawals, "failed", failed=True)
        events.publish(events.reports, "last")
    finally:
        release_first.set()
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=1))
    assert calls == [
        ("certify", "first"),
        ("certify-batch", ["second", "third"]),
        ("certify", "failed"),
        ("certify", "last"),
    ]
    assert events.certified == ["first", "second", "last"]


def test_a_failure_is_reported_so_the_proof_can_be_withdrawn(monkeypatch):
    manifest = {"candidate": {"classname": "example", "name": "candidate"}}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)
    calls = []

    def reject(operation, payload):
        if operation == "plan":
            raise HTTPError("url", 503, "busy", {}, None)
        calls.append((operation, payload["junit"]))
        raise HTTPError("url", 422, "JUnitFailed", {}, None)

    monkeypatch.setattr(events, "call", reject)
    assert events.try_call("plan", {}) is None
    # This runner never claimed the test: a failure still has to reach the server.
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(
                nodeid="candidate",
                when=when,
                passed=when != "call",
                failed=when == "call",
            )
        )
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=1))
    assert [operation for operation, _ in calls] == ["certify"]
    assert "<failure" in calls[0][1]


def proof_run(pytester, monkeypatch, url):
    import json

    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "test_a.py::test_a": {
                    "fact": "test_a.py::test_a",
                    "classname": "test_a",
                    "name": "test_a",
                    "scope": "s",
                    "recipe": "r",
                    "revision": "v",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", url)
    monkeypatch.setenv("TMNET_API_KEY", "test-key")


def test_unreachable_proof_api_runs_the_tests(pytester, monkeypatch):
    pytester.makepyfile(test_a="def test_a():\n    pass")
    # Port 9 on loopback has no listener.
    proof_run(pytester, monkeypatch, "http://127.0.0.1:9/v2/proofs")
    result = pytester.runpytest_inprocess("-p", "testmon.proof_events")
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)


def test_busy_proof_api_at_publication_does_not_fail_the_run(pytester, monkeypatch):
    pytester.makepyfile(test_a="def test_a():\n    pass")
    proof_run(pytester, monkeypatch, "http://127.0.0.1:9/v2/proofs")

    def busy(_events, operation, _payload):
        if operation == "plan":
            return [{"state": "claimed", "fingerprint": "a"}]
        raise HTTPError("url", 503, "busy", {}, None)

    monkeypatch.setattr(ProofEvents, "call", busy)
    result = pytester.runpytest_inprocess("-p", "testmon.proof_events")
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)


def test_late_reuse_keeps_native_dependencies(pytester, monkeypatch):
    pytester.makepyfile(
        lib="def value():\n    return 1",
        test_a="from lib import value\n\ndef test_a():\n    assert value()",
    )
    pytester.runpytest_subprocess("--testmon").assert_outcomes(passed=1)
    pytester.makepyfile(lib="def value():\n    return 2")
    pytester.makeconftest(
        """
        from testmon.proof_events import ProofEvents

        def call(events, operation, payload):
            state = "reused" if payload.get("speculate") else "joined"
            return [{"state": state, "fingerprint": "a"}]

        ProofEvents.call = call
        """
    )
    with monkeypatch.context() as proofs:
        proof_run(pytester, proofs, "http://127.0.0.1:9/v2/proofs")
        result = pytester.runpytest_subprocess(
            "--testmon", "-p", "testmon.proof_events"
        )
        result.assert_outcomes(skipped=1)
    # Without the proof, the changed library must still select the test.
    pytester.runpytest_subprocess("--testmon").assert_outcomes(passed=1)


def test_empty_execution_succeeds_only_if_every_managed_test_has_a_proof(
    monkeypatch, tmp_path
):
    import json

    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    session = SimpleNamespace(exitstatus=pytest.ExitCode.NO_TESTS_COLLECTED)
    manifests = {name: {"fact": name} for name in ("a", "b")}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifests)
    events.fingerprints = {"a": "a", "b": "b"}
    monkeypatch.setattr(
        events,
        "call",
        lambda _op, payload: [
            {"state": "reused", "fingerprint": item["fact"]}
            for item in payload["manifests"]
        ],
    )
    events.only_proofs = True
    events.requested = {"a", "b"}
    events.reused = {"a"}
    events.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED
    events.reused.add("b")
    events.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.OK
    assert json.loads(receipt.read_text())["reused"] == ["a", "b"]


@pytest.mark.parametrize("field", ["fact", "classname", "name"])
def test_rejects_mismatched_test_identity_before_planning(field, monkeypatch):
    node = "tests/example.py::TestCase::test_one"
    manifest = {"fact": node, "classname": "tests.example.TestCase", "name": "test_one"}
    manifest[field] = "another_test"
    events = ProofEvents("http://localhost", "key", {node: manifest})
    monkeypatch.setattr(events, "call", lambda *_: pytest.fail("unexpected plan"))
    with pytest.raises(pytest.UsageError, match="identity"):
        events.pytest_collection_modifyitems(None, None, [SimpleNamespace(nodeid=node)])


def test_loadfile_controller_reuses_a_proof_and_publishes_worker_outcome(
    pytester, monkeypatch
):
    import json

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_cached="def test_cached():\n    raise AssertionError('cached test ran')",
        test_fresh="def test_fresh():\n    pass",
    )
    manifest = {}
    for name in ("test_cached", "test_fresh"):
        node = f"{name}.py::{name}"
        manifest[node] = {
            "fact": node,
            "classname": name,
            "name": name,
            "scope": "xdist",
            "recipe": "test",
            "revision": "source",
            "inputs": [],
        }
    manifest_path = pytester.path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest_path))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    publications = []

    def call(_events, operation, payload):
        if operation == "plan":
            return [
                {
                    "state": "reused" if item["name"] == "test_cached" else "claimed",
                    "fingerprint": item["name"],
                }
                for item in payload["manifests"]
            ]
        assert operation == "certify"
        publications.append(payload["manifest"]["name"])
        return {"state": "certified", "fingerprint": "test_fresh"}

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)
    assert publications == ["test_fresh"]
    report = json.loads(receipt.read_text())
    assert report["reused"] == ["test_cached.py::test_cached"]
    assert report["file_dispatch_reuse"] == {
        "collected": 2,
        "initial_lookup": 1,
        "after_lookup": 0,
    }


@pytest.mark.parametrize("last_state", ["joined", "unavailable", "different"])
@pytest.mark.parametrize("workers", [0, 2])
def test_withdrawn_proof_cannot_leave_a_successful_run(
    pytester, monkeypatch, last_state, workers
):
    import json

    if workers:
        pytest.importorskip("xdist")
    pytester.makepyfile(
        test_case="""
        def test_cached():
            raise AssertionError('the cached case ran')

        def test_fresh():
            from pathlib import Path
            Path('fresh-ran').touch()
        """
    )
    node = "test_case.py::test_cached"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_case",
                    "name": "test_cached",
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def call(_events, operation, payload):
        assert operation == "plan"
        if not (pytester.path / "fresh-ran").exists():
            return [{"state": "reused", "fingerprint": "original"}]
        if last_state == "unavailable":
            raise OSError("proof API unavailable")
        if last_state == "different":
            return [{"state": "reused", "fingerprint": "different"}]
        return [{"state": "joined", "fingerprint": "original"}]

    monkeypatch.setattr(ProofEvents, "call", call)
    args = ["-p", "testmon.proof_events"]
    if workers:
        args.extend(["-n", str(workers), "--dist", "loadfile"])
    result = pytester.runpytest_inprocess(*args)
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    report = json.loads(receipt.read_text())
    assert report["reused"] == []
    assert report["invalidated"] == [node]
    assert report["dispatch_reuse"] == {"initial_lookup": 0, "after_lookup": 0}
    assert report["file_dispatch_reuse"] == {
        "collected": 1,
        "initial_lookup": 0,
        "after_lookup": 0,
    }


@pytest.mark.parametrize("cached_count", [0, 3])
def test_xdist_consumes_a_live_proof_before_dispatch(
    pytester, monkeypatch, cached_count
):
    import json
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    independent = """
        from pathlib import Path
        from time import monotonic, sleep

        def test_1():
            Path('worker-started').touch()
            deadline = monotonic() + 5
            while not Path('proof-delivered').exists() and monotonic() < deadline:
                sleep(0.01)
            assert Path('proof-delivered').exists()

        def test_2():
            pass

        def test_3():
            pass
    """
    # Three cached cases make this file the largest in xdist's initial queue.
    names = ["test_joined"] + [f"test_cached_{i}" for i in range(cached_count)]
    pytester.makepyfile(
        test_a=independent,
        test_b=independent,
        test_joined="\n".join(f"def {name}(): assert False" for name in names),
    )
    nodes = {f"test_joined.py::{name}": name for name in names}
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_joined",
                    "name": name,
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
                for node, name in nodes.items()
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def plan(_events, operation, payload):
        assert operation == "plan"
        return [
            {
                "state": "joined"
                if item["name"] == "test_joined" and not Path("worker-started").exists()
                else "reused",
                "fingerprint": item["name"],
            }
            for item in payload["manifests"]
        ]

    def watch(events):
        deadline = monotonic() + 5
        while not Path("worker-started").exists() and monotonic() < deadline:
            sleep(0.01)
        if Path("worker-started").exists():
            events.notifications.put("test_joined.py::test_joined")
            Path("proof-delivered").touch()

    monkeypatch.setattr(ProofEvents, "call", plan)
    monkeypatch.setattr(ProofEvents, "watch_joined", watch)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=6)
    report = json.loads(receipt.read_text())
    assert report["reused"] == sorted(nodes)
    assert report["dispatch_reuse"] == {
        "initial_lookup": cached_count,
        "after_lookup": 1,
    }
    assert report["file_dispatch_reuse"] == {
        "collected": 3,
        "initial_lookup": 0,
        "after_lookup": 1,
    }
    assert report["initial_lookup_seconds"] >= 0


def test_xdist_keeps_file_fixtures_local_and_reuses_a_late_proof(pytester, monkeypatch):
    import json
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_file="""
            from pathlib import Path
            from time import monotonic, sleep
            import pytest

            @pytest.fixture(scope='module', autouse=True)
            def initialized_once():
                with Path('module-fixture').open('x') as marker:
                    marker.write('one worker')

            def test_first():
                Path('started').touch()
                deadline = monotonic() + 5
                while not Path('delivered').exists() and monotonic() < deadline:
                    sleep(0.01)
                assert Path('delivered').exists()

            def test_lookahead():
                pass

            def test_shared():
                pytest.fail('proof arrived while this test was still undispatched')

            def test_remaining():
                pass
        """,
        test_other="def test_other():\n    pass",
    )
    node = "test_file.py::test_shared"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_file",
                    "name": "test_shared",
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def plan(_events, operation, _payload):
        assert operation == "plan"
        return [
            {
                "state": "reused" if Path("delivered").exists() else "joined",
                "fingerprint": "shared",
            }
        ]

    def watch(events):
        deadline = monotonic() + 5
        while not Path("started").exists() and monotonic() < deadline:
            sleep(0.01)
        if Path("started").exists():
            events.notifications.put(node)
            Path("delivered").touch()

    monkeypatch.setattr(ProofEvents, "call", plan)
    monkeypatch.setattr(ProofEvents, "watch_joined", watch)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=4)
    report = json.loads(receipt.read_text())
    assert report["reused"] == [node]
    assert report["file_dispatch_reuse"] == {
        "collected": 2,
        "initial_lookup": 0,
        "after_lookup": 0,
    }


def test_xdist_requeues_the_unsent_file_tail_when_a_worker_crashes(
    pytester, monkeypatch
):
    import json

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_file="""
            import os
            from pathlib import Path

            def test_crash_once():
                if not Path('crashed').exists():
                    Path('crashed').touch()
                    os._exit(11)

            def test_lookahead():
                pass

            def test_tail():
                Path('tail-executed').touch()
        """,
    )
    manifest = pytester.path / "manifest.json"
    manifest.write_text(json.dumps({}))
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    result = pytester.runpytest_inprocess(
        "-p",
        "testmon.proof_events",
        "-n",
        "1",
        "--dist",
        "loadfile",
        "--max-worker-restart",
        "1",
    )
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=3, failed=1)
    assert (pytester.path / "tail-executed").exists()


@pytest.mark.parametrize(
    ("retry_fingerprint", "retry_state", "accepted"),
    [
        ("shared", "speculative", True),
        ("shared", "joined", False),
        ("shared", "reused", False),
        ("different", "speculative", False),
    ],
)
def test_xdist_only_publishes_a_completed_joined_test_with_a_matching_claim(
    pytester, monkeypatch, retry_fingerprint, retry_state, accepted
):
    import json
    from threading import get_ident

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_joined="def test_joined():\n    pass",
        test_independent="def test_independent():\n    pass",
    )
    node = "test_joined.py::test_joined"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_joined",
                    "name": "test_joined",
                    "scope": "recovery",
                    "recipe": "pytest",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(pytester.path / "receipt.json"))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    controller = get_ident()
    published = []

    def call(_events, operation, payload):
        if operation == "plan" and not payload.get("speculate"):
            return [{"state": "joined", "fingerprint": "shared"}]
        assert get_ident() != controller
        if operation == "plan":
            return [{"state": retry_state, "fingerprint": retry_fingerprint}]
        assert operation == "certify"
        published.append(payload["manifest"]["fact"])
        return {"state": "certified", "fingerprint": "shared"}

    monkeypatch.setattr(ProofEvents, "call", call)
    monkeypatch.setattr(ProofEvents, "watch_joined", lambda _: None)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    result.assert_outcomes(passed=2)
    assert published == ([node] if accepted else [])
    receipt = json.loads((pytester.path / "receipt.json").read_text())
    assert receipt["certified"] == (["shared"] if accepted else [])
    assert not receipt["reused"]
