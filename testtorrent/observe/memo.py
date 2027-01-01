"""What keeps what a memoised value consumed.

From graph.md, "Limits of observation":

> **A value memoised in the process** is used later without its code running. Observation never replaces a class that code outside the plugin can see, because libraries such as pydantic tell classes apart by identity. `functools.cached_property` therefore stays the [standard class](https://docs.python.org/3/library/functools.html#functools.cached_property): the plugin watches its `__get__` and gives it `__set__` and `__delete__`, so that every access comes through `__get__` ([descriptors](https://docs.python.org/3/howto/descriptor.html)). The functions `functools.lru_cache` and `functools.cache` are replaced before the project is imported. Beside each value is kept what computing it consumed. Computing it is not a question of its own: every question that is given the value, the first one included, consumes what computing it consumed.
"""

import functools
from collections.abc import Callable
from typing import ParamSpec, TypeVar

from testtorrent.observe.scope import Scope, pop, push, sink

Arguments = ParamSpec("Arguments")
Result = TypeVar("Result")

_LRU_CACHE = functools.lru_cache
_GET = functools.cached_property.__get__


def watch_functools() -> None:
    """Watch the standard cached_property and put the two caching functions into functools."""
    functools.lru_cache = lru_cache
    functools.cache = cache
    functools.cached_property.__get__ = _watched_get
    functools.cached_property.__set__ = _watched_set
    functools.cached_property.__delete__ = _watched_delete


def _computed(function: Callable[[], Result]) -> tuple[Result, Scope]:
    """Compute a value and keep what computing it consumed; a failure consumes it too."""
    record = Scope()
    push(record)
    computed = False
    try:
        value = function()
        computed = True
    finally:
        pop(record)
        if not computed:
            sink().merge(record)
    return value, record


def lru_cache(
    maxsize: int | None = 128, typed: bool = False
) -> Callable[[Callable[Arguments, Result]], Callable[Arguments, Result]]:
    """Memoise like functools.lru_cache and consume again on every hit."""
    if callable(maxsize):
        return _memoised(maxsize, 128, typed)

    def decorate(function: Callable[Arguments, Result]) -> Callable[Arguments, Result]:
        """Memoise one function."""
        return _memoised(function, maxsize, typed)

    return decorate


def _memoised(
    function: Callable[Arguments, Result], maxsize: int | None, typed: bool
) -> Callable[Arguments, Result]:
    """Let the original cache hold each value together with its record."""

    def compute(*args: Arguments.args, **kwargs: Arguments.kwargs) -> tuple[Result, Scope]:
        """Compute a value with what computing it consumed."""
        return _computed(lambda: function(*args, **kwargs))

    held = _LRU_CACHE(maxsize, typed)(compute)

    def given(*args: Arguments.args, **kwargs: Arguments.kwargs) -> Result:
        """Give a memoised value and consume what computing it consumed."""
        value, record = held(*args, **kwargs)
        sink().merge(record)
        return value

    functools.update_wrapper(given, function)
    given.cache_info = held.cache_info
    given.cache_clear = held.cache_clear
    given.cache_parameters = held.cache_parameters
    return given


def cache(function: Callable[Arguments, Result]) -> Callable[Arguments, Result]:
    """Memoise like functools.cache and consume again on every hit."""
    return _memoised(function, None, False)


def _watched_get(self: functools.cached_property, instance: object, owner: type | None = None) -> object:
    """Give the value and consume what computing it consumed."""
    if instance is None:
        return self
    held = getattr(instance, "__dict__", None)
    if held is None or self.attrname is None:
        return _GET(self, instance, owner)
    records = f"_testtorrent_{self.attrname}"
    if self.attrname not in held:
        value, record = _computed(lambda: _GET(self, instance, owner))
        held[records] = record
    if records in held:
        sink().merge(held[records])
    return held[self.attrname]


# Having these makes it a data descriptor, so that every access comes through __get__.
def _watched_set(self: functools.cached_property, instance: object, value: object) -> None:
    """Set the value, which nothing computed."""
    instance.__dict__[self.attrname] = value
    instance.__dict__.pop(f"_testtorrent_{self.attrname}", None)


def _watched_delete(self: functools.cached_property, instance: object) -> None:
    """Forget the value."""
    del instance.__dict__[self.attrname]
    instance.__dict__.pop(f"_testtorrent_{self.attrname}", None)
