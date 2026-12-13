"""Deadline-bounded collector process I/O and cancellation ownership."""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import threading
import time
import weakref
from contextlib import suppress
from dataclasses import dataclass
from typing import IO

_PROCESS_IO_CHUNK_BYTES = 65_536


@dataclass(frozen=True, slots=True)
class _BoundedProcessResult:
    returncode: int
    stdout: str
    stderr: str


class _ProcessOutputLimitExceeded(RuntimeError):
    pass


class _ProcessCancelled(RuntimeError):
    pass


class _ActiveProcessRegistry:
    """Own active collectors so shutdown can interrupt them without polling."""

    def __init__(self) -> None:
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._processes: set[subprocess.Popen[bytes]] = set()
        # Raw descriptors: the registry lives for the whole probe lifetime and
        # selectors accept integer descriptors directly. A finalizer reclaims
        # both ends so recreating probes never leaks the wake-up pipe.
        self.cancel_wakeup, self._cancel_write_fd = os.pipe()
        os.set_blocking(self._cancel_write_fd, False)
        self._finalizer = weakref.finalize(
            self,
            _ActiveProcessRegistry._close_fds,
            self.cancel_wakeup,
            self._cancel_write_fd,
        )

    @staticmethod
    def _close_fds(read_fd: int, write_fd: int) -> None:
        for fd in (read_fd, write_fd):
            with suppress(OSError):
                os.close(fd)

    def close(self) -> None:
        """Idempotently reclaim the wake-up pipe once the probe is done."""
        self._finalizer()

    def register(self, process: subprocess.Popen[bytes]) -> bool:
        with self._lock:
            if self.cancelled.is_set():
                return False
            self._processes.add(process)
            return True

    def unregister(self, process: subprocess.Popen[bytes]) -> None:
        with self._lock:
            self._processes.discard(process)

    def cancel(self) -> None:
        self.cancelled.set()
        # Level-triggered wake-up: the byte is intentionally never consumed,
        # so every selector that registered the read end stays readable.
        with suppress(OSError):
            os.write(self._cancel_write_fd, b"x")
        with self._lock:
            processes = tuple(self._processes)
        for process in processes:
            _kill_process_group(process)


def _kill_process_group(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        with suppress(OSError):
            process.kill()


def _run_bounded_process(
    command: list[str],
    *,
    input_text: str,
    timeout_seconds: float,
    max_output_bytes: int,
    environment: dict[str, str],
    process_registry: _ActiveProcessRegistry | None = None,
) -> _BoundedProcessResult:
    """Bound script delivery, output collection and exit by one deadline."""
    if process_registry is not None and process_registry.cancelled.is_set():
        raise _ProcessCancelled
    script = input_text.encode("utf-8")
    deadline = time.monotonic() + timeout_seconds
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        start_new_session=True,
        bufsize=0,
    )
    exchange = _PipeExchange(process, script, max_output_bytes)
    try:
        if process_registry is not None and not process_registry.register(process):
            raise _ProcessCancelled
        returncode = None
        try:
            if exchange.run(deadline, process_registry):
                returncode = _exit_status(process, deadline)
        finally:
            if not exchange.finished:
                # Also when the child itself has exited: a descendant that
                # inherited the pipes keeps them open and must not outlive us.
                _kill_process_group(process)
        if process_registry is not None and process_registry.cancelled.is_set():
            raise _ProcessCancelled
        if returncode is None:
            raise subprocess.TimeoutExpired(
                command,
                timeout_seconds,
                output=bytes(exchange.output["stdout"]),
                stderr=bytes(exchange.output["stderr"]),
            )
        return _BoundedProcessResult(
            returncode=returncode,
            stdout=exchange.output["stdout"].decode("utf-8", errors="replace"),
            stderr=exchange.output["stderr"].decode("utf-8", errors="replace"),
        )
    finally:
        if process_registry is not None:
            process_registry.unregister(process)
        if process.poll() is None:
            _kill_process_group(process)
        with suppress(OSError, subprocess.TimeoutExpired):
            process.wait(timeout=1)
        exchange.close()


def _exit_status(process: subprocess.Popen[bytes], deadline: float) -> int | None:
    """Wait for the exit within the deadline; ``None`` when it passes."""
    try:
        return process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        return None


class _PipeExchange:
    """Feed a child's stdin and collect its output without blocking on either."""

    def __init__(
        self, process: subprocess.Popen[bytes], script: bytes, max_output_bytes: int
    ) -> None:
        assert process.stdin and process.stdout and process.stderr
        self.output = {"stdout": bytearray(), "stderr": bytearray()}
        self._stdin = process.stdin
        self._stdout = process.stdout
        self._stderr = process.stderr
        self._pending = memoryview(script)
        self._budget = max_output_bytes
        self.finished = False

    def run(self, deadline: float, registry: _ActiveProcessRegistry | None) -> bool:
        """Exchange until every pipe closes; ``False`` when the deadline passes."""
        with selectors.DefaultSelector() as selector:
            for name, stream in (("stdout", self._stdout), ("stderr", self._stderr)):
                selector.register(stream, selectors.EVENT_READ, (name, stream))
            if self._pending:
                os.set_blocking(self._stdin.fileno(), False)
                selector.register(self._stdin, selectors.EVENT_WRITE)
            else:
                self._stdin.close()
            open_pipes = len(selector.get_map())
            if registry is not None:
                # Level-triggered: the wake-up byte stays unread so concurrent
                # probes sharing the registry all observe it.
                selector.register(registry.cancel_wakeup, selectors.EVENT_READ)
            while open_pipes:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                for key, _mask in selector.select(remaining):
                    if registry is not None and key.fd == registry.cancel_wakeup:
                        raise _ProcessCancelled
                    closed = (
                        self._write_input()
                        if key.data is None
                        else self._read(*key.data)
                    )
                    if closed:
                        selector.unregister(key.fileobj)
                        open_pipes -= 1
                        (self._stdin if key.data is None else key.data[1]).close()
        self.finished = True
        return True

    def _write_input(self) -> bool:
        """Send what the pipe accepts; ``True`` once nothing is left to send."""
        try:
            written = os.write(
                self._stdin.fileno(), self._pending[:_PROCESS_IO_CHUNK_BYTES]
            )
        except BlockingIOError:
            return False
        except BrokenPipeError:
            # The child stopped reading; its exit status and stderr say why.
            return True
        self._pending = self._pending[written:]
        return not self._pending

    def _read(self, name: str, stream: IO[bytes]) -> bool:
        """Collect one chunk; ``True`` at the end of the stream."""
        chunk = os.read(stream.fileno(), _PROCESS_IO_CHUNK_BYTES)
        self._budget -= len(chunk)
        if self._budget < 0:
            raise _ProcessOutputLimitExceeded
        self.output[name].extend(chunk)
        return not chunk

    def close(self) -> None:
        for stream in (self._stdin, self._stdout, self._stderr):
            with suppress(OSError):
                stream.close()
