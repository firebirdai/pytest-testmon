"""The behaviours of ``features/discover``, named by their sentences in docs/client.md."""

from tests.testtorrent.modules import suite


def test_a_test_file_nobody_changed_is_not_imported(checkout, imported):
    suite(checkout, 2)
    assert checkout.run() == (0, 2), checkout.output
    imported()

    assert checkout.run() == (0, 0), checkout.output
    assert imported() == []

    checkout.edit("test_1.py", "    record()\n\n", "    record()\n    assert True\n\n")
    assert checkout.run() == (0, 1), checkout.output
    assert [name for name, _ in imported()] == ["test_1"]


def test_two_test_files_with_the_same_imports_share_one_closure_node(checkout):
    checkout.write("shared.py", "def value():\n    return 1\n")
    for number in range(2):
        checkout.write(
            f"test_{number}.py",
            f"import shared\n\n\ndef test_{number}():\n    assert shared.value() == 1\n",
        )

    assert checkout.run()[0] == 0, checkout.output

    closures = [
        {target for role, target in node["edges"] if role == "closure"}
        for node in (
            {
                "kind": n["kind"],
                "value": n["value"],
                "edges": [(e["role"], e["target"]) for e in n["edges"]],
            }
            for n in checkout.service.nodes()
        )
        if node["kind"] == "group" and node["value"]["purpose"] == "dependencies"
    ]
    assert len(closures) >= 2
    assert len(set().union(*closures)) == 1


def test_a_discovery_answer_lists_every_test_the_file_contains_whatever_the_run_filtered_out(
    checkout,
):
    checkout.write(
        "test_marked.py",
        """
        import pytest


        def test_plain():
            record()


        @pytest.mark.journey
        def test_journey():
            record()
        """,
    )
    assert checkout.run("-m", "not journey") == (0, 1), checkout.output

    assert checkout.run() == (0, 1), checkout.output


def test_a_discovery_answer_lists_every_test_so_one_named_test_answers_no_discovery(
    checkout,
):
    checkout.write(
        "test_two.py",
        """
        def test_one():
            record()


        def test_other():
            record()
        """,
    )
    assert checkout.run("test_two.py::test_one") == (0, 1), checkout.output

    assert checkout.run() == (0, 2), checkout.output
