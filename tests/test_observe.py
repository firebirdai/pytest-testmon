"""Tests of observe, each named by a sentence of the model or the README."""

import builtins
import importlib
import json
import os
import pickle
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from testtorrent.monitor import PRECISE
from testtorrent.observe import Observer
from testtorrent.outside import ALWAYS_BOUND
from testtorrent.packages import site_directories
from testtorrent.types import Consumption

Watched = Callable[..., Consumption]

_NOTHING = Consumption()

_MODULE = "def ran():\n    return 1\n\n\ndef idle():\n    return 2\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "directory").mkdir(parents=True)
    (project / "data.txt").write_text("content")
    (project / "sample_module.py").write_text(_MODULE)
    return project


@pytest.fixture
def watched(root: Path) -> Watched:
    """Watch a body in a forked child, as a call is watched."""

    def run(
        body: Callable[[], object],
        inherited: Consumption = _NOTHING,
        startup: Consumption | None = None,
    ) -> Consumption:
        from testtorrent import _native

        observer = Observer(root, _native.consumed, startup)
        with tempfile.TemporaryFile() as left:
            child = os.fork()
            if child == 0:
                status = 1
                try:
                    # Only the project and the interpreter: this suite's own paths are no part of it.
                    interpreter = (sys.prefix, sys.base_prefix)
                    sys.path[:] = [
                        str(root),
                        *(p for p in sys.path if p.startswith(interpreter)),
                    ]
                    sys.dont_write_bytecode = True
                    os.chdir(root)
                    watching = observer.watch(inherited)
                    body()
                    pickle.dump(watching.close(), left)
                    left.flush()
                    status = 0
                finally:
                    os._exit(status)
            assert os.waitpid(child, 0)[1] == 0
            left.seek(0)
            ran: Consumption = pickle.load(left)
        return ran

    return run


def _slots(consumption: Consumption) -> dict[str, object]:
    assert consumption.not_shared is None, consumption.not_shared
    return {str(fact["slot"]): fact.get("digest") for fact in consumption.consumed}


def _import_and_run() -> None:
    import sample_module

    sample_module.ran()


# §5
def test_consumed_is_every_fact_that_had_it_been_different_could_have_changed_the_answer(
    watched: Watched, root: Path
) -> None:
    """Consumed is every fact that, had it been different, could have changed the answer, including what was looked for and not found."""

    def body() -> None:
        (root / "data.txt").read_text()
        (root / "missing.txt").exists()
        os.environ.get("SAMPLE_NAME")

    slots = _slots(watched(body))
    assert {"file:data.txt", "file:missing.txt", "env:SAMPLE_NAME"} <= slots.keys()


# §5 one rule; DECISIONS
def test_if_something_consumed_cannot_be_observed_reliably_the_answer_is_not_shared_and_the(
    watched: Watched,
) -> None:
    """If something consumed cannot be observed reliably, the answer is not shared and the question is asked every time."""
    ran = watched(lambda: dict(os.environ))
    assert ran.not_shared
    assert ran.consumed == ()


# §5 observers
def test_the_file_trace_follows_the_answering_process_and_every_thread_and_process_it_creates(
    watched: Watched, root: Path
) -> None:
    """The file trace follows the answering process and every thread and process it creates."""

    def body() -> None:
        thread = threading.Thread(target=(root / "data.txt").read_text)
        thread.start()
        thread.join()
        child = os.fork()
        if child == 0:
            os.path.exists(root / "from_child")
            os._exit(0)
        os.waitpid(child, 0)

    assert {"file:data.txt", "file:from_child"} <= _slots(watched(body)).keys()


# §5 observers
def test_the_interpreter_s_monitoring_says_which_functions_ran_and_which_environment_names_were(
    watched: Watched,
) -> None:
    """The interpreter's monitoring says which functions ran and which environment names were asked for."""

    def body() -> None:
        _import_and_run()
        os.getenv("SAMPLE_NAME")

    slots = _slots(watched(body))
    if PRECISE:
        assert "python-function:sample_module.py:ran" in slots
    else:
        assert "file:sample_module.py" in slots
    assert "python-function:sample_module.py:idle" not in slots
    assert "env:SAMPLE_NAME" in slots


