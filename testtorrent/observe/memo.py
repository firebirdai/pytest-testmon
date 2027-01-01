"""The functools replacements that keep what a memoised value consumed.

From graph.md, "Limits of observation":

> **A value memoised in the process** is used later without its code running. The plugin replaces `functools.lru_cache`, `functools.cache` and `functools.cached_property` before the project is imported; the replacement keeps, beside each value, what computing it consumed. Computing it is not a question of its own: every question that is given the value, the first one included, consumes what computing it consumed.
"""

import functools
from collections.abc import Callable
from typing import Generic, ParamSpec, TypeVar

from testtorrent.observe.scope import Scope, pop, push, sink

Arguments = ParamSpec("Arguments")
Result = TypeVar("Result")

_LRU_CACHE = functools.lru_cache
_CACHED_PROPERTY = functools.cached_property


def replace_functools() -> None:
    """Put the three replacements into functools."""
    functools.lru_cache = lru_cache
    functools.cache = cache
    functools.cached_property = cached_property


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


class cached_property(_CACHED_PROPERTY, Generic[Result]):
    """Memoise like functools.cached_property and consume again on every access."""

    def __get__(self, instance: object, owner: type | None = None) -> Result:
        """Give the value and consume what computing it consumed."""
        if instance is None:
            return self
        held = instance.__dict__
        records = f"_testtorrent_{self.attrname}"
        if self.attrname not in held:
            held[self.attrname], held[records] = _computed(lambda: self.func(instance))
        if records in held:
            sink().merge(held[records])
        return held[self.attrname]

    # Defining these makes this a data descriptor, so that every access comes through __get__.
    def __set__(self, instance: object, value: Result) -> None:
        """Set the value, which nothing computed."""
        instance.__dict__[self.attrname] = value
        instance.__dict__.pop(f"_testtorrent_{self.attrname}", None)

    def __delete__(self, instance: object) -> None:
        """Forget the value."""
        del instance.__dict__[self.attrname]
        instance.__dict__.pop(f"_testtorrent_{self.attrname}", None)
