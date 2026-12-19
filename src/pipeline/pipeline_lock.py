"""
Cross-Platform Non-Blocking OS File Lock for Medallion Pipeline & Fast-Path Ingestion.
Prevents concurrent writes to Bronze/Silver/Gold/models:
  - Two overlapping refresh_pipeline.py runs -> second exits immediately with PipelineLockBusyError
  - Fast-Path On-Demand write while refresh_pipeline is active -> returns maintenance notice
Uses stdlib OS advisory locks (msvcrt on Windows, fcntl on Linux/macOS) so locks are
automatically released by the OS kernel even if a process terminates unexpectedly.
"""

import os
import sys
import time
from contextlib import contextmanager


class PipelineLockBusyError(RuntimeError):
    """Raised when another pipeline or Fast-Path process currently holds the data write lock."""


def default_lock_path(bronze_dir: str) -> str:
    return os.path.join(os.path.abspath(bronze_dir), ".pipeline.lock")


@contextmanager
def acquire_pipeline_lock(lock_path: str, owner: str = "pipeline"):
    """
    Acquires an exclusive non-blocking OS file lock at `lock_path`.
    Raises PipelineLockBusyError immediately if already held by another process.
    Always unlocks and closes the descriptor in `finally`.
    """
    parent = os.path.dirname(os.path.abspath(lock_path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked = True
            except OSError as exc:
                raise PipelineLockBusyError(
                    f"Pipeline write lock is busy ({lock_path}): another refresh/write is active."
                ) from exc
        else:
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError as exc:
                raise PipelineLockBusyError(
                    f"Pipeline write lock is busy ({lock_path}): another refresh/write is active."
                ) from exc

        # Record owner metadata for diagnostics (best-effort)
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            info = f"owner={owner} pid={os.getpid()} ts={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
            os.write(fd, info.encode("utf-8"))
        except OSError:
            pass

        yield lock_path
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass
