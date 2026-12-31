"""The behaviours of ``features/record``, named by their sentences in docs/client.md."""

from hashlib import sha256

import pytest

from testtorrent.lib.graph import Node


def canonical_id(node):
    edges = [(edge["role"], edge["target"]) for edge in node["edges"]]
    return Node.of(node["kind"], node["value"], edges).id


def test_a_test_that_read_one_config_key_is_not_rerun_when_a_sibling_key_changes(
    checkout,
):
    checkout.write("settings.json", '{"limit": 1, "colour": "red"}\n')
    checkout.write(
        "test_key.py",
        """
        import json


        def test_limit():
            record()
            with open("settings.json") as handle:
                assert json.load(handle)["limit"]
        """,
    )
    assert checkout.run() == (0, 1), checkout.output

    checkout.edit("settings.json", "red", "blue")
    assert checkout.run() == (0, 0), checkout.output

    checkout.edit("settings.json", '"limit": 1', '"limit": 2')
    assert checkout.run() == (0, 1), checkout.output


def test_a_test_that_took_the_other_branch_reports_the_newly_read_things_with_its_result(
    checkout,
):
    checkout.write("flag.txt", "no\n")
    checkout.write("other.txt", "first\n")
    checkout.write(
        "test_branch.py",
        """
        from pathlib import Path


        def test_branch():
            record()
            if Path("flag.txt").read_text() == "yes\\n":
                Path("other.txt").read_text()
        """,
    )
    assert checkout.run() == (0, 1), checkout.output
    checkout.write("other.txt", "second\n")
    assert checkout.run() == (0, 0), checkout.output

    checkout.write("flag.txt", "yes\n")
    assert checkout.run() == (0, 1), checkout.output
    checkout.write("other.txt", "third\n")
    assert checkout.run() == (0, 1), checkout.output


def test_a_test_that_looked_for_a_name_and_did_not_find_it_has_read_that_name_as_absent(
    checkout, monkeypatch
):
    """A difference in names it never looked for changes nothing."""
    checkout.write(
        "test_absent.py",
        """
        import os


        def test_absent():
            record()
            os.environ.get("PROBE_VALUE")
        """,
    )
    monkeypatch.setenv("NEVER_LOOKED_FOR_1", "one job")
    assert checkout.run() == (0, 1), checkout.output
    monkeypatch.delenv("NEVER_LOOKED_FOR_1")
    monkeypatch.setenv("NEVER_LOOKED_FOR_2", "another pull request")
    assert checkout.run() == (0, 0), checkout.output

    monkeypatch.setenv("PROBE_VALUE", "here")
    assert checkout.run() == (0, 1), checkout.output


def test_an_input_is_named_by_its_slot(checkout, monkeypatch):
    """A file, a function, a folder and a variable, each under its own name."""
    checkout.write("data/values.txt", "one\n")
    checkout.write("shared.py", "def value():\n    return 1\n")
    checkout.write(
        "test_slots.py",
        """
        import os
        from pathlib import Path

        import shared


        def test_slots():
            record()
            Path("data/values.txt").read_text()
            os.listdir("data")
            os.environ.get("PROBE_VALUE")
            shared.value()
        """,
    )
    monkeypatch.setenv("PROBE_VALUE", "here")

    assert checkout.run() == (0, 1), checkout.output

    slots = {
        node["value"]["slot"]
        for node in checkout.service.nodes()
        if node["kind"] == "input"
    }
    assert {
        "file:data/values.txt",
        "dir:data",
        "env:PROBE_VALUE",
        "def:shared.py#value",
    } <= slots, slots
    assert checkout.run() == (0, 0), checkout.output


def test_an_input_tree_is_a_scope_group_then_pages_by_the_hash_of_the_slot(checkout):
    for number in range(200):
        checkout.write(f"data/{number}.txt", f"{number}\n")
    checkout.write("test_one.py", "def test_one():\n    record()\n")

    assert checkout.run() == (0, 1), checkout.output

    nodes = {}
    for node in checkout.service.nodes():
        edges = {edge["role"]: edge["target"] for edge in node["edges"]}
        nodes[canonical_id(node)] = node, edges
    (root,) = [
        edges
        for node, edges in nodes.values()
        if node["kind"] == "group" and node["value"]["purpose"] == "input"
    ]
    at, (slot,) = nodes[root["checkout"]][1], ["file:data/7.txt"]
    for digit in sha256(slot.encode()).hexdigest():
        if slot in at:
            break
        at = nodes[at[f"page:{digit}"]][1]
    assert nodes[at[slot]][0]["value"]["slot"] == slot
    assert checkout.run() == (0, 0), checkout.output


@pytest.mark.parametrize(
    "load",
    [
        "from shop import extra",
        'extra = importlib.import_module("shop.extra")',
        'extra = __import__("shop.extra").extra',
        "from shop.extra import RATE; extra = SimpleNamespace(RATE=RATE)",
    ],
)
def test_what_a_module_reads_while_it_is_being_imported_belongs_to_the_module_and_to_every_test_that_uses_it(
    checkout, load
):
    checkout.write("rate.json", '{"rate": 5}\n')
    checkout.write("shop/__init__.py", "")
    checkout.write(
        "shop/extra.py",
        """
        import json

        with open("rate.json") as handle:
            RATE = json.load(handle)["rate"]
        """,
    )
    checkout.write(
        "shop/cost.py",
        f"""
        import importlib
        from types import SimpleNamespace


        def cost():
            {load}

            return extra.RATE
        """,
    )
    checkout.write(
        "test_cost.py",
        """
        from shop.cost import cost


        def test_first():
            record()
            assert cost()


        def test_second():
            record()
            assert cost()
        """,
    )
    checkout.write(
        "test_other.py",
        """
        from shop.cost import cost


        def test_third():
            record()
            assert cost()
        """,
    )
    assert checkout.run() == (0, 3), checkout.output

    checkout.edit("rate.json", "5", "7")
    assert checkout.run() == (0, 3), checkout.output