# §5 row; B5
def test_file_content_is_consumed_precisely_by_the_file_trace_whatever_mode_the_file_was_opened(
    watched: Watched, root: Path
) -> None:
    """File content is consumed precisely by the file trace, whatever mode the file was opened in; B5."""

    def body() -> None:
        with open(root / "data.txt", "r+") as handle:
            handle.read()

    assert _slots(watched(body))["file:data.txt"]


# §5 row
def test_one_function_and_the_module_without_function_bodies_are_consumed_precisely_from_python(
    watched: Watched,
) -> None:
    """One function and the module without function bodies are consumed precisely from Python 3.12; below it the whole file is."""
    slots = _slots(watched(_import_and_run))
    if not PRECISE:
        assert slots["file:sample_module.py"]
        assert not [s for s in slots if s.startswith("python-function:")]
        return
    assert "python-function:sample_module.py:ran" in slots
    assert "python-function:sample_module.py:<module>" in slots
    # Without its content a part travels as absent and never holds.
    assert slots["python-function:sample_module.py:ran"]
    assert "file:sample_module.py" not in slots


# §5 row; B11
def test_a_configuration_key_is_consumed_precisely_for_the_keys_pytest_itself_reads_otherwise() -> (
    None
):
    """A configuration key is consumed precisely for the keys pytest itself reads, otherwise the whole file; B11."""
    # Fails: pytest reads its configuration before any watch and PytestSide names no keys read.
    pytest.fail("no source for the configuration keys pytest reads")


# §5 row
def test_a_path_looked_for_and_absent_is_consumed_as_absent(
    watched: Watched, root: Path
) -> None:
    """A path looked for and absent is consumed as absent."""
    slots = _slots(watched((root / "missing.txt").exists))
    assert slots["file:missing.txt"] is None


# §5 row; B2
def test_a_directory_listing_is_consumed_precisely_so_a_new_file_or_override_changes_it_b2(
    watched: Watched, root: Path
) -> None:
    """A directory listing is consumed precisely, so a new file or override changes it; B2."""

    def body() -> None:
        os.listdir(root / "directory")

    before = _slots(watched(body))["listing:directory"]
    (root / "directory" / "new").write_text("")
    assert _slots(watched(body))["listing:directory"] != before


# §5 row
def test_an_environment_name_read_from_python_is_consumed_precisely(
    watched: Watched,
) -> None:
    """An environment name read from Python is consumed precisely."""
    slots = _slots(watched(lambda: "SAMPLE_NAME" in os.environ))
    assert [s for s in slots if s.startswith("env:") and s not in ALWAYS_BOUND] == [
        "env:SAMPLE_NAME"
    ]


# §5 row; B7
def test_the_whole_environment_listed_is_not_shared_b7(watched: Watched) -> None:
    """The whole environment listed is not shared; B7."""
    assert watched(lambda: list(os.environ)).not_shared == "whole environment listed"


# §5 row
def test_environment_read_by_native_code_or_a_child_program_is_not_shared(
    watched: Watched,
) -> None:
    """Environment read by native code or a child program is not shared."""
    assert watched(lambda: os.system("true")).not_shared


# §5 row; B8
def test_a_package_version_is_consumed_precisely_the_file_trace_maps_each_file_read_to_its(
    watched: Watched,
) -> None:
    """A package version is consumed precisely: the file trace maps each file read to its distribution, direct or transitive; B8."""

    def body() -> None:
        import openapi_python_client  # noqa: F401 - an installed package nothing here imported

    assert "package:openapi-python-client" in _slots(watched(body))


# §5 row
def test_interpreter_and_platform_are_bound_by_every_answer(watched: Watched) -> None:
    """Interpreter and platform are bound by every answer."""
    assert set(ALWAYS_BOUND) <= _slots(watched(lambda: None)).keys()


# §5 row
def test_all_installed_packages_listed_are_consumed_as_the_listing_of_the_package_directories(
    watched: Watched,
) -> None:
    """All installed packages listed are consumed as the listing of the package directories."""
    import importlib
    import importlib.metadata

    def body() -> None:
        # Listings cached before the watch are the holder's consumption, not this one's.
        importlib.invalidate_caches()
        list(importlib.metadata.distributions())

    slots = _slots(watched(body))
    assert any(f"listing:{site}" in slots for site in site_directories())


# §5 row; B3; B4
def test_files_read_by_a_subprocess_or_thread_are_consumed_precisely_b3_b4(
    watched: Watched, root: Path
) -> None:
    """Files read by a subprocess or thread are consumed precisely; B3 B4."""

    def body() -> None:
        thread = threading.Thread(target=(root / "data.txt").read_text)
        thread.start()
        thread.join()

    assert _slots(watched(body))["file:data.txt"]


