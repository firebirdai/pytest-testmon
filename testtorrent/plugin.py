"""The pytest11 entry point: one option, and the hooks that hand over to `pytest_side`."""

import pytest

from testtorrent import pytest_side


def pytest_addoption(parser: pytest.Parser) -> None:
    pytest_side.add_option(parser)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> int | None:
    return pytest_side.refuse(config)


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session: pytest.Session) -> bool | None:
    return True if pytest_side.takes_over(session) else None


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> bool | None:
    return pytest_side.ask(session)
