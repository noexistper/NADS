"""Crash-released host-wide lease for the single local inference slot."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from pathlib import Path


_process_gate = threading.Lock()
_lock_path = Path(tempfile.gettempdir()) / (
    "nads-local-inference-" + hashlib.sha256(os.environ.get("COMPUTERNAME", "host").encode()).hexdigest()[:16] + ".lock"
)


class LocalInferenceLease:
    """Nonblocking inter-process lock; the OS releases it when the worker exits."""

    def __init__(self, file_handle):
        self._file = file_handle
        self._released = False

    @classmethod
    def try_acquire(cls) -> "LocalInferenceLease | None":
        if not _process_gate.acquire(blocking=False):
            return None
        file_handle = None
        try:
            file_handle = _lock_path.open("a+b")
            if file_handle.seek(0, os.SEEK_END) == 0:
                file_handle.write(b"\0")
                file_handle.flush()
            file_handle.seek(0)
            if os.name == "nt":
                import msvcrt
                try:
                    msvcrt.locking(file_handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    file_handle.close()
                    _process_gate.release()
                    return None
            else:
                import fcntl
                try:
                    fcntl.flock(file_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    file_handle.close()
                    _process_gate.release()
                    return None
            return cls(file_handle)
        except BaseException:
            if file_handle is not None:
                file_handle.close()
            _process_gate.release()
            raise

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        try:
            self._file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        finally:
            self._file.close()
            _process_gate.release()
