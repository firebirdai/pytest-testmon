"""Records what a piece of code read while it ran: files opened, modules imported, functions entered, config keys looked up, environment variables read.

Holds in memory: the reads of the scope now running, what each module under the
checkout read while it was imported, and the digests of files already hashed.
"""

from testtorrent.lib.fingerprint.checkout import Checkout
from testtorrent.lib.fingerprint.recorder import Recorder

__all__ = ["Checkout", "Recorder"]
