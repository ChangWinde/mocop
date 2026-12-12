from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from mocop import client
from mocop.__main__ import main
from mocop.api_manifest import API_ROUTES
from mocop.config_loader import load_config
from mocop.models import ProbeResult
from mocop.service import StateStore
from mocop.web import MonitorHttpServer

TOKEN = "C" * 43


class ApiClientTests(unittest.TestCase):
    """`mocop api` against a real loopback server: address and capability come
    from the configuration directory, bodies pass through untouched."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = StateStore(5)
        self.server = MonitorHttpServer(
            ("127.0.0.1", 0), self.state, access_token=TOKEN
        )
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self._stop_server)
        self.config_path = self.root / "config.json"
        self.config_path.write_text(
            json.dumps(
                {
                    "ssh_config": str(self.root / "ssh-config"),
                    "auto_discover": False,
                    "hosts": ["gpu-1"],
                    "exclude_hosts": [],
                    "poll_interval_seconds": 5,
                    "probe_timeout_seconds": 12,
                    "connect_timeout_seconds": 5,
                    "max_workers": 2,
                    "listen_host": "127.0.0.1",
                    "listen_port": self.server.server_port,
                }
            ),
            encoding="utf-8",
        )
        token_path = self.root / "access-token"
        token_path.write_text(TOKEN + "\n", encoding="ascii")
        os.chmod(token_path, 0o600)

    def _stop_server(self) -> None:
        if self.thread.is_alive():
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=5)

    def run_api(self, *argv: str) -> tuple[int, bytes]:
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with redirect_stdout(stdout):
            code = main(["api", *argv, "--config", str(self.config_path)])
        stdout.flush()
        return code, stdout.buffer.getvalue()

    def test_authenticated_and_public_routes_pass_their_bodies_through(self) -> None:
        code, body = self.run_api("/api/snapshot")
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(body)["appVersion"], self.state.snapshot()["appVersion"]
        )
        self.assertTrue(body.endswith(b"\n"))

        code, body = self.run_api("/healthz")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(body)["status"], "ok")

        code, body = self.run_api("/metrics")
        self.assertEqual(code, 0)
        self.assertIn(b"# TYPE mocop_build_info gauge", body)

        code, body = self.run_api("/api/capacity?gpus=2&min_vram_gib=40")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(body)["request"]["gpuCount"], 2)

    def test_brief_renders_text_or_passes_the_json_through(self) -> None:
        def run_brief(*argv: str) -> tuple[int, bytes]:
            stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            with redirect_stdout(stdout):
                code = main(["brief", *argv, "--config", str(self.config_path)])
            stdout.flush()
            return code, stdout.buffer.getvalue()

        self.state.set_hosts(("gpu-1",))
        self.state.apply(
            ProbeResult("gpu-1", "unreachable", 1, message="SSH connection timed out")
        )
        code, body = run_brief("--hours", "6")
        self.assertEqual(code, 0)
        text = body.decode("utf-8")
        self.assertIn("· last 6h · fleet CRITICAL\n", text)
        self.assertIn("hosts 0/1 online, offline: gpu-1", text)
        self.assertIn(
            "  !! gpu-1 connectivity SSH · 0m · SSH connection timed out", text
        )
        self.assertIn("changes since ", text)
        self.assertIn("usage (memory): 0 GPU-hours", text)

        code, body = run_brief("--json")
        self.assertEqual(code, 0)
        brief = json.loads(body)
        self.assertEqual(brief["windowHours"], 24)
        self.assertEqual(brief["attention"]["items"][0]["hosts"], ["gpu-1"])

        # A service error keeps the JSON envelope and the `mocop api` exit code.
        self.server.shutdown()
        self.server.server_close()
        code, body = run_brief()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(body)["code"], "CONNECTION_FAILED")

    def test_server_errors_keep_the_envelope_and_exit_one(self) -> None:
        code, body = self.run_api("/api/history?host=gpu-1&limit=1")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(body)["code"], "INVALID_LIMIT")

        code, body = self.run_api("/api/nope")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(body)["code"], "NOT_FOUND")

    def test_dashboard_tiers_and_malformed_targets_are_refused_locally(self) -> None:
        dashboard_routes = [
            path
            for method, path, access in API_ROUTES
            if method == "GET" and access == "reader"
        ]
        self.assertIn("/api/inventory", dashboard_routes)
        for path in dashboard_routes:
            with self.subTest(path=path):
                code, body = self.run_api(path)
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(body)["code"], "DASHBOARD_ONLY")
        # A writer route needs an explicit body, so a bare path can never
        # trigger a restart or an update by accident; a read route takes none.
        code, body = self.run_api("/api/service/restart")
        self.assertEqual((code, json.loads(body)["code"]), (2, "BODY_REQUIRED"))
        code, body = self.run_api("/api/snapshot", "--data", "{}")
        self.assertEqual((code, json.loads(body)["code"]), (2, "METHOD_NOT_ALLOWED"))
        for target in ("api/meta", "http://127.0.0.1/api/meta", "/api/meta#x"):
            with self.subTest(target=target):
                code, body = self.run_api(target)
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(body)["code"], "INVALID_TARGET")

    def test_targets_and_timeouts_that_cannot_form_a_request_are_usage_errors(
        self,
    ) -> None:
        # urllib refuses spaces, control characters, and non-ASCII text only
        # while writing the request line; that must be the documented
        # INVALID_TARGET envelope with exit 2, not a traceback.
        for target in (
            "/api/capacity?model=RTX 4090",
            "/api/capacity?model=Ü",
            "/api/capacity?model=a\tb",
            "/api/capacity?model=a\x01b",
            "//[gpu/api/meta",
        ):
            with self.subTest(target=target):
                code, body = self.run_api(target)
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(body)["code"], "INVALID_TARGET")
        # The percent-encoded spelling reaches the server unchanged.
        code, body = self.run_api("/api/capacity?model=RTX%204090")
        self.assertEqual(code, 0, body)
        self.assertEqual(json.loads(body)["request"]["model"], "RTX 4090")

        # A socket timeout must be a positive finite number of seconds; the
        # socket layer otherwise raises ValueError or turns 0 into a
        # non-blocking connect that is misreported as an unreachable service.
        for timeout in ("-1", "0", "nan", "inf", "1e12", "soon"):
            with self.subTest(timeout=timeout):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as exit:
                    self.run_api("/api/meta", "--timeout", timeout)
                self.assertEqual(exit.exception.code, 2)
                self.assertIn("--timeout", stderr.getvalue())

    def test_writer_routes_take_a_json_body_and_reach_the_handler(self) -> None:
        # The CLI presents the listener's own origin and the same-origin
        # marker, so the request clears the write guard and the handler
        # answers; here the probe controller queues it and reports back.
        control = _ProbeControl()
        self.server.probe_control = control
        code, body = self.run_api("/api/probe", "--data", '{"host": "gpu-1"}')
        self.assertEqual(code, 0, body)
        self.assertEqual(json.loads(body)["status"], "queued")
        self.assertEqual(control.hosts, ["gpu-1"])
        # The body can come from a file; the server still validates it.
        request_file = self.root / "body.json"
        request_file.write_text('{"host": "gpu-1"}', encoding="utf-8")
        code, body = self.run_api("/api/probe", "--data", f"@{request_file}")
        self.assertEqual(code, 0, body)
        code, body = self.run_api("/api/probe", "--data", '{"host": "bad host"}')
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(body)["code"], "INVALID_SETTINGS")
        code, body = self.run_api("/api/probe", "--data", "not json")
        self.assertEqual((code, json.loads(body)["code"]), (1, "INVALID_JSON"))
        code, body = self.run_api("/api/probe", "--data", "@/nonexistent/body.json")
        self.assertEqual((code, json.loads(body)["code"]), (2, "INVALID_TARGET"))
        # A write never counts as an attended dashboard viewer.
        self.assertIsNone(self.state._dashboard_last_seen)

    def test_missing_capability_and_unreachable_service_are_reported(self) -> None:
        (self.root / "access-token").unlink()
        code, body = self.run_api("/api/snapshot")
        self.assertEqual(code, 2)
        envelope = json.loads(body)
        self.assertEqual(envelope["code"], "TOKEN_UNAVAILABLE")
        self.assertIn("--token-file", envelope["error"])
        # Public routes never need the capability.
        self.assertEqual(self.run_api("/api/meta")[0], 0)

        elsewhere = self.root / "token.txt"
        elsewhere.write_text(TOKEN, encoding="ascii")
        os.chmod(elsewhere, 0o600)
        self.assertEqual(
            self.run_api("/api/snapshot", "--token-file", str(elsewhere))[0], 0
        )

        self._stop_server()
        code, body = self.run_api("/api/meta")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(body)["code"], "CONNECTION_FAILED")

    def test_proxy_environment_never_sees_the_capability(self) -> None:
        # A proxy variable meant for outbound traffic must not route the
        # Bearer header off the loopback listener.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed_port = probe.getsockname()[1]
        environment = {
            name: value
            for name, value in os.environ.items()
            if not name.lower().endswith("_proxy")
        }
        environment["http_proxy"] = f"http://127.0.0.1:{closed_port}"
        # urlopen caches an opener that read the environment on first use.
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("urllib.request._opener", None),
        ):
            code, body = self.run_api("/api/snapshot")
        self.assertEqual(code, 0, body)

    def test_event_stream_is_forwarded_line_by_line(self) -> None:
        config = load_config(self.config_path)
        response = client.request(
            "/api/events", config_path=self.config_path, timeout=5
        )
        self.assertEqual(response.body, b"")
        assert response.lines is not None
        first = next(response.lines)
        self.assertEqual(first, b"event: snapshot\n")
        payload = json.loads(next(response.lines).removeprefix(b"data: "))
        self.assertEqual(payload["pollIntervalSeconds"], config.poll_interval_seconds)

    def test_silent_event_stream_becomes_a_connection_failure(self) -> None:
        # A followed stream that stops delivering heartbeats must end with the
        # envelope and exit code of an unreachable service, not a traceback.
        with patch.object(client, "_STREAM_SILENCE_SECONDS", 0.5):
            response = client.request(
                "/api/events", config_path=self.config_path, timeout=0.5
            )
            assert response.lines is not None
            self.assertEqual(next(response.lines), b"event: snapshot\n")
            # The fixture store publishes nothing else and the heartbeat is
            # 15 s away, so the next read outlives the shortened silence bound.
            with self.assertRaises(client.ApiClientError) as raised:
                for _line in response.lines:
                    pass
        self.assertEqual(raised.exception.code, "CONNECTION_FAILED")
        self.assertEqual(raised.exception.exit_code, 1)

    def test_wildcard_binds_map_to_loopback(self) -> None:
        config = load_config(self.config_path)
        for listen_host, expected in (
            ("0.0.0.0", "http://127.0.0.1:1"),
            ("::", "http://[::1]:1"),
            ("127.0.0.1", "http://127.0.0.1:1"),
            ("fe80::1%eth0", "http://[fe80::1%25eth0]:1"),
        ):
            rebound = replace(config, listen_host=listen_host, listen_port=1)
            self.assertEqual(client.service_url(rebound), expected)


if __name__ == "__main__":
    unittest.main()


class _ProbeControl:
    def __init__(self) -> None:
        self.hosts: list[str] = []

    def request_probe(self, host: str) -> dict[str, object]:
        self.hosts.append(host)
        return {"status": "queued", "host": host}
