"""The effective pytest settings consumed by a native TestTorrent run."""

from enum import Enum
from hashlib import sha256
from pathlib import Path
from pytest import Config
from testmon.graph import Node, canonical_json


# These configure the transport, invocation scope, or worker placement rather
# than pytest rules. File and node selectors are recorded per discovery unit.
_TRANSPORT = {
    "tmnet",
    "tmnet_api_key",
    "tmnet_url",
    "testtorrent_retry_seconds",
    "tmnet_transport",
    "tmnet_mirror",
    "testmon",
    "testmon_api_key",
    "no-testmon",
}


_SELECTION_CONTROLS = {
    "testmon_noselect",
    "testmon_forceselect",
    "testmon_nocollect",
    "testmon_singleprocess",
}


# Which tests are asked for. Each discovery question records them; a test's own
# answer does not depend on what else was asked.
_SELECTION = {"markexpr", "keyword", "deselect"}


# How results are shown and when a session stops, not what a test does.
_REPORTING = {
    "verbose",
    "quiet",
    "reportchars",
    "xmlpath",
    "junitprefix",
    "tbstyle",
    "showlocals",
    "showcapture",
    "durations",
    "durations_min",
    "color",
    "code_highlight",
    "no_header",
    "no_summary",
    "fold_skipped",
    "force_short_summary",
    "disable_warnings",
    "maxfail",
}


_PLACEMENT = {
    "file_or_dir",
    "testmon_order_seed",
    "testmon_list_reused",
    "numprocesses",
    "maxprocesses",
    "maxworkerrestart",
    "dist",
    "tx",
    "px",
    "rsyncdir",
    "rsyncignore",
    "distload",
    "loadscopereorder",
    "maxschedchunk",
    "testrunuid",
    "basetemp",
    "inifilename",
}


def _value(value: object, root: Path):
    if isinstance(value, Path):
        return (
            value.relative_to(root).as_posix()
            if value.is_relative_to(root)
            else value.as_posix()
        )
    if isinstance(value, Enum):
        return _value(value.value, root)
    if isinstance(value, dict):
        return {str(key): _value(item, root) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        items = [_value(item, root) for item in value]
        return (
            sorted(items, key=canonical_json)
            if isinstance(value, (set, frozenset))
            else items
        )
    return value


def effective_pytest_configuration(config: Config) -> Node:
    """Pin pytest's resolved settings without consuming unrelated TOML sections.

    Pytest has already installed its plugin ini schema and applied override
    options. Retain both the values actually returned by getini and explicit
    pytest ini entries so a plugin inspecting presence also remains bound.
    """
    raw = {
        name: _value(value, config.rootpath)
        for name, value in config.inicfg.items()
        if name not in _TRANSPORT
        # What it adds is in the options and ini values it set.
        and name != "addopts"
    }
    ini = {
        name: _value(config.getini(name), config.rootpath)
        for name in config._parser._inidict
        if name not in _TRANSPORT and name != "addopts"
    }
    options = {
        name: _value(value, config.rootpath)
        for name, value in vars(config.option).items()
        if name not in _TRANSPORT
        and name not in _PLACEMENT
        and name not in _SELECTION_CONTROLS
        and name not in _SELECTION
        and name not in _REPORTING
        and name != "override_ini"
    }
    encoded = canonical_json({"ini": ini, "declared": raw, "options": options})
    return Node.create(
        "input",
        {
            "slot": "pytest.effective-config",
            "type": "pytest-config-v1",
            "presence": "present",
            "digest": sha256(encoded).hexdigest(),
        },
    )
