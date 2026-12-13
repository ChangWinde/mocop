"""Private-file primitives shared by the configuration and service lifecycle:
the metadata test, the lock, and the one crash-safe write.

Mocop is Linux-only, so ``O_NOFOLLOW`` is always available and Python file
descriptors are non-inheritable by default; callers therefore never need to
probe ``os`` for flags before opening a private path.
"""

from __future__ import annotations

import fcntl
import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path

PRIVATE_FILE_MODE = 0o600
_GROUP_OTHER_BITS = 0o077


def is_private_regular_file(metadata: os.stat_result) -> bool:
    """Return whether an open descriptor names the caller's own 0600 file."""
    return (
        stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == os.geteuid()
        and not metadata.st_mode & _GROUP_OTHER_BITS
    )


def write_private_file(
    path: Path,
    content: bytes,
    *,
    exclusive: bool = False,
    mode: int = PRIVATE_FILE_MODE,
) -> None:
    """Publish ``content`` at ``path`` whole or not at all.

    The bytes are synced under a temporary name beside ``path`` and then given
    their final name in one step, so a crash leaves the previous file (or no
    file), never a truncated one. ``exclusive`` refuses any existing name,
    including a dangling symlink, with ``FileExistsError``. ``OSError`` means
    ``path`` is unchanged.
    """
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        # Gone already after a replace; the second name after a link.
        with suppress(FileNotFoundError):
            os.unlink(temporary)
    _sync_directory(path.parent)


def _sync_directory(path: Path) -> None:
    """Make a published name survive power loss where the filesystem can.

    Some network and FUSE filesystems refuse to sync a directory. The file is
    complete and visible by now, so reporting a failed write would be wrong.
    """
    with suppress(OSError):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def acquire_private_lock(path: Path) -> int:
    """Create or open a private lock file and take its exclusive ``flock``.

    The returned descriptor owns the lock; ``release_private_lock`` unlocks
    and closes it. ``OSError`` (including a synthesized one for a lock path
    that is not a private regular file) leaves no descriptor open.
    """
    descriptor = os.open(
        path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, PRIVATE_FILE_MODE
    )
    try:
        if not is_private_regular_file(os.fstat(descriptor)):
            raise OSError(f"lock file is not private: {path}")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


def release_private_lock(descriptor: int) -> None:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)
