from __future__ import annotations

import http.client
import json
import threading
import time
import unittest
import zlib
from unittest import mock

from mocop import web_events
from mocop.models import ProbeResult
from mocop.service import StateStore
from mocop.web import MonitorHttpServer
from mocop.web_events import FrameEncoder, accepts_gzip, stream_snapshots


class _Clock:
    """Time that only passes while the stream waits."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now


class _State:
    """Revisions at fixed times, read through the stream's own clock."""

    def __init__(self, clock: _Clock, revisions: tuple[float, ...]) -> None:
        self._clock, self._revisions = clock, revisions
        self.viewers = 0

    def record_dashboard_activity(self) -> None:
        self.viewers += 1

    def wait_for_update(self, after_version: int, timeout_seconds: float):
        deadline = self._clock.now + timeout_seconds
        pending = self._revisions[after_version + 1 :]
        if not pending or pending[0] > deadline:
            self._clock.now = deadline
            return None
        self._clock.now = max(self._clock.now, pending[0])
        return {"version": sum(at <= self._clock.now for at in self._revisions) - 1}


class _Shutdown:
    def __init__(self, clock: _Clock, at: float) -> None:
        self._clock, self._at = clock, at

    def is_set(self) -> bool:
        return self._clock.now >= self._at

    def wait(self, seconds: float) -> None:
        self._clock.now += seconds


class StreamTests(unittest.TestCase):
    def frames(self, revisions: tuple[float, ...], until: float) -> list[object]:
        clock = _Clock()
        state = _State(clock, revisions)
        sent: list[object] = []
        with mock.patch.object(web_events, "time", clock):
            stream_snapshots(
                state,
                _Shutdown(clock, until),
                lambda snapshot: snapshot["version"],
                lambda frame: sent.append((round(clock.now, 2), frame)),
            )
        self.assertGreater(state.viewers, 0)
        return sent

    def test_revisions_within_a_second_share_one_frame(self) -> None:
        # The first revision goes out at once. The burst after it becomes one
        # frame that carries the latest version, and a lone one is not delayed.
        self.assertEqual(
            self.frames((0, 0.2, 0.4, 0.9, 5.5), until=6),
            [(0, 0), (1.0, 3), (5.5, 4)],
        )

    def test_a_quiet_stream_sends_heartbeats(self) -> None:
        sent = self.frames((0,), until=40)
        self.assertEqual(sent[0], (0, 0))
        self.assertEqual(
            [frame for _at, frame in sent[1:]], [b"event: heartbeat\ndata: {}\n\n"] * 2
        )

    def test_gzip_is_used_only_when_the_client_names_it(self) -> None:
        for header in ("gzip", "gzip, deflate, br, zstd", "br, GZIP ; q=0.5"):
            with self.subTest(header=header):
                self.assertTrue(accepts_gzip(header))
        for header in (
            None,
            "",
            "identity",
            "br",
            "x-gzip",
            "gzip;q=0",
            "gzip; q=0.000",
        ):
            with self.subTest(header=header):
                self.assertFalse(accepts_gzip(header))

    def test_each_compressed_frame_arrives_whole_and_repeats_cost_little(self) -> None:
        encoder = FrameEncoder(gzip=True)
        decoder = zlib.decompressobj(wbits=31)
        frames = [
            b"event: snapshot\ndata: "
            + json.dumps(
                {"version": version, "hosts": [f"gpu-{n}" for n in range(900)]}
            ).encode()
            + b"\n\n"
            for version in range(3)
        ]
        encoded = [encoder.encode(frame) for frame in frames]
        self.assertEqual([decoder.decompress(item) for item in encoded], frames)
        self.assertLess(len(encoded[1]), len(frames[1]) / 50)
        self.assertEqual(decoder.decompress(encoder.finish()), b"")
        self.assertTrue(decoder.eof)

        plain = FrameEncoder(gzip=False)
        self.assertEqual((plain.encode(frames[0]), plain.finish()), (frames[0], b""))


class StreamOverHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = StateStore(5)
        self.state.set_hosts(("gpu-1",))
        self.state.apply(ProbeResult("gpu-1", "online", 1))
        self.server = MonitorHttpServer(
            ("127.0.0.1", 0), self.state, access_token="", authentication="none"
        )
        thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def open(
        self, **headers: str
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        self.addCleanup(connection.close)
        connection.request("GET", "/api/events", headers=headers)
        return connection, connection.getresponse()

    def test_the_stream_is_compressed_only_on_request(self) -> None:
        _connection, plain = self.open()
        self.assertIsNone(plain.getheader("Content-Encoding"))
        self.assertEqual(plain.getheader("Vary"), "Accept-Encoding")
        self.assertEqual(plain.readline(), b"event: snapshot\n")

        _connection, packed = self.open(**{"Accept-Encoding": "gzip, br"})
        self.assertEqual(packed.getheader("Content-Encoding"), "gzip")
        decoder, text = zlib.decompressobj(wbits=31), b""
        while b"\n\n" not in text:
            text += decoder.decompress(packed.read1(65536))
        snapshot = json.loads(text.split(b"data: ", 1)[1])
        self.assertEqual(snapshot["servers"][0]["host"], "gpu-1")
        # A server that stops ends the gzip stream instead of truncating it.
        self.server.shutdown_event.set()
        while chunk := packed.read1(65536):
            decoder.decompress(chunk)
        self.assertTrue(decoder.eof)

    def test_presence_ends_soon_after_the_client_leaves(self) -> None:
        with (
            mock.patch("mocop.service._DASHBOARD_ATTENDED_WINDOW_SECONDS", 1.0),
            mock.patch("mocop.web_events._MIN_FRAME_INTERVAL_SECONDS", 0),
        ):
            connection, response = self.open()
            response.readline()
            self.assertTrue(self.state.dashboard_attended())
            response.close()
            connection.close()
            deadline = time.monotonic() + 10
            latency = 2
            while self.state.dashboard_attended() and time.monotonic() < deadline:
                # The next revisions make the server notice the closed socket.
                self.state.apply(ProbeResult("gpu-1", "online", latency))
                latency += 1
                time.sleep(0.02)
            self.assertFalse(self.state.dashboard_attended())


if __name__ == "__main__":
    unittest.main()
