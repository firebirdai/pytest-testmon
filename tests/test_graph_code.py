"""Module-level code and function bodies have separate fingerprints."""

import ast
from textwrap import dedent

import pytest

from testmon.python_code import index_python_file, is_inert

SOURCE = """
    import os

    LIMIT = 1

    def called():
        return LIMIT

    def uncalled():
        return 22
"""


@pytest.fixture
def index(pytestconfig):
    def build(source):
        return index_python_file("calc.py", dedent(source).encode(), pytestconfig)

    return build


@pytest.mark.parametrize(
    ("old", "new"),
    [("return 22", "return 23"), ("return LIMIT", "return 2")],
)
def test_a_function_body_is_outside_the_module_level_fingerprint(index, old, new):
    before, after = index(SOURCE), index(SOURCE.replace(old, new))

    assert after.definitions.id == before.definitions.id
    assert {n.id for n in after.entered.values()} != {
        n.id for n in before.entered.values()
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("LIMIT = 1", "LIMIT = 2"),
        ("import os", "import sys"),
        ("def uncalled():", "def uncalled(value=2):"),
        ("def uncalled():", "def renamed():"),
    ],
)
def test_module_level_statements_change_the_module_fingerprint(index, old, new):
    assert index(SOURCE.replace(old, new)).definitions.id != (
        index(SOURCE).definitions.id
    )


@pytest.mark.parametrize(
    "source",
    [
        "import os\nLIMIT = 1\ndef helper():\n    return os.name\n",
        "from __future__ import annotations\ndef helper(value: Unknown): ...\n",
    ],
)
def test_importing_an_inert_module_calls_nothing(source):
    assert is_inert(ast.parse(source))


@pytest.mark.parametrize(
    "source",
    [
        "VALUE = build()\n",
        "import os\nos.environ['A'] = 'b'\n",
        "class Thing:\n    pass\n",
        "if True:\n    VALUE = 1\n",
        "@register\ndef helper(): ...\n",
        "def helper(value=build()): ...\n",
        "def setup_module(module): ...\n",
        "def pytest_runtest_setup(item): ...\n",
    ],
)
def test_import_time_behaviour_keeps_the_whole_module(source):
    assert not is_inert(ast.parse(source))
