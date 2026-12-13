"""The default ``mocop`` command: wire the monitor together and serve it.

Loads the configuration and capability, opens history and webhooks, then runs
the collector thread beside the HTTP server until a signal, a dashboard
restart, or a collector failure ends both. ``--once`` prints one snapshot
instead of serving.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import sys
import threading
from pathlib import Path

from . import client as api_client
from .config import MonitorConfig
from .config_loader import load_config, load_private_config, resolve_config_path
from .config_values import ConfigError
from .discovery import OpenSshConfigHostSource
from .inventory import ConfigInventory
from .lifecycle import LifecycleError, read_access_token
from .notifications import (
    DisabledNotificationSink,
    IncidentNotificationSink,
    NotificationError,
    create_notification_sink,
)
from .persistence import create_persistence
from .persistence_api import (
    DisabledPersistence,
    PersistenceError,
    TelemetryPersistence,
)
from .persistence_restore import LoadedTelemetry
from .probe import OpenSshLinuxResourceProbe
from .service import MonitorService, StateStore
from .updates import UpdateManager
from .web import MonitorHttpServer


class _StartupError(Exception):
    """The monitor cannot start; the text goes to stderr as it stands."""


def run_monitor(args: argparse.Namespace) -> int:
    """Run the monitor; return the process exit code."""
    try:
        config_path, config = _load_monitor_config(args)
        access_token = _monitor_access_token(args, config)
        persistence, restored, notifications = _open_adapters(args, config)
    except _StartupError as exc:
        print(exc, file=sys.stderr)
        return 2
    state = StateStore(
        config.poll_interval_seconds,
        config.thresholds,
        history_points=config.history_points,
        incident_history_points=config.incident_history_points,
        collection_stale_cycles=config.collection_stale_cycles,
        expected_gpu_counts=config.expected_gpu_counts,
        incidents=config.incidents,
        incident_actions=config.incident_actions,
        host_incident_overrides=config.host_incident_overrides,
        group_incident_overrides=config.group_incident_overrides,
        maintenance_windows=config.maintenance_windows,
        host_groups=config.host_groups,
        host_display_names=config.host_display_names(),
        persistence=persistence,
        restored=restored,
        topology=config.topology,
        notifications=notifications,
    )
    host_source = OpenSshConfigHostSource()
    monitor = MonitorService(
        config=config,
        host_source=host_source,
        probe=OpenSshLinuxResourceProbe(),
        state=state,
    )
    if args.once:
        return _print_one_snapshot(monitor, state, strict=args.strict)

    stop_event = threading.Event()
    restart_event = threading.Event()
    request_restart = restart_event.set if args.managed_service else None
    updates = UpdateManager(config.updates, restart=request_restart)
    try:
        server = MonitorHttpServer(
            (config.listen_host, config.listen_port),
            state,
            ConfigInventory(config_path, host_source, monitor.update_config),
            request_restart,
            monitor,
            trusted_hosts=config.trusted_web_hosts,
            access_token=access_token,
            authentication=config.authentication,
            updates=updates,
        )
    except (OSError, ValueError, UnicodeError) as exc:
        print(
            f"Cannot listen on {config.listen_host}:{config.listen_port}: {exc}",
            file=sys.stderr,
        )
        persistence.close()
        notifications.close()
        return 1
    dashboard_url = api_client.service_url(config) + "/"
    if not args.managed_service and access_token:
        dashboard_url += f"#access_token={access_token}"
    try:
        healthy = _serve(
            monitor,
            server,
            updates,
            stop_event,
            restart_event,
            banner=f"Configuration: {config_path}\nMocop: {dashboard_url}",
        )
    finally:
        persistence.close()
        notifications.close()
    if restart_event.is_set():
        return 75  # EX_TEMPFAIL: systemd Restart=on-failure starts the new process.
    return 0 if healthy else 1


def _load_monitor_config(args: argparse.Namespace) -> tuple[Path, MonitorConfig]:
    """The configuration to run; a managed service accepts only a private one."""
    if args.managed_service and args.config is None:
        raise _StartupError(
            "Configuration error: --managed-service requires --config and "
            "--access-token-file; re-run `mocop service install`"
        )
    try:
        if args.managed_service:
            config_path = Path(os.path.abspath(args.config.expanduser()))
            return config_path, load_private_config(config_path)
        config_path = resolve_config_path(args.config)
        return config_path, load_config(config_path)
    except (ConfigError, RuntimeError, UnicodeError, OSError) as exc:
        raise _StartupError(f"Configuration error: {exc}") from exc


def _monitor_access_token(args: argparse.Namespace, config: MonitorConfig) -> str:
    """The Bearer capability this process serves with; empty without one."""
    if config.authentication == "none":
        if not args.once:
            print(
                "Authentication disabled: all reachable clients have operator access.",
                file=sys.stderr,
            )
        return ""
    if args.access_token_file is not None:
        try:
            return read_access_token(args.access_token_file)
        except LifecycleError as exc:
            raise _StartupError(f"Configuration error: {exc}") from exc
    if args.managed_service:
        raise _StartupError(
            "Configuration error: --managed-service requires --access-token-file; "
            "re-run `mocop service install`"
        )
    # Foreground servers receive an ephemeral per-process capability. It is
    # printed only in the operator's terminal and is never persisted.
    return "" if args.once else secrets.token_urlsafe(32)


def _open_adapters(
    args: argparse.Namespace, config: MonitorConfig
) -> tuple[TelemetryPersistence, LoadedTelemetry, IncidentNotificationSink]:
    """Open history and webhooks; ``--once`` touches neither."""
    persistence: TelemetryPersistence = DisabledPersistence()
    points = (config.history_points, config.incident_history_points)
    if args.once:
        return persistence, persistence.load(*points), DisabledNotificationSink()
    try:
        persistence = create_persistence(
            config.persistence, busy_pct=config.thresholds.gpu_busy_pct
        )
        restored = persistence.load(*points)
        notifications = create_notification_sink(
            config.webhooks,
            known_conditions=(
                (item.host, item.condition.key) for item in restored.open_incidents
            ),
        )
    except PersistenceError as exc:
        persistence.close()
        raise _StartupError(f"Persistence error: {exc}") from exc
    except NotificationError as exc:
        persistence.close()
        raise _StartupError(f"Notification error: {exc}") from exc
    return persistence, restored, notifications


def _print_one_snapshot(
    monitor: MonitorService, state: StateStore, *, strict: bool
) -> int:
    monitor.poll_once()
    snapshot = state.snapshot()
    print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    if not strict:
        return 0
    servers = snapshot["servers"]
    offline = sorted(
        str(server["host"]) for server in servers if server["status"] != "online"
    )
    if servers and not offline:
        return 0
    detail = ", ".join(offline) or "no configured hosts"
    print(f"strict: not fully online: {detail}", file=sys.stderr)
    return 1


def _serve(
    monitor: MonitorService,
    server: MonitorHttpServer,
    updates: UpdateManager,
    stop_event: threading.Event,
    restart_event: threading.Event,
    *,
    banner: str,
) -> bool:
    """Serve until stopped, then shut down in dependency order.

    Returns whether the collector ran until asked to stop and stopped in time.
    """

    def stop(_signum: int, _frame: object) -> None:
        stop_event.set()

    server.timeout = 0.5
    collector = threading.Thread(
        target=monitor.run, args=(stop_event,), name="mocop-collector", daemon=True
    )
    previous_handlers = {
        number: signal.signal(number, stop)
        for number in (signal.SIGINT, signal.SIGTERM)
    }
    healthy = True
    try:
        collector.start()
        updates.start()
        print(banner)
        while not stop_event.is_set() and not restart_event.is_set():
            server.handle_request()
            if (
                not collector.is_alive()
                and not stop_event.is_set()
                and not restart_event.is_set()
            ):
                print("Collector scheduler stopped unexpectedly", file=sys.stderr)
                healthy = False
                break
    finally:
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
        stop_event.set()
        updates.stop()
        monitor.stop()
        server.server_close()
        collector.join(timeout=monitor.shutdown_timeout_seconds())
        if collector.is_alive():
            print(
                "Collector thread did not stop within the shutdown budget; "
                "flushing persistence and notifications regardless",
                file=sys.stderr,
            )
            healthy = False
    return healthy