# §5 row
def test_a_subprocess_also_reads_environment_unseen_so_its_answer_is_not_shared(
    watched: Watched, root: Path
) -> None:
    """A subprocess also reads environment unseen, so its answer is not shared."""
    assert watched(
        lambda: subprocess.run(
            ["cat", str(root / "data.txt")], capture_output=True, check=False
        )
    ).not_shared


# §5 row; B12
def test_a_thread_or_process_still_alive_when_the_answer_closes_means_the_answer_is_not_shared(
    watched: Watched,
) -> None:
    """A thread or process still alive when the answer closes means the answer is not shared; B12."""
    ran = watched(
        lambda: threading.Thread(target=time.sleep, args=(30,), daemon=True).start()
    )
    assert ran.not_shared


# §5 row
def test_a_file_outside_the_root_that_the_question_did_not_create_means_the_answer_is_not_shared(
    watched: Watched, tmp_path: Path
) -> None:
    """A file outside the root that the question did not create means the answer is not shared."""
    (tmp_path / "outside").write_text("x")
    assert watched((tmp_path / "outside").read_text).not_shared


# §5 row
def test_a_network_or_a_service_the_run_did_not_start_means_the_answer_is_not_shared(
    watched: Watched,
) -> None:
    """A network or a service the run did not start means the answer is not shared."""

    def body() -> None:
        with socket.socket() as connection:
            connection.connect_ex(("127.0.0.1", 9))

    assert watched(body).not_shared


# §5 row
def test_another_question_s_answer_is_consumed_as_answer_question_id() -> None:
    """Another question's answer is consumed as `answer:<question id>`."""
    # Fails: no call hands a watch the id of an answer the question read.
    pytest.fail("no unit tells observe which answers were read")


# §5 row; DECISIONS 3
def test_the_clock_and_randomness_are_not_consumed(watched: Watched) -> None:
    """The clock and randomness are not consumed."""

    def body() -> None:
        time.time()
        os.urandom(8)

    assert _slots(watched(body)) == _slots(watched(lambda: None))


