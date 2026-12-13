"""Local HTTP client behind ``mocop api``.

An agent on the monitor's own host should not have to discover the listen
address, locate the private capability file, or spell the Bearer header to
ask the running service a question — or to act on the answer. This module
does exactly that plumbing: GET for the public and authenticated routes, and
POST with an explicit JSON body for the writer routes, presenting the
listener's own origin the way the dashboard does. Reader routes stay reserved
for the dashboard, because their marker on a read switches the service to the
attended collection cadence. Possession of the capability file is the whole
authority here: the same principal can already edit the configuration, so the
write path adds no trust the host did not have.

With explicit ``authentication: "none"``, requests omit the capability;
deployment reachability then admits callers under the same route schemas.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from http.client import HTTPResponse
from pathlib import Path
from typing import BinaryIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from . import __version__
from .api_manifest import API_ROUTES, EVENT_STREAM_RESPONSE_TYPE, RESPONSE_TYPES
from .config import MonitorConfig
from .config_loader import load_config, resolve_config_path
from .config_values import ConfigError
from .hostnames import local_base_url
from .lifecycle import LifecycleError, access_token_path, read_access_token

# The listener is local: proxy variables meant for outbound traffic would
# otherwise carry the Bearer header to the proxy.
_OPENER = build_opener(ProxyHandler({}))
# Four missed 15 s heartbeats before a followed event stream is declared dead.
_STREAM_SILENCE_SECONDS = 60.0
# No path is routed for both methods, so one tier per path is exact.
_ROUTE_ACCESS = {path: access for _method, path, access in API_ROUTES}
_PUBLIC = "public"
_READER = "reader"
_WRITER = "writer"


class ApiClientError(Exception):
    """A request that could not be made; ``exit_code`` follows the CLI table."""

    def __init__(self, message: str, code: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


@dataclass(frozen=True, slots=True)
class ApiResponse:
    """One answer: ``body`` for a complete response, ``lines`` for a stream."""

    status: int
    content_type: str
    body: bytes = b""
    lines: Iterator[bytes] | None = None


def service_url(config: MonitorConfig) -> str:
    """The loopback-reachable base URL of the configured listener."""
    return local_base_url(config.listen_host, config.listen_port)


def route_access(path: str) -> str | None:
    """The manifest access tier of a route, or ``None`` when unrouted."""
    return _ROUTE_ACCESS.get(path)


def request(
    target: str,
    *,
    config_path: Path | str | None,
    token_file: Path | None = None,
    timeout: float = 10.0,
    data: bytes | None = None,
) -> ApiResponse:
    """GET ``target`` (an absolute API path with optional query), or POST
    ``data`` to it when the route is a writer route.

    Raises :class:`ApiClientError` for anything that never reached the
    server; HTTP error statuses come back as a normal :class:`ApiResponse`
    so the caller can print the server's own JSON error envelope.
    """
    try:
        parsed = urlsplit(target)
    except ValueError:
        parsed = None
    if (
        parsed is None
        or parsed.scheme
        or parsed.netloc
        or parsed.fragment
        or not target.startswith("/")
        # The request line carries the target verbatim, so http.client
        # refuses spaces, control characters, and non-ASCII text mid-send.
        or not all("!" <= character <= "~" for character in target)
    ):
        raise ApiClientError(
            "target must be an absolute API path such as /api/snapshot, with "
            "spaces and non-ASCII characters percent-encoded",
            "INVALID_TARGET",
        )
    access = route_access(parsed.path)
    if access == _READER:
        raise ApiClientError(
            f"{parsed.path} is a dashboard-only route: its marker on a read "
            "switches the service to the attended collection cadence; open the "
            "dashboard instead",
            "DASHBOARD_ONLY",
        )
    if access == _WRITER and data is None:
        raise ApiClientError(
            f"{parsed.path} is a write route: pass --data with the JSON body "
            "the manifest describes ('{}' for routes whose body is empty)",
            "BODY_REQUIRED",
        )
    if access != _WRITER and data is not None:
        raise ApiClientError(
            f"{parsed.path} accepts GET only; --data applies to writer routes",
            "METHOD_NOT_ALLOWED",
        )
    try:
        resolved = resolve_config_path(config_path)
        config = load_config(resolved)
    except ConfigError as exc:
        raise ApiClientError(str(exc), exc.code) from exc
    headers = {"User-Agent": f"mocop-cli/{__version__}"}
    if access != _PUBLIC and config.authentication == "bearer":
        try:
            token = read_access_token(token_file or access_token_path(resolved))
        except LifecycleError as exc:
            raise ApiClientError(
                f"{exc}; a managed service keeps the capability beside its "
                "configuration, a foreground run prints it once (save it and "
                "pass --token-file)",
                "TOKEN_UNAVAILABLE",
            ) from exc
        headers["Authorization"] = f"Bearer {token}"
    base = service_url(config)
    url = f"{base}{target}"
    if data is not None:
        # The writer tier is the dashboard's: a JSON body, the same-origin
        # marker the browser attaches, and an Origin naming the listener
        # itself. Nothing else in this process ever sends the marker, so the
        # attended cadence is untouched.
        headers["Content-Type"] = "application/json"
        headers["Origin"] = base
        headers["X-Monitor-Request"] = "dashboard"
    streaming = RESPONSE_TYPES.get(parsed.path) == EVENT_STREAM_RESPONSE_TYPE
    if streaming:
        # The socket timeout bounds each read; a quiet stream still carries a
        # heartbeat every 15 s, so silence beyond this means the service is gone.
        timeout = max(timeout, _STREAM_SILENCE_SECONDS)
    try:
        response = _OPENER.open(
            Request(
                url,
                data=data,
                headers=headers,
                method="POST" if data is not None else "GET",
            ),
            timeout=timeout,
        )
    except HTTPError as error:
        with error:
            return ApiResponse(
                error.code, error.headers.get("Content-Type", ""), error.read()
            )
    except (URLError, OSError) as exc:
        raise ApiClientError(
            f"{url} is not answering ({exc.reason if isinstance(exc, URLError) else exc}); "
            "check `mocop service status`",
            "CONNECTION_FAILED",
            exit_code=1,
        ) from exc
    content_type = response.headers.get("Content-Type", "")
    if content_type.startswith(EVENT_STREAM_RESPONSE_TYPE):
        return ApiResponse(response.status, content_type, lines=_stream_lines(response))
    with response:
        return ApiResponse(response.status, content_type, response.read())


def _stream_lines(response: HTTPResponse) -> Iterator[bytes]:
    with response:
        try:
            yield from response
        except OSError as exc:
            raise ApiClientError(
                f"the event stream went silent ({exc}); check `mocop service status`",
                "CONNECTION_FAILED",
                exit_code=1,
            ) from exc


def write_response(response: ApiResponse, stream: BinaryIO) -> None:
    """Copy the body to ``stream``; event streams are forwarded line by line."""
    if response.lines is not None:
        for line in response.lines:
            stream.write(line)
            stream.flush()
        return
    stream.write(response.body)
    if response.body and not response.body.endswith(b"\n"):
        stream.write(b"\n")
    stream.flush()
