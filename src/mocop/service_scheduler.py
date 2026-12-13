"""Independent host scheduling, background discovery and completed-result drain."""

from __future__ import annotations

import logging
import math
import sys
import threading
import time
import traceback
import zlib
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from heapq import nsmallest
from typing import TYPE_CHECKING

from .config import MonitorConfig
from .discovery import (
    CancellableHostSource,
    HostDiscoverySnapshot,
    HostSource,
    resolve_host_discovery,
)
from .models import ProbeResult
from .probe import (
    AttendedAwareResourceProbe,
    CancellableResourceProbe,
    InventoryAwareResourceProbe,
    ResourceProbe,
)

if TYPE_CHECKING:
    from .service import StateStore

_MAX_FAILURE_BACKOFF_SECONDS = 60.0
_MAX_PROBE_WORKERS = 64
_LOGGER = logging.getLogger("mocop.service")


def _log_unexpected_collector_exception(scope: str, exc: BaseException) -> None:
    """Log type and stack without echoing potentially secret exception text."""
    stack = "\n".join(
        f"{frame.filename}:{frame.lineno} in {frame.name}"
        for frame in traceback.extract_tb(exc.__traceback__)
    )
    _LOGGER.error(
        "Unexpected collector exception in %s (%s)\n%s",
        scope,
        type(exc).__name__,
        stack,
    )


@dataclass(frozen=True, slots=True)
class _ScheduledProbe:
    host: str
    started_at: float
    batch_id: int
    incarnation: int


@dataclass(slots=True)
class _ProbeBatch:
    started_at: float
    remaining: int


@dataclass(slots=True)
class _Loop:
    """What one ``run`` owns. Only its thread reads or writes these fields."""

    probes: ThreadPoolExecutor
    discoveries: ThreadPoolExecutor
    in_flight: dict[Future[ProbeResult], _ScheduledProbe] = field(default_factory=dict)
    batches: dict[int, _ProbeBatch] = field(default_factory=dict)
    # Start and interval of each host's last healthy probe, for repacing.
    healthy: dict[str, tuple[float, float]] = field(default_factory=dict)
    active_hosts: tuple[str, ...] = ()
    generation: int = -1
    refresh_at: float = 0.0
    discovery: Future[HostDiscoverySnapshot] | None = None
    discovery_generation: int = -1
    next_batch_id: int = 1
    last_completed_batch_id: int = 0

    def busy_hosts(self) -> set[str]:
        return {task.host for task in self.in_flight.values()}


