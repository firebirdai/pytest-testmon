"""The behaviours of ``features/peers``, named by their sentences in docs/client.md."""

import pytest

import sys
import time

from tests.testtorrent.modules import logged, suite

PEERS = ("--testtorrent-peers", "2", "--testtorrent-batch", "1")


def test_a_peer_imports_only_the_files_it_runs(checkout, imported):
    suite(checkout)

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert sorted(n for n, _ in imported()) == ["test_0", "test_1", "test_2", "test_3"]


def test_two_peers_never_both_start_a_file_while_another_file_is_unstarted(
    checkout, imported
):
    for number in range(8):
        checkout.write(
            f"test_{number}.py",
            logged(f"test_{number}", "    import time\n\n    time.sleep(2)"),
        )
    checkout.commit()
    one = ("--testtorrent-peers", "1", "--testtorrent-batch", "1")
    first = checkout.start(*one)
    deadline = time.monotonic() + 30
    started = []
    while not started:
        assert time.monotonic() < deadline and first.poll() is None
        time.sleep(0.05)
        started = imported()
    second = checkout.start(*one)
    outputs = [process.communicate(timeout=90)[0] for process in (first, second)]

    assert [first.returncode, second.returncode] == [0, 0], outputs
    names = [n for n, _ in started + imported()]
    every = {f"test_{n}" for n in range(8)}
    until_all = next(
        names[:end] for end in range(len(names) + 1) if set(names[:end]) == every
    )
    assert len(until_all) == 8, names


def test_a_file_already_answered_is_imported_by_nobody(checkout, imported):
    suite(checkout)
    assert checkout.run(*PEERS) == (0, 4), checkout.output
    imported()

    assert checkout.run(*PEERS) == (0, 0), checkout.output

    assert imported() == []


def test_a_peer_that_dies_loses_only_its_current_batch(
    checkout, imported, monkeypatch, tmp_path
):
    monkeypatch.setenv("DIED", str(tmp_path / "died"))
    suite(checkout)
    checkout.write(
        "test_1.py",
        logged(
            "test_1",
            '    died = Path(os.environ["DIED"])\n'
            "    if not died.exists():\n"
            '        died.write_text("once")\n'
            "        os._exit(3)\n"
            "    record()",
        ),
    )

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert sorted(n for n, _ in imported()) == [
        "test_0",
        "test_1",
        "test_1",
        "test_2",
        "test_3",
    ]


def test_a_peer_process_ends_after_its_batch_so_memory_never_carries_over(
    checkout, imported
):
    suite(checkout)

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert len({pid for _, pid in imported()}) == 4


def test_peer_memory_does_not_grow_with_the_size_of_the_suite(
    checkout, monkeypatch, tmp_path
):
    checkout.write(
        "conftest.py",
        """
        import os
        import resource
        from pathlib import Path


        def pytest_sessionfinish(session):
            if session.config.getoption("testtorrent_peers"):
                return
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            with Path(os.environ["PEAKS"]).open("a") as log:
                log.write(f"{peak}\\n")
        """,
    )

    def largest_peer(files, name):
        log = tmp_path / name
        monkeypatch.setenv("PEAKS", str(log))
        for number in range(files):
            checkout.write(
                f"{name}/test_{name}_{number}.py",
                f"HELD = bytearray({1 << 20})\n\n\ndef test_a():\n    pass\n",
            )
        arguments = ("--testtorrent-peers", "2", "--testtorrent-batch", "2", name)
        assert checkout.run(*arguments)[0] == 0, checkout.output
        return max(map(int, log.read_text().split()))

    # Sixty more files of 1 MB each would add 60 MB to a peer that held them all.
    small = largest_peer(4, "small")
    large = largest_peer(64, "large")
    unit = 1 if sys.platform == "darwin" else 1024
    assert (large - small) * unit < 20 << 20, (small, large)


def test_a_peer_process_is_handed_the_launchers_pinned_input_and_builds_nothing(
    checkout, imported, monkeypatch, tmp_path
):
    """Before its first test a peer sends only what its own files read."""
    built = tmp_path / "built"
    monkeypatch.setenv("BUILT", str(built))
    checkout.write(
        "conftest.py",
        """
        import os

        from testtorrent.lib.fingerprint import Checkout

        original = Checkout.input


        def counted(self, into):
            with open(os.environ["BUILT"], "a") as log:
                log.write("built\\n")
            return original(self, into)


        Checkout.input = counted
        """,
    )
    suite(checkout, 2)

    assert checkout.run(*PEERS) == (0, 2), checkout.output

    # Once, in the launcher; no peer builds it again.
    assert built.read_text() == "built\n"
    assert "not shared" not in checkout.output, checkout.output
    assert checkout.run(*PEERS) == (0, 0), checkout.output


def test_pinning_sends_only_the_nodes_the_server_lacks_on_a_seen_checkout_the_changed_files(
    checkout,
):
    suite(checkout, 2)
    checkout.write("unread.txt", "first\n")
    assert checkout.run(*PEERS) == (0, 2), checkout.output
    checkout.service.seen.clear()
    checkout.write("unread.txt", "second\n")

    assert checkout.run(*PEERS) == (0, 0), checkout.output

    sent = {
        node["value"]["slot"]
        for node in checkout.service.nodes()
        if node["kind"] == "input"
    }
    assert sent == {"file:unread.txt"}


def test_a_peer_starts_with_the_environment_the_launcher_started_with(checkout):
    checkout.write(
        "conftest.py",
        """
        import os

        os.environ.setdefault("SET_BY_A_CONFTEST", "yes")
        # As readline does with LINES and COLUMNS: behind os.environ's back.
        os.putenv("SET_BY_A_LIBRARY", "yes")
        """,
    )
    checkout.write(
        "test_env.py",
        """
        import os


        def test_env():
            record()
            os.environ.get("NOT_SET_ANYWHERE")
        """,
    )
    assert checkout.run(*PEERS) == (0, 1), checkout.output

    assert checkout.run(*PEERS) == (0, 0), checkout.output


def test_pinning_asks_in_full_pages_a_request_for_each_few_hundred_nodes_not_one_for_each_folder(
    checkout,
):
    for number in range(400):
        checkout.write(f"data/{number % 40}/{number}.txt", f"{number}\n")
    suite(checkout, 1)

    assert checkout.run() == (0, 1), checkout.output

    exchanges = [path for _, path, _, _ in checkout.service.seen if "exchanges" in path]
    assert len(exchanges) < 40, len(exchanges)


def test_a_file_of_sixty_tests_run_a_second_time_runs_none_every_answer_the_server_names_is_read(
    checkout,
):
    checkout.write(
        "test_many.py",
        "".join(f"def test_{n}():\n    record()\n\n\n" for n in range(60)),
    )
    assert checkout.run() == (0, 60), checkout.output

    assert checkout.run() == (0, 0), checkout.output


@pytest.mark.parametrize(
    "options, conftest",
    [
        (["--ignore", "tests/test_b.py"], ""),
        (["--deselect", "tests/test_b.py::test_b"], ""),
        ([], 'collect_ignore = ["test_b.py"]'),
    ],
    ids=["ignore", "deselect", "collect_ignore"],
)
def test_a_peer_process_runs_with_the_options_the_run_was_given_and_is_handed_no_file_the_run_would_not_collect(
    checkout, options, conftest
):
    checkout.write("tests/conftest.py", conftest)
    checkout.write("tests/test_a.py", "def test_a():\n    record()\n")
    checkout.write("tests/test_b.py", "def test_b():\n    record()\n    assert False\n")

    assert checkout.run("--testtorrent-peers", "2", *options) == (0, 1), checkout.output
