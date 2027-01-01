"""Tests of outside, each named by a sentence of the model or the README."""

from pathlib import Path

from testtorrent._native import name
from testtorrent.ensure import connect
from testtorrent.outside import MODULE, Outside, split_config, split_python
from testtorrent.report import Reporter
from testtorrent.wire.run import Runs


# §2 table
def test_a_peer_answers_each_bind_the_plan_lists_environment_names_package_versions_and_withheld() -> (
    None
):
    """A peer answers each bind the plan lists: environment names, package versions and withheld files."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


# §4 verbs; §8.4
def test_bind_is_one_question_per_distinct_outside_name_used() -> None:
    """Bind is one question per distinct outside name used."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


# DECISIONS 2
def test_locale_and_time_zone_are_always_bound() -> None:
    """Locale and time zone are always bound."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


# §2 table; server contract
def test_a_bind_answer_says_what_this_machine_has_as_a_digest_and_the_value_does_not_travel() -> (
    None
):
    """A bind answer says what this machine has, as a digest, and the value does not travel."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


# §7 one file
def test_one_changed_file_asks_one_split_if_a_test_read_a_part_of_it() -> None:
    """One changed file asks one split if a test read a part of it."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


# §5 row
def test_a_split_gives_one_fact_per_function_and_one_for_the_module_without_function_bodies() -> (
    None
):
    """A split gives one fact per function and one for the module without function bodies."""
    source = b"X = 1\n\ndef f():\n    return 1\n\nclass C:\n    def g(self):\n        return 2\n"
    before = split_python(source)
    after = split_python(source.replace(b"return 1", b"return 3"))
    assert set(before) == {"python-function:f", "python-function:C.g", MODULE}
    assert {k for k in before if before[k] != after[k]} == {"python-function:f"}
    assert split_python(b"def f(): pass\n")[MODULE] != split_python(b"")[MODULE]


# §5 row
def test_a_configuration_split_gives_one_fact_per_key() -> None:
    """A configuration split gives one fact per key."""
    before = split_config(b"[pytest]\na = 1\nb = 2\n", "ini")
    after = split_config(b"[pytest]\na = 1\nb = 3\n", "ini")
    assert set(before) == {"config:pytest.a", "config:pytest.b"}
    assert {k for k in before if before[k] != after[k]} == {"config:pytest.b"}
    assert set(split_config(b"[tool.x]\na = 1\n", "toml")) == {"config:tool.x.a"}


# §4 verbs
def test_outside_names_are_bound_before_the_questions_that_wait_on_them_are_read() -> (
    None
):
    """Outside names are bound before the questions that wait on them are read."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("no body yet")


def _outside(directory: Path) -> Outside:
    server = Runs(connect("http://unused", "key"), "tests", "")
    return Outside(server, "run", directory, "00" * 32, name)


# run B; §6
def test_a_bind_is_a_handshake_and_is_not_counted_as_asked(tmp_path: Path) -> None:
    """A bind is a handshake and is not counted as asked."""
    _, answer = _outside(tmp_path).bound("env:TZ")
    assert not answer.asks


# docs/server.md: a name outside the root
def test_a_dependency_on_an_environment_name_travels_as_the_answer_of_its_bind(tmp_path: Path) -> None:
    """A dependency on an environment name travels as the answer of its bind, with that answer's content."""
    outside = _outside(tmp_path)
    ((fact,), answer) = outside.bound("env:TZ")
    reporter = Reporter(connect("http://unused", "key"), "run", name, outside)
    value = answer.outputs["value"][-1].node["value"]
    assert isinstance(value, dict)
    assert reporter._slot("env:TZ", None) == (f"answer:{fact.id}", value["digest"], None)