# §5
def test_a_run_without_a_file_trace_asks_every_question_shares_nothing_sends_nothing_and_says_so(
    watched: Watched, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run without a file trace asks every question, shares nothing, sends nothing and says so."""
    monkeypatch.setenv("PATH", "")
    from testtorrent import _native

    assert Observer(root, _native.consumed).unavailable() == "no file trace"
    assert watched(lambda: None).not_shared == "no file trace"


# §5 two rules; B25; B26
def test_watching_never_replaces_or_modifies_anything_that_code_outside_the_plugin_can_see_b25(
    watched: Watched,
) -> None:
    """Watching never replaces or modifies anything that code outside the plugin can see; B25 B26."""
    seen = (builtins.open, builtins.__import__, os.environ, os.stat, subprocess.Popen)

    def body() -> None:
        now = (
            builtins.open,
            builtins.__import__,
            os.environ,
            os.stat,
            subprocess.Popen,
        )
        assert all(a is b for a, b in zip(seen, now, strict=True))

    watched(body)


# §5; §2
def test_a_child_s_consumed_is_what_it_inherited_from_its_holders_plus_what_it_read_itself(
    watched: Watched, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A child's consumed is what it inherited from its holders plus what it read itself."""
    inherited = Consumption(({"slot": "file:held.py", "digest": "0"},))
    # A module loaded before any watch, as a conftest is.
    (root / "loaded.py").write_text("")
    loaded = types.ModuleType("loaded")
    loaded.__file__ = str(root / "loaded.py")
    monkeypatch.setitem(sys.modules, "loaded", loaded)
    slots = _slots(watched((root / "data.txt").read_text, inherited, startup=Consumption()))
    assert {
        "file:held.py",
        "file:data.txt",
        "file:loaded.py",
        "file:pytest.ini",
    } <= slots.keys()


# §5; B6
def test_a_stat_of_a_file_s_size_consumes_that_file_s_content_b6(
    watched: Watched, root: Path
) -> None:
    """A stat of a file's size consumes that file's content; B6."""
    assert _slots(watched(lambda: (root / "data.txt").stat().st_size))["file:data.txt"]


# DECISIONS 4
def test_a_local_database_is_shared_only_if_the_run_started_it(watched: Watched, tmp_path: Path) -> None:
    """A local database is shared only if the run started it."""
    address = str(tmp_path / "database.sock")
    # No unit marks a service as started by the run, so no connection is ever shared.
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(address)
        listener.listen()

        def body() -> None:
            with socket.socket(socket.AF_UNIX) as connection:
                connection.connect(address)

        assert watched(body).not_shared == "service"


# §5 row
def test_a_file_s_times_are_not_consumed(watched: Watched, root: Path) -> None:
    """A file's times are not consumed."""

    def body() -> None:
        (root / "data.txt").stat()

    before = _slots(watched(body))
    os.utime(root / "data.txt", (1, 1))
    assert _slots(watched(body)) == before


# §5 one rule
def test_what_pytest_asks_of_version_control_and_of_a_deleted_descriptor_names_nothing(tmp_path: Path) -> None:
    """A question about `.git` being a virtual environment, or a descriptor of a deleted file, is still shared."""
    native = importlib.import_module("testtorrent._native")
    (tmp_path / ".git").mkdir()
    at = f"AT_FDCWD<{tmp_path}>"
    trace = tmp_path.parent / f"{tmp_path.name}.trace"
    trace.write_text(
        f'7 newfstatat({at}, "{tmp_path}/.git", {{st_mode=S_IFDIR}}, 0) = 0\n'
        f'7 newfstatat({at}, "{tmp_path}/.git/pyvenv.cfg", 0x1, 0) = -1 ENOENT (x)\n'
        '7 newfstatat(6</tmp/#19>(deleted), "", {st_mode=S_IFREG}, AT_EMPTY_PATH) = 0\n'
    )
    assert "not_shared" not in native.consumed(str(tmp_path), str(trace), "")
    trace.write_text(f'7 openat({at}, "{tmp_path}/.git/HEAD", O_RDONLY) = 3\n')
    assert "a file outside the root" in native.consumed(str(tmp_path), str(trace), "")


# §5 one rule
def test_the_cache_pytest_writes_beside_the_project_is_in_no_root_and_consumed_by_nothing(tmp_path: Path) -> None:
    """A second run in the same directory has the same root: pytest's own cache is not part of it."""
    native = importlib.import_module("testtorrent._native")
    before = native.Project(str(tmp_path), "", "").root()
    (tmp_path / ".pytest_cache").mkdir()
    assert native.Project(str(tmp_path), "", "").root() == before
    trace = tmp_path.parent / f"{tmp_path.name}.trace"
    trace.write_text(f'7 newfstatat(AT_FDCWD<{tmp_path}>, "{tmp_path}/.pytest_cache/pyvenv.cfg", 0x1, 0) = -1 ENOENT (x)\n')
    assert "pytest_cache" not in native.consumed(str(tmp_path), str(trace), "")


# §5 outside the root
def test_looking_into_the_client_s_own_install_directory_does_not_stop_sharing(tmp_path: Path) -> None:
    """An editable install puts the client's directory on the import path; every import looks there."""
    native = importlib.import_module("testtorrent._native")
    observe = importlib.import_module("testtorrent.observe")
    installed = Path(str(observe.__file__)).resolve().parents[1]
    trace = tmp_path / "trace"
    trace.write_text(f'7 newfstatat(AT_FDCWD<{tmp_path}>, "{installed}", {{st_mode=S_IFDIR|0755}}, 0) = 0\n')
    assert "not_shared" not in native.consumed(str(tmp_path / "root"), str(trace), "\n".join(observe._bound()))


# §5 row: one function; below 3.12 the whole file
@pytest.mark.parametrize("edited", ["ran", "idle"])
def test_an_edit_to_one_function_asks_those_who_ran_it_and_below_python_3_12_all_who_consumed_the_file(
    watched: Watched, root: Path, edited: str
) -> None:
    """A changed function never leaves an answer that ran it holding."""
    before = _slots(watched(_import_and_run))
    old = "return 1" if edited == "ran" else "return 2"
    (root / "sample_module.py").write_text(_MODULE.replace(old, "return 3"))
    after = _slots(watched(_import_and_run))
    holds = all(after.get(slot) == digest for slot, digest in before.items() if "sample_module" in slot)
    assert holds == (PRECISE and edited == "idle")


# §5 environment
def test_an_environment_name_read_by_a_thread_is_consumed_or_the_answer_is_not_shared(watched: Watched) -> None:
    """A thread's reads of the environment are observed too."""

    def body() -> None:
        thread = threading.Thread(target=os.environ.get, args=("SAMPLE_NAME",))
        thread.start()
        thread.join()

    assert "env:SAMPLE_NAME" in _slots(watched(body))


# §5 one rule
def test_a_replaced_profiler_below_python_3_12_means_the_answer_is_not_shared(watched: Watched) -> None:
    """A test that takes the profiler away hides its environment reads."""

    def body() -> None:
        sys.setprofile(None)
        os.environ.get("SAMPLE_NAME")

    ran = watched(body)
    if PRECISE:
        assert "env:SAMPLE_NAME" in _slots(ran)
    else:
        assert ran.not_shared


# §5 row: network or a service
def test_a_service_looked_for_and_absent_is_not_shared(watched: Watched, tmp_path: Path) -> None:
    """A connection to a service that is not there was still looked for."""

    def body() -> None:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.connect_ex(str(tmp_path / "absent.sock"))

    assert watched(body).not_shared == "service"


# §5 row: network
def test_a_datagram_sent_without_a_connection_is_not_shared(watched: Watched) -> None:
    """A datagram reaches the network without a connect."""

    def body() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"x", ("127.0.0.1", 9))

    assert watched(body).not_shared == "network"


