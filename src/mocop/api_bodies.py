"""Types of the JSON bodies the write handlers receive.

``validate_body`` has checked a body against ``api_manifest.WRITE_SCHEMAS``
before its handler runs; these classes restate that schema for the type
checker, and ``tests/test_api_bodies.py`` keeps the two identical.
"""

from __future__ import annotations

from typing import Literal, TypedDict


class ProbeBody(TypedDict):
    host: str


class HostBody(TypedDict):
    action: Literal["add", "remove"]
    host: str


class HostGroupBody(TypedDict):
    host: str
    group: str


class MaintenanceBody(TypedDict):
    host: str
    durationSeconds: int
    reason: str


class IncidentActionBody(TypedDict):
    host: str
    conditionKey: str
    incidentStartedAt: str | None
    action: Literal["acknowledged", "silenced", "clear"]
    durationSeconds: int
    reason: str


class CollectorBody(TypedDict, total=False):
    pollIntervalSeconds: float
    probeTimeoutSeconds: float
    maxWorkers: int


class EmptyBody(TypedDict):
    """``{}``: the route takes no input."""
