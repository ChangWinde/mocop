from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .config import MonitorConfig, is_safe_alias
from .config_loader import (
    load_private_config_document,
    parse_config,
    unused_group_overrides,
)
from .config_values import ConfigError
from .lifecycle import LifecycleError
from .models import JsonObject
from .privatefiles import write_private_file


@dataclass(frozen=True, slots=True)
class MigrationResult:
    source: Path
    target: Path
    old_local_host: str | None
    new_local_host: str | None
    auto_discover: bool
    dropped_fields: tuple[str, ...]


def _absolute(path: Path) -> Path:
    try:
        return Path(os.path.abspath(path.expanduser()))
    except (RuntimeError, UnicodeError, OSError) as exc:
        raise LifecycleError("migration path is invalid") from exc


def _private_target_directory(path: Path) -> None:
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        metadata = path.lstat()
    except OSError as exc:
        raise LifecycleError("migration target directory cannot be prepared") from exc
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or path.is_symlink()
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o022
    ):
        raise LifecycleError(
            "migration target directory must be owner-controlled and not writable "
            "by others"
        )


def _source_data(path: Path) -> tuple[JsonObject, MonitorConfig]:
    try:
        raw, config = load_private_config_document(path)
    except (ConfigError, OSError, UnicodeError) as exc:
        raise LifecycleError(
            "source configuration must be a private valid config file"
        ) from exc
    return raw, config


def _drop_alias(container: object, label: str, alias: str, dropped: list[str]) -> None:
    """Remove one alias from a per-host mapping and note that it was there."""
    if isinstance(container, dict) and alias in container:
        del container[alias]
        dropped.append(f"{label}.{alias}")


def _replace_topology_alias(
    topology: dict[str, object], old_alias: str, new_alias: str
) -> None:
    if topology.get("root") == old_alias:
        topology["root"] = new_alias
    links = topology.get("links")
    if not isinstance(links, list):
        return
    for link in links:
        if not isinstance(link, dict):
            continue
        if link.get("source") == old_alias:
            link["source"] = new_alias
        if link.get("target") == old_alias:
            link["target"] = new_alias


def _topology_contains(topology: object, alias: str) -> bool:
    if not isinstance(topology, dict):
        return False
    if topology.get("root") == alias:
        return True
    links = topology.get("links")
    return isinstance(links, list) and any(
        isinstance(link, dict)
        and (link.get("source") == alias or link.get("target") == alias)
        for link in links
    )


def _write_private_target(path: Path, data: dict[str, object]) -> None:
    if os.path.lexists(path):
        raise LifecycleError(f"migration target already exists: {path}")
    token_path = path.with_name("access-token")
    if os.path.lexists(token_path):
        raise LifecycleError(
            "migration target contains access-token; use a clean directory so the "
            "new installation receives a fresh capability"
        )
    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        parse_config(payload, path)
    except ConfigError as exc:
        raise LifecycleError(f"migrated configuration is invalid: {exc}") from exc
    try:
        write_private_file(path, payload, exclusive=True)
    except FileExistsError as exc:
        raise LifecycleError(f"migration target already exists: {path}") from exc
    except OSError as exc:
        raise LifecycleError("cannot write migrated configuration") from exc


def _new_local_host(
    old: str | None, current_hostname: str, requested: str | None, *, drop: bool
) -> str | None:
    """The migrated local target: requested, else this machine if one existed."""
    if drop:
        return None
    if requested is not None:
        alias = requested.strip()
    elif old is not None:
        alias = current_hostname.strip()
    else:
        return None
    if not is_safe_alias(alias):
        raise LifecycleError(f"invalid local host alias: {alias}")
    return alias


def _require_unused_alias(
    alias: str | None, source: MonitorConfig, topology: object
) -> None:
    """Refuse a new local alias that already names another target."""
    if alias is None:
        return
    renamed = alias != source.local_host
    if renamed and alias in source.hosts:
        raise LifecycleError(
            f"new local host alias already identifies another target: {alias}"
        )
    if alias in source.exclude_hosts:
        raise LifecycleError(f"new local host alias is excluded: {alias}")
    # Only a rename can fold two topology nodes into one and self-link. When
    # the source has no local_host there is no rename, so deploying onto a
    # machine that is already a topology node (a jump host, for example)
    # stays a valid migration.
    if (
        source.local_host is not None
        and renamed
        and _topology_contains(topology, alias)
    ):
        raise LifecycleError(
            f"new local host alias already appears in the configured topology: {alias}"
        )