# §5 another question's answer
@pytest.mark.parametrize("held", [True, False])
def test_reading_what_another_test_left_in_pytest_s_cache_is_not_shared(
    watched: Watched, root: Path, held: bool
) -> None:
    """No call hands over the id of an answer, so a read of pytest's cache is not shared."""
    value = root / ".pytest_cache" / "v" / "suite" / "value"
    if held:
        value.parent.mkdir(parents=True)
        value.write_text("1")
    assert watched(lambda: value.exists() and value.read_text()).not_shared == "another question's answer"


# §5 one rule
def test_a_file_changed_while_the_question_ran_is_not_shared(watched: Watched, root: Path) -> None:
    """A file opened for update no longer has the content the question read."""

    def body() -> None:
        with open(root / "data.txt", "a+") as handle:
            handle.seek(0)
            handle.read()
            handle.write("more")

    assert watched(body).not_shared == "a file changed while the question ran"


# §5 package version; B8
def test_every_answer_consumes_the_listing_of_the_package_directories(watched: Watched) -> None:
    """pytest lists them before any watch, so a changed transitive package asks every question."""
    slots = _slots(watched(lambda: None))
    assert {f"listing:{site}" for site in site_directories() if os.path.isdir(site)} <= slots.keys()


# §5 one rule
def test_project_code_loaded_before_an_unwatched_start_is_not_shared(
    watched: Watched, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What that import read was seen by nobody."""
    (root / "loaded.py").write_text("")
    loaded = types.ModuleType("loaded")
    loaded.__file__ = str(root / "loaded.py")
    monkeypatch.setitem(sys.modules, "loaded", loaded)
    assert watched(lambda: None).not_shared == "project code loaded before the watch"


_STARTED = """
import json, pytest

class Seeing:
    def pytest_sessionfinish(self, session):
        from testtorrent import _native
        from testtorrent.observe import Observer
        from testtorrent.types import Consumption

        observer = Observer(session.config.rootpath, _native.consumed)
        for _ in range(2):
            seen = observer.watch(Consumption()).close()
            print("SEEN", json.dumps([seen.not_shared, [f["slot"] for f in seen.consumed]]))

# Collecting alone is left to pytest, so no server is asked.
pytest.main(["--testtorrent", "--collect-only", "-q", "-p", "no:cacheprovider"], plugins=[Seeing()])
"""


# §5 observers
def test_what_a_conftest_reads_at_import_is_consumed_by_every_test_of_that_directory(tmp_path: Path) -> None:
    """The watch covers what pytest imports of the project before it collects."""
    (tmp_path / "data.txt").write_text("content")
    (tmp_path / "test_one.py").write_text("def test_one():\n    pass\n")
    (tmp_path / "conftest.py").write_text(
        "import os\nfrom pathlib import Path\n"
        "(Path(__file__).parent / 'data.txt').read_text()\n"
        "os.environ.get('SAMPLE_NAME')\n"
    )
    environment = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "TESTTORRENT_URL": "http://127.0.0.1:9",
        "TESTTORRENT_API_KEY": "unused",
    }
    ran = subprocess.run(
        [sys.executable, "-c", _STARTED],
        cwd=tmp_path, env=environment, capture_output=True, text=True, check=False,
    )
    seen = [json.loads(x[5:]) for x in ran.stdout.splitlines() if x.startswith("SEEN ")]
    assert len(seen) == 2, ran.stdout + ran.stderr
    for not_shared, slots in seen:
        assert not_shared is None
        assert {"file:data.txt", "file:conftest.py", "env:SAMPLE_NAME", "env:PYTEST_ADDOPTS"} <= set(slots)


# §5 added override or shadowing definition
def test_an_added_override_changes_a_name_the_answer_consumed(watched: Watched, root: Path) -> None:
    """A new definition that shadows a consumed one changes the module without its function bodies."""
    source = root / "sample_module.py"
    source.write_text("class Base:\n    def f(self):\n        return 1\n\n\nclass Sub(Base):\n    pass\n")

    def body() -> None:
        import sample_module

        sample_module.Sub().f()

    module = "python-function:sample_module.py:<module>" if PRECISE else "file:sample_module.py"
    before = _slots(watched(body))[module]
    source.write_text(source.read_text().replace("    pass\n", "    def f(self):\n        return 2\n"))
    assert _slots(watched(body))[module] != before


# §5 thread-pool and package-data reads
def test_reads_by_a_thread_pool_and_by_pkgutil_are_consumed(watched: Watched, root: Path) -> None:
    """The file trace sees a read whoever asked for it."""
    (root / "package").mkdir()
    (root / "package" / "__init__.py").write_text("")
    (root / "package" / "resource").write_text("r")

    def body() -> None:
        import pkgutil
        from concurrent.futures import ThreadPoolExecutor

        # By default it asks how many processors there are, which no fact names.
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit((root / "data.txt").read_text).result()
        pkgutil.get_data("package", "resource")

    assert {"file:data.txt", "file:package/resource"} <= _slots(watched(body)).keys()


# §5 stat of an imported module
@pytest.mark.parametrize("ask", [os.path.getsize, os.stat, lambda p: Path(p).stat()])
def test_a_stat_of_a_module_the_question_imported_consumes_the_whole_file(
    watched: Watched, root: Path, ask: Callable[[str], object]
) -> None:
    """Its size is content that no part stands for."""

    def body() -> None:
        _import_and_run()
        ask(str(root / "sample_module.py"))

    assert _slots(watched(body))["file:sample_module.py"]


# §5 environment
@pytest.mark.parametrize(
    "ask",
    [lambda: os.environ.pop("SAMPLE_NAME", None), lambda: os.environ != {}, lambda: os.environ.copy()],
)
def test_pop_and_comparison_of_the_environment_are_observed_or_not_shared(
    watched: Watched, ask: Callable[[], object]
) -> None:
    """One name is consumed by its name; the whole environment is not shared."""
    ran = watched(ask)
    if ran.not_shared is None:
        assert "env:SAMPLE_NAME" in _slots(ran)
    else:
        assert ran.not_shared == "whole environment listed"


# §5 background imports
def test_what_a_background_thread_imports_and_reads_is_consumed(watched: Watched) -> None:
    """A finished thread's reads belong to the question that started it."""

    def body() -> None:
        thread = threading.Thread(target=_import_and_run)
        thread.start()
        thread.join()

    slots = _slots(watched(body))
    assert ("python-function:sample_module.py:ran" if PRECISE else "file:sample_module.py") in slots


# §5 environment read by a child
def test_an_environment_name_read_by_a_forked_process_is_not_shared(watched: Watched) -> None:
    """What a child process asks for stays in its memory, so nobody saw the names."""

    def body() -> None:
        child = os.fork()
        if child == 0:
            os.environ.get("SAMPLE_NAME")
            os._exit(0)
        os.waitpid(child, 0)

    assert watched(body).not_shared == "environment read by a forked process"


# §5 row: file content
def test_a_file_only_appended_to_is_not_consumed_and_one_read_after_is(watched: Watched, root: Path) -> None:
    """Writing to a file reads nothing of it."""

    def append() -> None:
        with open(root / "data.txt", "a") as handle:
            handle.write("more")

    assert "file:data.txt" not in _slots(watched(append))
    assert watched(lambda: (append(), (root / "data.txt").read_text())).not_shared
