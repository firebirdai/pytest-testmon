import subprocess
from datetime import datetime, timezone
from hashlib import sha256
from threading import Thread

import pytest

from testmon.consumption import (
    DIRECTORY_INPUT_PREFIX,
    FILE_INPUT_PREFIX,
    file_identity,
    input_identity,
)
from testmon.revision import effective_pytest_configuration
from testmon.revision import PinnedInputs
from testmon.plan import Plan
from testmon.plan.core import Position
from testmon.graph import Node, ProtocolError, canonical_json, paged_group
from testmon.http import Page
from testmon.http.problem import Problem
from testmon.evidence import Attempt, Contribution, Publisher
from testmon.run_api import Event, RunAPI
from testmon.consumption import FileSnapshot, observe_json_property

pytest_plugins = ("pytester",)


def test_effective_pytest_settings_exclude_unrelated_toml_sections(pytester):
    pytester.makeconftest("""
        def pytest_addoption(parser):
            parser.addini("domain_mode", "User plugin setting", default="a")
    """)

    def configuration(sibling, *, pattern="test_*.py", plugin="a", options=()):
        ini = pytester.path / "pyproject.toml"
        ini.write_text(
            "[tool.pytest.ini_options]\n"
            f'python_files = ["{pattern}"]\n'
            f'domain_mode = "{plugin}"\n'
            "[tool.unrelated]\n"
            f'ignore = ["{sibling}"]\n'
        )
        cfg = pytester.parseconfig("-c", str(ini), *options)
        return effective_pytest_configuration(cfg)

    initial = configuration("a")
    assert initial == configuration("b")
    assert initial != configuration("a", pattern="check_*.py")
    assert initial != configuration("a", plugin="b")
    assert initial != configuration("a", options=("-o", "domain_mode=b"))


def test_approved_node_order_digest_and_page_problem_envelopes():
    target = "3" * 64
    node = Node.create(
        "group", {"count": 2, "purpose": "goals"}, [("z", target), ("a", target)]
    )
    expected = (
        f'{{"edges":[{{"role":"a","target":"{target}"}},{{"role":"z","target":"{target}"}}],'
        '"kind":"group","value":{"count":2,"purpose":"goals"}}'
    ).encode()
    assert node.canonical == expected
    assert node.id == sha256(b"proof-graph-v1\0" + expected).hexdigest()
    assert canonical_json({"🛠": 0.1, "ﬀ": 1e-7}) == '{"🛠":0.1,"ﬀ":1e-7}'.encode()
    with pytest.raises(ProtocolError):
        Node.create(
            "group", {"count": 2, "purpose": "goals"}, [("a", target), ("a", target)]
        )
    assert Page.parse({"data": [], "meta": {"nextCursor": None}}).next_cursor is None
    with pytest.raises(ProtocolError):
        Page.parse({"data": [], "nextCursor": None})
    problem = {
        "type": "urn:testmon:problem:stale-plan",
        "status": 412,
        "title": "Outdated plan",
        "detail": "Read the current version",
    }
    assert Problem.parse(problem, 412).status == 412
    with pytest.raises(ProtocolError):
        Problem.parse(problem, 404)


def test_plan_apply_preserves_cursor_and_reopens_after_a_matching_failure():
    q, deps = "1" * 64, "2" * 64
    plan = Plan("a" * 64)
    plan.position = Position("P1", "E1")

    def event(before, version, cursor, state):
        return Event(
            cursor,
            "plan",
            {
                "from": before,
                "version": version,
                "changes": {
                    "data": [
                        {
                            "type": "upsert",
                            "question": q,
                            "fragment": {
                                "question": q,
                                "state": state,
                                "dependencies": deps,
                            },
                        }
                    ],
                    "meta": {"nextCursor": None},
                },
            },
        )

    assert plan.apply(event("P1", "P2", "E2", "satisfied"))
    assert plan.fragments[q]["state"] == "satisfied"
    assert not plan.apply(event("P9", "P10", "E10", "satisfied"))
    assert plan.position == Position("P2", "E2")
    assert plan.apply(event("P2", "P3", "E3", "failed"))
    assert plan.fragments[q]["state"] == "failed"
    assert plan.apply(event("P2", "P3", "E3", "failed"))