def _rebind_local_metadata(
    data: dict[str, object], old: str, new: str | None, dropped: list[str]
) -> None:
    """Move the group and topology node to the new alias; drop the rest.

    GPU counts, overrides, maintenance, and incident actions describe the old
    machine, so they never follow the alias.
    """
    for field in ("expected_gpu_counts", "host_overrides", "maintenance_windows"):
        _drop_alias(data.get(field), field, old, dropped)
    incident_overrides = data.get("incident_overrides")
    if isinstance(incident_overrides, dict):
        _drop_alias(
            incident_overrides.get("hosts"), "incident_overrides.hosts", old, dropped
        )
    actions = data.get("incident_actions")
    if isinstance(actions, list):
        retained = [
            action
            for action in actions
            if not isinstance(action, dict) or action.get("host") != old
        ]
        if len(retained) != len(actions):
            data["incident_actions"] = retained
            dropped.append(f"incident_actions.{old}")
    topology = data.get("topology")
    if new is not None and isinstance(topology, dict):
        _replace_topology_alias(topology, old, new)
    elif _topology_contains(topology, old):
        del data["topology"]
        dropped.append("topology")
    groups = data.get("host_groups")
    if isinstance(groups, dict) and old in groups:
        group = groups.pop(old)
        if new is not None:
            groups.setdefault(new, group)
        else:
            dropped.append(f"host_groups.{old}")


def migrate_config(
    source: Path,
    target: Path,
    *,
    current_hostname: str,
    local_host: str | None = None,
    drop_local_host: bool = False,
    display_name: str | None = None,
    ssh_config: str = "~/.ssh/config",
    auto_discover: bool | None = None,
) -> MigrationResult:
    """Generate a current private config without mutating the source installation."""
    source_path = _absolute(source)
    target_path = _absolute(target)
    if drop_local_host and local_host is not None:
        raise LifecycleError(
            "--local-host and --drop-local-host are mutually exclusive"
        )
    if auto_discover is not None and not isinstance(auto_discover, bool):
        raise LifecycleError("auto-discover migration policy must be boolean")

    data, source_config = _source_data(source_path)
    old_local_host = source_config.local_host
    new_local_host = _new_local_host(
        old_local_host, current_hostname, local_host, drop=drop_local_host
    )
    if display_name is not None and new_local_host is None:
        raise LifecycleError("display name requires a migrated local host")
    _require_unused_alias(new_local_host, source_config, data.get("topology"))

    dropped: list[str] = []
    hosts = list(source_config.hosts)
    if old_local_host is not None:
        hosts = [
            alias
            for host in hosts
            if (alias := new_local_host if host == old_local_host else host) is not None
        ]
        _rebind_local_metadata(data, old_local_host, new_local_host, dropped)
    elif new_local_host is not None:
        hosts.append(new_local_host)

    discovery = source_config.ssh_discovery
    data |= {
        "hosts": list(dict.fromkeys(hosts)),
        "local_host": new_local_host,
        "ssh_config": ssh_config,
        "ssh_discovery": {
            "mode": "topology",
            "refresh_seconds": discovery.refresh_seconds,
            "resolve_timeout_seconds": discovery.resolve_timeout_seconds,
        },
    }
    if auto_discover is not None:
        data["auto_discover"] = auto_discover
    if display_name is not None:
        overrides = data.setdefault("host_overrides", {})
        if isinstance(overrides, dict):
            overrides[new_local_host] = {"display_name": display_name}
    for group in unused_group_overrides(data):
        # Its last member left with the old machine.
        del data["incident_overrides"]["groups"][group]
        dropped.append(f"incident_overrides.groups.{group}")

    _private_target_directory(target_path.parent)
    _write_private_target(target_path, data)
    return MigrationResult(
        source=source_path,
        target=target_path,
        old_local_host=old_local_host,
        new_local_host=new_local_host,
        auto_discover=bool(data["auto_discover"]),
        dropped_fields=tuple(dropped),
    )
