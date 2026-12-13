"""The snapshot event stream: pacing, heartbeats, and compression.

Every frame is the whole snapshot, so a client never merges state or asks for a
resync. Hosts report on their own schedules, so a revision follows the last one
within a second on most fleets; sending at most one frame per second and
compressing the stream keeps that cheap (ADR-0037).
"""

from __future__ import annotations

import re
import threading
import time
import zlib
from collections.abc import Callable

from .models import JsonObject
from .service import StateStore

_HEARTBEAT_SECONDS = 15.0
# The loop wakes at this cadence to notice the server shutdown event.
_STOP_POLL_SECONDS = 1.0
# Shortest time between two snapshot frames. The first revision after a quiet
# spell is sent at once; the ones that follow within this time share a frame.
_MIN_FRAME_INTERVAL_SECONDS = 1.0
SNAPSHOT_PREFIX = b"event: snapshot\ndata: "
_HEARTBEAT_FRAME = b"event: heartbeat\ndata: {}\n\n"
_GZIP_WBITS = 31
_ZERO_WEIGHT = re.compile(r"q=0(\.0*)?")


def stream_snapshots(
    state: StateStore,
    shutdown: threading.Event,
    frame: Callable[[JsonObject], bytes],
    send: Callable[[bytes], None],
) -> None:
    """Send snapshots and heartbeats until shutdown or until ``send`` raises."""
    version = -1
    heartbeat_at = time.monotonic() + _HEARTBEAT_SECONDS
    while not shutdown.is_set():
        # A connected event stream is a live viewer: refreshing this every wake
        # keeps the probes on the attended cadence.
        state.record_dashboard_activity()
        snapshot = state.wait_for_update(version, _STOP_POLL_SECONDS)
        if snapshot is not None:
            version = snapshot["version"]
            send(frame(snapshot))
            shutdown.wait(_MIN_FRAME_INTERVAL_SECONDS)
        elif time.monotonic() >= heartbeat_at:
            # Named event (not a comment) so clients can observe stream
            # liveness and reconnect when it stalls.
            send(_HEARTBEAT_FRAME)
        else:
            continue
        heartbeat_at = time.monotonic() + _HEARTBEAT_SECONDS


def accepts_gzip(accept_encoding: str | None) -> bool:
    """Whether an Accept-Encoding header names gzip with a nonzero weight."""
    for item in (accept_encoding or "").lower().split(","):
        coding, _, weight = item.replace(" ", "").partition(";")
        if coding == "gzip":
            return _ZERO_WEIGHT.fullmatch(weight) is None
    return False


class FrameEncoder:
    """Encode one client's frames, as one gzip stream when it accepts that.

    Consecutive snapshots are nearly equal, and one stream lets each refer to
    the previous one. Every frame is flushed, so it arrives whole at once.
    """

    def __init__(self, *, gzip: bool) -> None:
        self.gzip = gzip
        self._stream = zlib.compressobj(wbits=_GZIP_WBITS) if gzip else None

    def encode(self, frame: bytes) -> bytes:
        if self._stream is None:
            return frame
        return self._stream.compress(frame) + self._stream.flush(zlib.Z_SYNC_FLUSH)

    def finish(self) -> bytes:
        """The bytes that end the stream cleanly."""
        return b"" if self._stream is None else self._stream.flush()
