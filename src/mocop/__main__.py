from __future__ import annotations

import argparse
import json
import os
import shlex
import socket
import sys
from pathlib import Path

from . import client as api_client
from .brief import render_brief
from .cli_arguments import parse_arguments
from .config import MonitorConfig
from .config_loader import load_config, resolve_config_path
from .config_report import config_check_report, print_config_check_report
from .config_values import ConfigError
from .doctor import run_doctor
from .lifecycle import (
    LifecycleError,
    UserServiceManager,
    access_token_path,
    initialize_config,
    read_access_token,
    user_config_path,
    user_unit_path,
)
from .migration import migrate_config
from .monitor_command import run_monitor


def _emit_json(payload: dict[str, object]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cli_failure(
    message: str,
    *,
    as_json: bool,
    code: str,
    prefix: str,
) -> int:
    if as_json:
        _emit_json({"ok": False, "code": code, "error": message})
    else:
        print(f"{prefix}: {message}", file=sys.stderr)
    return 2


def _load_validated_config(
    config_argument: Path | None, *, as_json: bool
) -> tuple[Path, MonitorConfig] | None:
    """Load a read-only command's configuration; ``None`` once a rejection is reported."""
    try:
        config_path = resolve_config_path(config_argument)
        return config_path, load_config(config_path)
    except ConfigError as exc:
        _cli_failure(
            str(exc), as_json=as_json, code=exc.code, prefix="Configuration error"
        )
        return None


def _run_doctor(args: argparse.Namespace) -> int:
    loaded = _load_validated_config(args.config, as_json=args.json)
    if loaded is None:
        return 2
    _config_path, config = loaded
    return run_doctor(
        config,
        host_filter=tuple(args.hosts),
        probe_connection=not args.no_connect,
        profile=args.profile,
        collect=args.probe,
        as_json=args.json,
    )


def _request_body(data: str | None) -> bytes | None:
    """Resolve ``--data``: inline JSON, ``@FILE``, or ``@-`` for stdin."""
    if data is None:
        return None
    if data == "@-":
        return sys.stdin.buffer.read()
    if data.startswith("@"):
        try:
            return Path(data[1:]).read_bytes()
        except OSError as exc:
            raise api_client.ApiClientError(
                f"cannot read the request body from {data[1:]}: {exc}",
                "INVALID_TARGET",
            ) from exc
    return data.encode("utf-8")


def _run_api(args: argparse.Namespace) -> int:
    """Forward one request to the running service; the body is the whole output."""
    try:
        response = api_client.request(
            args.path,
            config_path=args.config,
            token_file=args.token_file,
            timeout=args.timeout,
            data=_request_body(args.data),
        )
        api_client.write_response(response, sys.stdout.buffer)
    except api_client.ApiClientError as exc:
        # Also reached when a followed event stream falls silent: the frames
        # already written are complete, and the envelope follows them.
        _emit_json({"error": str(exc), "code": exc.code})
        return exc.exit_code
    except KeyboardInterrupt:
        # Ctrl-C on an event stream is the normal way to stop following it.
        return 0
    except BrokenPipeError:
        # `mocop api ... | head` closed the pipe; hand stdout to /dev/null so
        # the interpreter's final flush cannot raise the same error again.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    return 0 if 200 <= response.status < 300 else 1


def _run_brief(args: argparse.Namespace) -> int:
    """Render the situation brief the running service composes."""
    try:
        response = api_client.request(
            f"/api/brief?hours={args.hours}",
            config_path=args.config,
            token_file=args.token_file,
            timeout=args.timeout,
        )
    except api_client.ApiClientError as exc:
        _emit_json({"error": str(exc), "code": exc.code})
        return exc.exit_code
    succeeded = 200 <= response.status < 300
    if args.json or not succeeded:
        # The service's own body: the brief as JSON, or its error envelope.
        api_client.write_response(response, sys.stdout.buffer)
        return 0 if succeeded else 1
    sys.stdout.write(render_brief(json.loads(response.body)))
    return 0


def _run_config_check(args: argparse.Namespace) -> int:
    """Parse and validate only: no web server, no SSH connections."""
    loaded = _load_validated_config(args.config, as_json=args.json)
    if loaded is None:
        return 2
    report = config_check_report(*loaded)
    if args.json:
        _emit_json({"ok": True, **report})
    else:
        print_config_check_report(report)
    return 0


def _install_service(config_path: Path, *, as_json: bool) -> int:
    manager = UserServiceManager(
        config_path=config_path,
        unit_path=user_unit_path(),
        python_executable=Path(sys.executable),
    )
    config = manager.install()
    try:
        active = manager.wait_until_active()
        token = (
            read_access_token(manager.access_token_path)
            if active and config.authentication == "bearer"
            else ""
        )
        healthy = (
            manager.wait_until_healthy(
                config.listen_host,
                config.listen_port,
                authentication=config.authentication,
            )
            if active
            else False
        )
    except BaseException as verification_error:
        try:
            manager.rollback_install()
        except LifecycleError as rollback_error:
            raise LifecycleError(
                "service verification failed and rollback is incomplete: "
                f"{rollback_error}"
            ) from verification_error
        raise
    if not active or not healthy:
        manager.rollback_install()
        if as_json:
            _emit_json(
                {
                    "ok": False,
                    "code": "SERVICE_UNHEALTHY",
                    "error": (
                        "Service did not become healthy; the previous unit was restored"
                    ),
                    "configPath": str(config_path),
                }
            )
        else:
            print("Service did not become healthy; the previous unit was restored")
            print("Inspect it with: systemctl --user status mocop")
            print("Logs: journalctl --user -u mocop -f")
        return 1
    manager.commit_install()
    dashboard_url = api_client.service_url(config) + "/"
    if token:
        dashboard_url += f"#access_token={token}"
    if as_json:
        _emit_json(
            {
                "ok": True,
                "unitPath": str(manager.unit_path),
                "dashboardUrl": dashboard_url,
                "configPath": str(config_path),
            }
        )
        return 0
    print(f"Installed and started {manager.unit_path}")
    print(f"Dashboard: {dashboard_url}")
    print("Logs: journalctl --user -u mocop -f")
    return 0


def _run_lifecycle(args: argparse.Namespace) -> int:
    as_json = args.json
    if args.command == "migrate":
        target = args.config or user_config_path()
        result = migrate_config(
            args.from_config,
            target,
            current_hostname=socket.gethostname(),
            local_host=args.local_host,
            drop_local_host=args.drop_local_host,
            display_name=args.display_name,
            ssh_config=args.ssh_config,
            auto_discover=args.auto_discover,
        )
        target_argument = shlex.quote(str(result.target))
        next_steps = (
            f"mocop config check --config {target_argument}",
            f"mocop doctor --no-connect --config {target_argument}",
            f"mocop service install --config {target_argument}",
        )
        if as_json:
            _emit_json(
                {
                    "ok": True,
                    "target": str(result.target),
                    "source": str(result.source),
                    "oldLocalHost": result.old_local_host,
                    "newLocalHost": result.new_local_host,
                    "autoDiscover": result.auto_discover,
                    "droppedFields": list(result.dropped_fields),
                    "next": list(next_steps),
                }
            )
            return 0
        print(f"Migrated configuration: {result.target}")
        print(f"Source preserved: {result.source}")
        if result.old_local_host or result.new_local_host:
            print(
                f"Local host: {result.old_local_host or 'none'} -> "
                f"{result.new_local_host or 'none'}"
            )
        print(
            "Automatic host discovery: "
            f"{'enabled' if result.auto_discover else 'disabled'}"
        )
        if result.dropped_fields:
            print(f"Dropped old-machine metadata: {', '.join(result.dropped_fields)}")
        print("No capability, secrets, service unit, or history was copied.")
        print(f"Next: {next_steps[0]}")
        print(f"Then: {next_steps[1]}")
        print(f"Then: {next_steps[2]}")
        return 0

    if args.command == "init":
        path = args.config or user_config_path()
        created = initialize_config(path, args.hosts)
        init_steps = ("mocop doctor", "mocop service install")
        if as_json:
            _emit_json(
                {
                    "ok": True,
                    "configPath": str(created),
                    "hostsAdded": len(args.hosts),
                    "next": list(init_steps),
                }
            )
            return 0
        print(f"Created configuration: {created}")
        if not args.hosts:
            print("Add SSH host aliases to the hosts list before starting mocop.")
        print("Next: mocop doctor (verifies SSH reachability)")
        print("Then: mocop service install")
        return 0

    if args.command == "deploy":
        target = args.config or user_config_path()
        sibling_paths = (
            access_token_path(target),
            access_token_path(target).with_name("environment"),
        )
        existing_siblings = [
            path.name for path in sibling_paths if os.path.lexists(path)
        ]
        if existing_siblings:
            raise LifecycleError(
                "fresh deployment found existing installation state "
                f"({', '.join(existing_siblings)}); use a clean target directory "
                "or run service install for an existing setup"
            )
        local_host = None
        if not args.no_local:
            local_host = args.local_host or socket.gethostname()
        created = initialize_config(
            target,
            args.hosts,
            local_host=local_host,
            display_name=args.display_name,
            ssh_config=args.ssh_config,
            auto_discover=args.auto_discover,
        )
        if not as_json:
            print(f"Fresh deployment configuration: {created}")
        install_code = _install_service(created, as_json=as_json)
        if install_code != 0 and not as_json:
            print(f"Configuration retained for diagnosis: {created}")
        return install_code

    config_path = args.config or user_config_path()
    if args.action == "install":
        return _install_service(config_path, as_json=as_json)
    manager = UserServiceManager(
        config_path=config_path,
        unit_path=user_unit_path(),
        python_executable=Path(sys.executable),
    )
    if args.action == "status":
        if as_json:
            report = manager.inspect()
            _emit_json({"ok": True, **report})
            return 0 if report["active"] else 1
        return manager.status()
    manager.uninstall()
    if as_json:
        _emit_json({"ok": True, "unitPath": str(manager.unit_path)})
        return 0
    print(f"Stopped and removed {manager.unit_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    if args.command is not None and (args.once or args.strict):
        print(
            "--once and --strict apply only to the default monitor command",
            file=sys.stderr,
        )
        return 2
    if args.strict and not args.once:
        print("--strict requires --once", file=sys.stderr)
        return 2
    if args.command is None:
        return run_monitor(args)
    if args.command == "api":
        return _run_api(args)
    if args.command == "brief":
        return _run_brief(args)
    if args.command == "config":
        return _run_config_check(args)
    if args.command == "doctor":
        return _run_doctor(args)
    try:
        return _run_lifecycle(args)
    except LifecycleError as exc:
        return _cli_failure(
            str(exc), as_json=args.json, code=exc.code, prefix="Setup error"
        )


if __name__ == "__main__":
    raise SystemExit(main())
