"""The behaviours of ``features/record``, named by their sentences in docs/client.md."""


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


def test_something_a_test_looked_for_and_did_not_find_is_part_of_what_it_read(
    checkout, monkeypatch
):
    checkout.write(
        "test_absent.py",
        """
        import os


        def test_absent():
            record()
            os.environ.get("PROBE_VALUE")
        """,
    )
    assert checkout.run() == (0, 1), checkout.output
    assert checkout.run() == (0, 0), checkout.output

    monkeypatch.setenv("PROBE_VALUE", "here")
    assert checkout.run() == (0, 1), checkout.output
