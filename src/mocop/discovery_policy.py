"""Parsing for the SSH inventory discovery policy."""

from __future__ import annotations

from dataclasses import dataclass

from .config_values import ConfigError, bounded_integer, bounded_number

_SSH_DISCOVERY_KEYS = {"mode", "refresh_seconds", "resolve_timeout_seconds"}
_SSH_DISCOVERY_MODES = frozenset({"aliases", "topology"})


@dataclass(frozen=True, slots=True)
class SshDiscoveryConfig:
    """Policy for turning effective OpenSSH routes into inventory metadata."""

    mode: str = "aliases"
    refresh_seconds: int = 300
    resolve_timeout_seconds: float = 3


def parse_ssh_discovery_config(raw: object) -> SshDiscoveryConfig:
    if not isinstance(raw, dict) or set(raw) - _SSH_DISCOVERY_KEYS:
        raise ConfigError(
            "ssh_discovery must contain only mode, refresh_seconds, and "
            "resolve_timeout_seconds"
        )
    mode = raw.get("mode", "aliases")
    if not isinstance(mode, str) or mode not in _SSH_DISCOVERY_MODES:
        raise ConfigError("ssh_discovery.mode must be aliases or topology")
    return SshDiscoveryConfig(
        mode=mode,
        refresh_seconds=bounded_integer(
            raw.get("refresh_seconds", 300), "ssh_discovery.refresh_seconds", 30, 3600
        ),
        resolve_timeout_seconds=bounded_number(
            raw.get("resolve_timeout_seconds", 3),
            "ssh_discovery.resolve_timeout_seconds",
            1,
            30,
        ),
    )
