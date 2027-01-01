"""The pytest11 entry point: one option, and the hooks that hand over to `pytest_side`."""

from collections.abc import Generator

import pytest

from testtorrent import pytest_side


def pytest_addoption(parser: pytest.Parser) -> None:
    pytest_side.add_option(parser)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> int | None:
    return pytest_side.refuse(config)


@pytest.hookimpl(wrapper=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> Generator[None]:
    watching = pytest_side.begin(early_config)
    try:
        return (yield)
    finally:
        if watching:
            watching.close()


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session: pytest.Session) -> bool | None:
    return True if pytest_side.takes_over(session) else None


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> bool | None:
    return pytest_side.ask(session)