class MonitorService:
    def __init__(
        self,
        config: MonitorConfig,
        host_source: HostSource,
        probe: ResourceProbe,
        state: StateStore,
    ) -> None:
        self._config = config
        self._config_lock = threading.Lock()
        self._config_update_lock = threading.Lock()
        self._config_generation = 0
        # None until a discovery succeeds: no host list is known yet, which
        # is not the same as an empty one.
        self._discovered_hosts: tuple[str, ...] | None = None
        self._host_source = host_source
        self._probe = probe
        self._state = state
        self._failure_counts: dict[str, int] = {}
        self._next_probe_at: dict[str, float] = {}
        self._backoff_policies: dict[str, tuple[float, float]] = {}
        self._scheduler_wakeup = threading.Event()
        self._probe_control_lock = threading.Lock()
        self._runtime_hosts: set[str] = set()
        self._runtime_in_flight: set[str] = set()
        self._manual_probe_requests: set[str] = set()
        self._last_manual_probe_at: dict[str, float] = {}

    def request_probe(self, host: str) -> dict[str, object]:
        """Queue one bounded host probe without changing the periodic schedule."""
        now = time.monotonic()
        config, _ = self._config_snapshot()
        cooldown = config.manual_probe_cooldown_seconds
        with self._probe_control_lock:
            if host not in self._runtime_hosts:
                return {"status": "unknown_host", "accepted": False, "host": host}
            if host in self._runtime_in_flight:
                return {"status": "in_progress", "accepted": False, "host": host}
            if host in self._manual_probe_requests:
                return {"status": "queued", "accepted": True, "host": host}
            elapsed = now - self._last_manual_probe_at.get(host, float("-inf"))
            if elapsed < cooldown:
                return {
                    "status": "rate_limited",
                    "accepted": False,
                    "host": host,
                    "retryAfterSeconds": round(cooldown - elapsed, 2),
                }
            self._manual_probe_requests.add(host)
            self._last_manual_probe_at[host] = now
        self._scheduler_wakeup.set()
        return {"status": "queued", "accepted": True, "host": host}

    @staticmethod
    def _backoff_delay(
        interval_seconds: float,
        failures: int,
        host: str,
        jitter_pct: float,
    ) -> float:
        multiplier = 2 ** min(failures - 1, 10)
        base_delay = min(
            _MAX_FAILURE_BACKOFF_SECONDS,
            interval_seconds * multiplier,
        )
        if jitter_pct <= 0:
            return base_delay
        jitter_unit = zlib.crc32(f"{host}\0{failures}".encode()) / 0xFFFFFFFF
        return base_delay * (1 - jitter_pct / 100 * jitter_unit)

    def update_config(self, config: MonitorConfig) -> None:
        """Atomically replace configuration used by future probes."""
        with self._config_update_lock:
            try:
                discovery: HostDiscoverySnapshot | None = resolve_host_discovery(
                    self._host_source, config
                )
            except (OSError, ValueError):
                discovery = None
            with self._config_lock:
                if discovery is not None:
                    known = discovery.hosts
                    host_groups, topology = discovery.host_groups, discovery.topology
                else:
                    known = self._discovered_hosts
                    host_groups, topology = config.host_groups, config.topology
                if known is not None:
                    self._discovered_hosts = tuple(
                        host for host in known if host not in config.exclude_hosts
                    )
                    with self._probe_control_lock:
                        self._runtime_hosts.intersection_update(self._discovered_hosts)
                        self._manual_probe_requests.intersection_update(
                            self._discovered_hosts
                        )
                self._state.reconfigure(
                    config, self._discovered_hosts, host_groups, topology
                )
                self._config = config
                self._config_generation += 1
            self._scheduler_wakeup.set()

    def _config_snapshot(self) -> tuple[MonitorConfig, int]:
        with self._config_lock:
            return self._config, self._config_generation

    def shutdown_timeout_seconds(self) -> float:
        """Return a bounded wait that covers every currently configured probe."""
        config, _ = self._config_snapshot()
        host_timeouts = (
            override.probe_timeout_seconds
            for _, override in config.host_overrides
            if override.probe_timeout_seconds is not None
        )
        return max((config.probe_timeout_seconds, *host_timeouts)) + 1

    def stop(self) -> None:
        """Wake the scheduler and cancel probe-owned child processes, when supported."""
        self._scheduler_wakeup.set()
        if isinstance(self._host_source, CancellableHostSource):
            self._host_source.cancel()
        if isinstance(self._probe, CancellableResourceProbe):
            self._probe.cancel()

    def _host_poll_interval(self, host: str, config: MonitorConfig) -> float:
        override = config.host_override(host)
        if override and override.poll_interval_seconds is not None:
            return override.poll_interval_seconds
        return self._state.poll_interval_seconds()

    def _rebase_failure_backoff(self, now: float, config: MonitorConfig) -> None:
        for host, failures in self._failure_counts.items():
            current_interval = self._host_poll_interval(host, config)
            current_policy = (current_interval, config.retry_jitter_pct)
            previous_deadline = self._next_probe_at.get(host)
            if previous_deadline is None:
                continue
            previous_policy = self._backoff_policies.get(host, current_policy)
            if current_policy == previous_policy:
                continue
            previous_delay = self._backoff_delay(
                previous_policy[0], failures, host, previous_policy[1]
            )
            failed_at = previous_deadline - previous_delay
            new_deadline = failed_at + self._backoff_delay(
                current_interval,
                failures,
                host,
                config.retry_jitter_pct,
            )
            self._next_probe_at[host] = new_deadline
            self._backoff_policies[host] = current_policy
            self._state.reschedule_retry(host, max(0.0, new_deadline - now))

    def poll_once(self) -> None:
        """Probe every due host and wait for the results, for ``--once``."""
        config, generation = self._config_snapshot()
        try:
            discovery = resolve_host_discovery(self._host_source, config)
            hosts = discovery.hosts
        except (OSError, ValueError) as exc:
            self._report_discovery_failure(exc)
            return
        with self._config_lock:
            if generation != self._config_generation:
                return
            hosts = tuple(host for host in hosts if host not in config.exclude_hosts)
            self._discovered_hosts = hosts
            if isinstance(self._probe, InventoryAwareResourceProbe):
                self._probe.retain_hosts(set(hosts))
            self._state.set_collector_error(None)
            self._state.install_discovery(
                hosts, discovery.host_groups, discovery.topology
            )
        self._prune_schedules(set(hosts))
        now = time.monotonic()
        self._rebase_failure_backoff(now, config)
        due_hosts = tuple(
            host for host in hosts if self._next_probe_at.get(host, 0) <= now
        )
        if not due_hosts:
            return

        with ThreadPoolExecutor(
            max_workers=min(config.max_workers, len(due_hosts)),
            thread_name_prefix="gpu-probe",
        ) as pool:
            with self._config_lock:
                if generation != self._config_generation:
                    return
                self._state.begin_poll(due_hosts)
                futures = {
                    pool.submit(self._probe.probe, host, config): (
                        host,
                        self._state.host_incarnation(host),
                    )
                    for host in due_hosts
                }
            for future in as_completed(futures):
                host, incarnation = futures[future]
                result = self._probe_result(host, future)
                if (
                    incarnation is None
                    or self._state.host_incarnation(host) != incarnation
                ):
                    continue
                online = result.status == "online"
                retry_after_seconds = self._record_outcome(
                    host,
                    result,
                    config,
                    started_at=now,
                    completed_at=now if online else time.monotonic(),
                )
                override = config.host_override(host)
                if online and (
                    override is None or override.poll_interval_seconds is None
                ):
                    # The caller sets the fleet cadence: a healthy host is due
                    # in its next call unless an override paces it.
                    self._next_probe_at.pop(host, None)
                self._state.apply(
                    result,
                    retry_after_seconds=retry_after_seconds,
                    expected_incarnation=incarnation,
                )

    def _report_discovery_failure(self, exc: Exception) -> None:
        print(f"Host discovery failed: {exc}", file=sys.stderr)
        self._state.set_collector_error(
            "SSH host discovery failed; check the monitor configuration"
        )

    def _probe_result(self, host: str, future: Future[ProbeResult]) -> ProbeResult:
        """A finished probe's result, or a generic error for an internal fault."""
        try:
            return future.result()
        except Exception as exc:
            _log_unexpected_collector_exception(host, exc)
            self._state.set_collector_error(
                "Resource collector encountered an internal probe failure; "
                "inspect service logs"
            )
            return self._state.unexpected_probe_result(host)

    def _record_outcome(
        self,
        host: str,
        result: ProbeResult,
        config: MonitorConfig,
        *,
        started_at: float,
        completed_at: float,
    ) -> float | None:
        """Schedule the host's next probe; return the delay after a failure."""
        interval = self._host_poll_interval(host, config)
        if result.status == "online":
            self._failure_counts.pop(host, None)
            self._backoff_policies.pop(host, None)
            self._next_probe_at[host] = max(started_at + interval, completed_at)
            return None
        failures = self._failure_counts.get(host, 0) + 1
        delay = self._backoff_delay(interval, failures, host, config.retry_jitter_pct)
        self._failure_counts[host] = failures
        self._backoff_policies[host] = (interval, config.retry_jitter_pct)
        self._next_probe_at[host] = completed_at + delay
        return delay

    def run(self, stop_event: threading.Event) -> None:
        """Run independently paced host probes on one bounded worker pool."""
        loop = _Loop(
            probes=ThreadPoolExecutor(
                max_workers=_MAX_PROBE_WORKERS, thread_name_prefix="gpu-probe"
            ),
            discoveries=ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="gpu-discovery"
            ),
        )
        try:
            while not stop_event.is_set():
                self._scheduler_wakeup.clear()
                wait_seconds = self._run_cycle(loop, stop_event)
                # None: the configuration changed mid-cycle, start over at once.
                # A stop() racing with the clear() above may have had its wakeup
                # consumed; recheck before committing to a long wait.
                if wait_seconds is None or stop_event.is_set():
                    continue
                self._scheduler_wakeup.wait(
                    None if math.isinf(wait_seconds) else wait_seconds
                )
        except Exception as exc:
            _log_unexpected_collector_exception("scheduler", exc)
            print("Unexpected collector scheduler failure", file=sys.stderr)
            self._state.set_collector_error(
                "Resource collector failed unexpectedly; restart required"
            )
        finally:
            try:
                self._drain_completed(loop)
            finally:
                loop.discoveries.shutdown(wait=False, cancel_futures=True)
                loop.probes.shutdown(wait=False, cancel_futures=True)
            with self._probe_control_lock:
                self._runtime_hosts.clear()
                self._runtime_in_flight.clear()
                self._manual_probe_requests.clear()

    def _run_cycle(self, loop: _Loop, stop_event: threading.Event) -> float | None:
        """Discover, collect results, and submit due probes once.

        Returns the seconds until something is due (infinite when only a
        wakeup can bring work), or ``None`` when a configuration replaced
        meanwhile makes this cycle's snapshot obsolete.
        """
        now = time.monotonic()
        config, generation = self._config_snapshot()
        if isinstance(self._probe, AttendedAwareResourceProbe):
            self._probe.set_attended(self._state.dashboard_attended())
        if generation != loop.generation:
            loop.refresh_at = 0.0
            loop.generation = generation
        discovery = self._next_discovery(loop, config, now)
        with self._config_lock:
            if generation != self._config_generation:
                return None
            self._install_inventory(loop, config, discovery)
        self._rebase_failure_backoff(now, config)
        self._repace(loop, config)
        self._drain_completed(loop)
        # A hot config replacement may have landed since the snapshot. Submit
        # nothing then: its wakeup re-snapshots the config, and the inventory
        # step rebuilds the active host set before probing.
        with self._config_lock:
            if stop_event.is_set() or generation != self._config_generation:
                return None
            self._submit_due(loop, config, now)
        return self._seconds_until_due(loop, config)

    def _next_discovery(
        self, loop: _Loop, config: MonitorConfig, now: float
    ) -> HostDiscoverySnapshot | None:
        """Return a discovery that finished for this generation, if any.

        Topology discovery runs ``ssh -G`` per alias, so it goes to its own
        worker and is picked up by a later cycle; reading aliases is immediate.
        """
        discovery = None
        if loop.discovery is not None and loop.discovery.done():
            finished, loop.discovery = loop.discovery, None
            if loop.discovery_generation == loop.generation:
                discovery = self._resolve_discovery(loop, finished.result, now)
        if loop.discovery is None and now >= loop.refresh_at:
            if config.ssh_discovery.mode == "topology":
                loop.discovery_generation = loop.generation
                loop.discovery = loop.discoveries.submit(
                    resolve_host_discovery, self._host_source, config
                )
                loop.discovery.add_done_callback(self._wake_scheduler)
            else:
                discovery = self._resolve_discovery(
                    loop, lambda: resolve_host_discovery(self._host_source, config), now
                )
        return discovery

    def _resolve_discovery(
        self, loop: _Loop, resolve: Callable[[], HostDiscoverySnapshot], now: float
    ) -> HostDiscoverySnapshot | None:
        try:
            discovery = resolve()
        except (OSError, ValueError) as exc:
            self._report_discovery_failure(exc)
            loop.refresh_at = now + min(self._state.poll_interval_seconds(), 5.0)
            return None
        loop.refresh_at = now + self._state.poll_interval_seconds()
        return discovery

    def _install_inventory(
        self,
        loop: _Loop,
        config: MonitorConfig,
        discovery: HostDiscoverySnapshot | None,
    ) -> None:
        """Adopt the current host list; the caller holds the config lock."""
        if discovery is not None:
            self._discovered_hosts = tuple(
                host for host in discovery.hosts if host not in config.exclude_hosts
            )
            self._state.set_collector_error(None)
            self._state.install_discovery(
                self._discovered_hosts, discovery.host_groups, discovery.topology
            )
        previous_hosts = set(loop.active_hosts)
        loop.active_hosts = self._discovered_hosts or ()
        active_hosts = set(loop.active_hosts)
        with self._probe_control_lock:
            self._runtime_hosts = set(active_hosts)
            self._manual_probe_requests.intersection_update(active_hosts)
        if active_hosts == previous_hosts:
            return
        if isinstance(self._probe, InventoryAwareResourceProbe):
            self._probe.retain_hosts(active_hosts)
        self._prune_schedules(active_hosts)
        loop.healthy = {
            host: pace for host, pace in loop.healthy.items() if host in active_hosts
        }

    def _repace(self, loop: _Loop, config: MonitorConfig) -> None:
        """Make manual requests due now and follow changed poll intervals."""
        with self._probe_control_lock:
            for host in self._manual_probe_requests - self._runtime_in_flight:
                if host in loop.active_hosts:
                    self._next_probe_at[host] = 0.0
        busy = loop.busy_hosts()
        for host, (started_at, paced_interval) in loop.healthy.items():
            if host in self._failure_counts or host in busy:
                continue
            interval = self._host_poll_interval(host, config)
            if paced_interval != interval:
                self._next_probe_at[host] = started_at + interval
                loop.healthy[host] = (started_at, interval)

    def _drain_completed(self, loop: _Loop) -> None:
        for future in tuple(item for item in loop.in_flight if item.done()):
            task = loop.in_flight.pop(future)
            with self._probe_control_lock:
                self._runtime_in_flight.discard(task.host)
            completed_at = time.monotonic()
            result = self._probe_result(task.host, future)
            batch_duration_seconds = self._finish_batch_member(loop, task, completed_at)
            if (
                task.host not in loop.active_hosts
                or self._state.host_incarnation(task.host) != task.incarnation
            ):
                if isinstance(self._probe, InventoryAwareResourceProbe):
                    # The removed host may have refreshed its rate baseline
                    # while its already-running probe was completing.
                    self._probe.retain_hosts(set(loop.active_hosts))
                if batch_duration_seconds is not None:
                    self._state.record_poll_cycle(batch_duration_seconds)
                continue
            config, _ = self._config_snapshot()
            retry_after_seconds = self._record_outcome(
                task.host,
                result,
                config,
                started_at=task.started_at,
                completed_at=completed_at,
            )
            if retry_after_seconds is None:
                interval = self._host_poll_interval(task.host, config)
                loop.healthy[task.host] = (task.started_at, interval)
            else:
                loop.healthy.pop(task.host, None)
            self._state.apply(
                result,
                retry_after_seconds=retry_after_seconds,
                poll_cycle_duration_seconds=batch_duration_seconds,
                expected_incarnation=task.incarnation,
            )

    @staticmethod
    def _finish_batch_member(
        loop: _Loop, task: _ScheduledProbe, completed_at: float
    ) -> float | None:
        """Return the batch duration when this probe completes the newest batch."""
        batch = loop.batches[task.batch_id]
        batch.remaining -= 1
        if batch.remaining:
            return None
        del loop.batches[task.batch_id]
        if task.batch_id <= loop.last_completed_batch_id:
            return None
        loop.last_completed_batch_id = task.batch_id
        return completed_at - batch.started_at

    def _submit_due(self, loop: _Loop, config: MonitorConfig, now: float) -> None:
        """Fill the free workers, longest overdue first; caller holds the lock."""
        available_workers = max(0, config.max_workers - len(loop.in_flight))
        busy = loop.busy_hosts()
        due = nsmallest(
            available_workers,
            (
                (self._next_probe_at.get(host, 0.0), order, host)
                for order, host in enumerate(loop.active_hosts)
                if host not in busy and self._next_probe_at.get(host, 0.0) <= now
            ),
        )
        if not due:
            return
        due_hosts = tuple(host for _due_at, _order, host in due)
        batch_id = loop.next_batch_id
        loop.next_batch_id += 1
        started_at = time.monotonic()
        loop.batches[batch_id] = _ProbeBatch(started_at, remaining=len(due_hosts))
        self._state.begin_poll(due_hosts)
        for host in due_hosts:
            incarnation = self._state.host_incarnation(host)
            assert incarnation is not None
            with self._probe_control_lock:
                self._runtime_in_flight.add(host)
                self._manual_probe_requests.discard(host)
            future = loop.probes.submit(self._probe.probe, host, config)
            loop.in_flight[future] = _ScheduledProbe(
                host, started_at, batch_id, incarnation
            )
            future.add_done_callback(self._wake_scheduler)

    def _seconds_until_due(self, loop: _Loop, config: MonitorConfig) -> float:
        wait_until = math.inf if loop.discovery is not None else loop.refresh_at
        if len(loop.in_flight) < config.max_workers:
            busy = loop.busy_hosts()
            for host in loop.active_hosts:
                if host not in busy:
                    wait_until = min(wait_until, self._next_probe_at.get(host, 0.0))
        return max(0.0, wait_until - time.monotonic())

    def _prune_schedules(self, active_hosts: set[str]) -> None:
        self._failure_counts = {
            host: failures
            for host, failures in self._failure_counts.items()
            if host in active_hosts
        }
        self._next_probe_at = {
            host: retry_at
            for host, retry_at in self._next_probe_at.items()
            if host in active_hosts
        }
        self._backoff_policies = {
            host: policy
            for host, policy in self._backoff_policies.items()
            if host in active_hosts
        }
        with self._probe_control_lock:
            self._manual_probe_requests.intersection_update(active_hosts)
            self._last_manual_probe_at = {
                host: requested_at
                for host, requested_at in self._last_manual_probe_at.items()
                if host in active_hosts
            }

    def _wake_scheduler(self, _future: Future[ProbeResult]) -> None:
        self._scheduler_wakeup.set()
