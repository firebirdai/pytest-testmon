import shutil
from pathlib import Path

import pydust
from pydust.build import build

# Pydust 0.26.0's build file names `pydust/src/ffi.h` from the project's root, where an installed Pydust is not.
Path("pydust/src").mkdir(parents=True, exist_ok=True)
shutil.copy(Path(pydust.__file__).parent / "src" / "ffi.h", "pydust/src/ffi.h")
build()