def test_peer_activity_prefers_alternatives_only_until_expiry_and_remove(monkeypatch):
    instant = [1_000_000_000.0]
    monkeypatch.setattr("testmon.plan.core.time", lambda: instant[0])
    a, b, deps = "1" * 64, "2" * 64, "3" * 64
    plan = Plan("0" * 64)
    plan.position = Position("initial", "cursor-0")
    plan.fragments.update(
        {q: {"question": q, "state": "runnable", "dependencies": deps} for q in (a, b)}
    )

    def hint(question, cursor, expires):
        return Event(
            cursor,
            "activity",
            {
                "question": question,
                "expiresAt": datetime.fromtimestamp(expires, timezone.utc).isoformat(),
            },
        )

    candidates = ((0, a), (1, b))
    activity = hint(a, "cursor-1", instant[0] + 30)
    assert plan.apply(activity) and plan.apply(activity)
    assert plan.position == Position("initial", "cursor-1")
    assert plan.preferred_offset(1, 2, candidates) == 1
    assert plan.apply(hint(b, "cursor-2", instant[0] + 60))
    assert plan.preferred_offset(1, 2, candidates) == 0
    assert all(item["state"] == "runnable" for item in plan.fragments.values())
    instant[0] += 31
    assert plan.preferred_offset(1, 2, candidates) == 0
    assert plan.preferred_offset(2, 2, ((0, b), (1, a))) == 1

    assert plan.apply(
        Event(
            "cursor-3",
            "plan",
            {
                "from": "initial",
                "version": "after-removal",
                "changes": {
                    "data": [{"type": "remove", "question": b}],
                    "meta": {"nextCursor": None},
                },
            },
        )
    )
    assert plan.position == Position("after-removal", "cursor-3")
    assert set(plan.fragments) == {a}
    assert plan.preferred_offset(2, 2, ((0, b), (1, a))) == 0


def test_plan_recovery_reads_only_delta_at_the_last_applied_version():
    changed, untouched, deps = "1" * 64, "2" * 64, "3" * 64
    plan = Plan("a" * 64)
    plan.position = Position("P1", "E1")
    keep = {"question": untouched, "state": "satisfied", "dependencies": deps}
    plan.fragments[untouched] = keep
    calls = []

    class Peer:
        def plan(self, cursor, *, since):
            calls.append((cursor, since))
            return {
                "input": plan.input,
                "version": "P4",
                "eventCursor": "E4",
                "summary": {},
                "changes": {
                    "data": [
                        {
                            "type": "upsert",
                            "question": changed,
                            "fragment": {
                                "question": changed,
                                "state": "failed",
                                "dependencies": deps,
                            },
                        }
                    ]
                    if cursor
                    else [],
                    "meta": {"nextCursor": None if cursor else "next"},
                },
            }

    plan.refresh(Peer(), incremental=True)
    assert calls == [(None, "P1"), ("next", "P1")]
    assert plan.fragments[untouched] is keep
    assert plan.fragments[changed]["state"] == "failed"
    assert plan.position == Position("P4", "E4")


def test_pin_uses_git_blobs_and_resolves_only_observed_paths(tmp_path):
    for index in range(80):
        (tmp_path / f"tracked-{index}.py").write_text(f"VALUE = {index}\n")
    (tmp_path / "tracked-2.py").chmod(0o755)
    (tmp_path / "linked.py").symlink_to("tracked-2.py")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    pinned = PinnedInputs.read(tmp_path, "test-environment")
    assert len(pinned.files) == 81
    assert pinned.files["tracked-2.py"].object["value"]["type"] == "git-blob:100755"
    assert pinned.files["linked.py"].object["value"]["type"] == "git-blob:120000"
    for source in pinned.files.values():
        assert len(source.object["value"]["digest"]) == 64
    assert pinned.file_reads == pinned.object_reads == 0
    slot = FILE_INPUT_PREFIX + "tracked-4.py"
    observed = file_identity(tmp_path, slot)
    assert pinned.resolve(slot, observed)[0] == pinned.files["tracked-4.py"]
    assert pinned.resolve(slot, observed)[0] == pinned.files["tracked-4.py"]
    assert pinned.file_reads == 0 and pinned.object_reads == 1
    (tmp_path / "tracked-4.py").write_text("VALUE = 44\n")
    assert pinned.resolve(slot, file_identity(tmp_path, slot)) == (None, None)


