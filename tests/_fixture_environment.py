# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Scope fixture environment changes without clearing unrelated native variables."""

from contextlib import ContextDecorator
import os
import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    _set_native = ctypes.WinDLL("kernel32", use_last_error=True).SetEnvironmentVariableW
    _set_native.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    _set_native.restype = wintypes.BOOL
else:
    _set_native = None


def _restore(values):
    for key in os.environ.keys() - values.keys():
        del os.environ[key]
    for key, value in values.items():
        if os.environ.get(key) != value:
            os.environ[key] = value
        if _set_native is not None and value == "":
            # The Windows CRT interprets putenv(key, "") as removal. CreateProcess
            # must still inherit an explicitly empty entry, including Git config.
            if not _set_native(key, ""):
                raise ctypes.WinError(ctypes.get_last_error())


class patch_environ(ContextDecorator):
    def __init__(self, updates, clear=False):
        self.updates = updates
        self.clear = clear

    def _recreate_cm(self):
        return type(self)(self.updates, self.clear)

    def start(self):
        self.original = os.environ.copy()
        _restore(self.updates if self.clear else {**self.original, **self.updates})
        return os.environ

    def stop(self):
        _restore(self.original)

    __enter__ = start

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop()
