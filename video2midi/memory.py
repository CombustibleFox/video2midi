"""Handing memory back to the system once a big step is over.

A conversion works on arrays of hundreds of MB. Freed, they go back to the C library's heap,
which often keeps them for later instead of returning them to the system; a server that runs
one conversion after another, each on a thread of its own (with a heap of its own, on Linux),
then looks as if it never lets go, and can run out of memory."""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import gc
import sys


def release() -> None:
	"""Collect what is no longer used and ask the C library to give its free memory back."""
	gc.collect()
	with contextlib.suppress(OSError, AttributeError, TypeError):
		if sys.platform.startswith('linux'):
			ctypes.CDLL('libc.so.6').malloc_trim(0)  # every heap, not just the main one
		elif sys.platform == 'darwin':
			libc = ctypes.CDLL(ctypes.util.find_library('c'))
			libc.malloc_zone_pressure_relief(None, 0)
		elif sys.platform == 'win32':
			ctypes.CDLL('ucrtbase')._heapmin()
