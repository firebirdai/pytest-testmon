"""Record what a test phase read."""

from testmon.consumption.files import (
    CONTENTS_V1,
    DIRECTORY_INPUT_PREFIX,
    FILE_INPUT_PREFIX,
    FileInputs,
    JSON_PROPERTY_PREFIX,
    MISSING,
    active_files,
    collect_import_inputs,
    file_identity,
    input_checksums,
    input_identity,
    is_explicit_input,
    record_input,
)
from testmon.consumption.observed import FileSnapshot, observe_json_property
from testmon.consumption.runtime import (
    OPAQUE,
    RUNTIME_ROOTS,
    enable_runtime_audit,
    opaque_causes,
    record_opaque,
    recording_imports,
    test_requires_execution,
)

__all__ = [
    "CONTENTS_V1",
    "DIRECTORY_INPUT_PREFIX",
    "FILE_INPUT_PREFIX",
    "FileInputs",
    "FileSnapshot",
    "JSON_PROPERTY_PREFIX",
    "MISSING",
    "OPAQUE",
    "RUNTIME_ROOTS",
    "active_files",
    "collect_import_inputs",
    "enable_runtime_audit",
    "file_identity",
    "input_checksums",
    "input_identity",
    "is_explicit_input",
    "observe_json_property",
    "opaque_causes",
    "record_input",
    "record_opaque",
    "recording_imports",
    "test_requires_execution",
]