def test_projected_glob_rechecks_matched_members_against_the_pin(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "only.json").write_text("{}")
    pinned = PinnedInputs.read(tmp_path, "ci")
    pinned.seal("ci", "runtime")
    slot = DIRECTORY_INPUT_PREFIX + '["data","*.json"]'
    before = input_identity(tmp_path, slot)
    value, witness = pinned.resolve(slot, before)
    assert value.object["value"]["type"] == "directory-projection"
    assert witness.id == pinned.directory_witness.id
    (data / "unmatched.txt").write_text("unrelated")
    assert pinned.resolve(slot, input_identity(tmp_path, slot)) == (value, witness)
    (data / "matched.json").write_text("{}")
    assert pinned.resolve(slot, input_identity(tmp_path, slot)) == (None, None)


def test_exchange_never_uploads_on_a_continued_frontier():
    leaf = Node.create("group", {"purpose": "inputs", "count": 0})
    calls = []

    class Peer(RunAPI):
        def __init__(self):
            pass

        def _request(self, method, suffix, body, **kwargs):
            calls.append(body)
            if len(calls) == 1:
                return {
                    "complete": False,
                    "changes": {
                        "data": [{"type": "need", "id": leaf.id}],
                        "meta": {"nextCursor": "old"},
                    },
                }
            if len(calls) == 2:
                assert "cursor" not in body
                assert body["objects"] == [{"id": leaf.id, "node": leaf.object}]
                return {
                    "complete": True,
                    "changes": {
                        "data": [{"type": "accepted", "id": leaf.id}],
                        "meta": {"nextCursor": None},
                    },
                }
            pytest.fail("unexpected duplicate exchange")

    Peer().exchange([leaf.id], {leaf.id: leaf})
    assert len(calls) == 2


def test_projected_property_keeps_untouched_siblings_independent():
    absent = FileSnapshot("settings.json", b'{"sibling": 1}')
    sibling = FileSnapshot("settings.json", b'{"sibling": 2}')
    present_default = FileSnapshot("settings.json", b'{"value": 7}')
    present_null = FileSnapshot("settings.json", b'{"value": null}')
    identity = observe_json_property(absent, "value", 7)
    assert identity == observe_json_property(sibling, "value", 7)
    assert identity != observe_json_property(absent, "value", 8)
    assert identity != observe_json_property(present_default, "value", 7)
    assert observe_json_property(present_default, "value", 7) != observe_json_property(
        present_null, "value", 7
    )


def test_exchange_reuses_a_known_child_of_an_unknown_parent():
    leaf = Node.create("group", {"purpose": "inputs", "count": 0})
    root = Node.create("group", {"purpose": "inputs", "count": 1}, [("child", leaf.id)])
    calls = []

    class Peer(RunAPI):
        def __init__(self):
            pass

        def _request(self, method, suffix, body, **kwargs):
            calls.append(body)
            if body["objects"]:
                assert [entry["id"] for entry in body["objects"]] == [root.id]
                return {
                    "complete": True,
                    "changes": {
                        "data": [{"type": "accepted", "id": root.id}],
                        "meta": {"nextCursor": None},
                    },
                }
            return {
                "complete": False,
                "changes": {
                    "data": [{"type": "need", "id": root.id}],
                    "meta": {"nextCursor": None},
                },
            }

    Peer().exchange([root.id], {root.id: root, leaf.id: leaf})
    assert len(calls) == 2


def test_insertion_reuses_other_content_addressed_page_paths():
    leaves = [(f"source:file-{index:04d}", f"{index:064x}") for index in range(1500)]
    base = paged_group("inputs", leaves, width=16)
    child = paged_group(
        "inputs", [("source:additional.py", "a" * 64), *leaves], width=16
    )
    assert base[-1].id != child[-1].id
    old_ids = {page.id for page in base}
    new_ids = {page.id for page in child}
    assert len(old_ids - new_ids) < 10
    assert len(new_ids - old_ids) < 10


def test_publisher_releases_queue_waiters_on_unexpected_settle_failure():
    class BrokenAPI:
        def exchange(self, *_arguments, **_named):
            raise RuntimeError("unexpected native transport failure")

    node = Node.create("group", {"purpose": "dependencies", "count": 0})
    publisher = Publisher(BrokenAPI(), {})
    publisher.put(
        Contribution(node, node, Attempt("attempt", node, 1, "start"), (node,))
    )
    recorded = []

    def wait():
        try:
            publisher.drain()
        except RuntimeError as error:
            recorded.append(str(error))

    waiter = Thread(target=wait, daemon=True)
    waiter.start()
    waiter.join(1)
    assert recorded == ["unexpected native transport failure"]
    publisher.queue.put(None)
    publisher.thread.join(1)
    assert not publisher.thread.is_alive()
