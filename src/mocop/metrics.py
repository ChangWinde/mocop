"""OpenMetrics 1.0 exposition of one state snapshot.

Each family is one row of a table: its name, help, unit, and how to read its
value. A value that reads as ``None`` omits that sample, and a family without
samples is omitted whole.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .config_values import is_integer
from .models import epoch_seconds

OPENMETRICS_CONTENT_TYPE = "application/openmetrics-text; version=1.0.0; charset=utf-8"
OPENMETRICS_MAX_SERIES = 100_000

Labels = Sequence[tuple[str, str]]
Sample = tuple[Labels, int | float]
Record = Mapping[str, object]


class OpenMetricsLimitError(ValueError):
    """Raised when one snapshot would exceed the bounded exposition budget."""


def _escape_label(value: str) -> str:
    # OpenMetrics permits ``\\n`` inside quoted labels but forbids raw CR.
    # Normalize every line ending before applying the format's three escapes
    # so one malformed remote label cannot invalidate the whole exposition.
    return (
        value.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def _label_set(labels: Labels) -> str:
    if not labels:
        return ""
    rendered = ",".join(f'{name}="{_escape_label(value)}"' for name, value in labels)
    return f"{{{rendered}}}"


def _number(value: int | float) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("OpenMetrics samples must be finite")
    if number == 0:
        return "0"
    if number.is_integer():
        return str(int(number))
    return format(number, ".15g")


def _family(
    lines: list[str],
    name: str,
    help_text: str,
    samples: Iterable[Sample],
    *,
    unit: str | None = None,
    metric_type: str = "gauge",
) -> None:
    values = list(samples)
    if not values:
        return
    lines.append(f"# TYPE {name} {metric_type}")
    if unit is not None:
        lines.append(f"# UNIT {name} {unit}")
    lines.append(f"# HELP {name} {help_text}")
    # OpenMetrics counters carry the _total suffix on samples, not the family.
    sample_name = f"{name}_total" if metric_type == "counter" else name
    lines.extend(
        f"{sample_name}{_label_set(labels)} {_number(value)}"
        for labels, value in values
    )


def _metric(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _mib_as_bytes(value: object) -> int | float | None:
    number = _metric(value)
    if number is None:
        return None
    scaled = number * 1024 * 1024
    return scaled if math.isfinite(scaled) else None


def _percentage_as_ratio(value: object) -> float | None:
    number = _metric(value)
    return number / 100 if number is not None else None


def _seconds_from_milliseconds(value: object) -> float | None:
    number = _metric(value)
    return number / 1000 if number is not None else None


@dataclass(frozen=True, slots=True)
class _Gauge:
    name: str
    help: str
    value: Callable[[Record], int | float | None]
    unit: str | None = None
    metric_type: str = "gauge"


def _read(
    field: str, convert: Callable[[object], int | float | None] = _metric
) -> Callable[[Record], int | float | None]:
    return lambda record: convert(record.get(field))


def _flag(field: str) -> Callable[[Record], int]:
    return lambda record: int(bool(record.get(field)))


def _is_true(field: str) -> Callable[[Record], int]:
    return lambda record: int(record.get(field) is True)


def _mapping(value: object) -> Record:
    return value if isinstance(value, Mapping) else {}


def _within(
    section: str, value: Callable[[Record], int | float | None]
) -> Callable[[Record], int | float | None]:
    """Read ``value`` from a nested object; a missing one reads as empty."""
    return lambda record: value(_mapping(record.get(section)))


def _known_boolean(value: object) -> int | None:
    return int(value) if isinstance(value, bool) else None


def _collection_ready(snapshot: Record) -> int:
    return int(
        snapshot.get("lastPollCompletedAt") is not None
        and snapshot.get("collectorError") is None
    )


def _visible_processes(gpu: Record) -> int | None:
    processes = gpu.get("processes")
    if gpu.get("processes_available") is True and isinstance(processes, list):
        return len(processes)
    return None


_SNAPSHOT_GAUGES = (
    _Gauge(
        "mocop_collection_ready",
        "Whether at least one scheduler submission batch completed without a collector error.",
        _collection_ready,
    ),
    _Gauge(
        "mocop_collection_poll_interval_seconds",
        "Configured global collection cadence.",
        _read("pollIntervalSeconds"),
        "seconds",
    ),
    _Gauge(
        "mocop_collection_duration_seconds",
        "Duration of the most recently completed scheduler submission batch.",
        _read("lastPollDurationMs", _seconds_from_milliseconds),
        "seconds",
    ),
    _Gauge(
        "mocop_collection_last_completed_timestamp_seconds",
        "Unix timestamp of the most recently completed scheduler submission batch.",
        _read("lastPollCompletedAt", epoch_seconds),
        "seconds",
    ),
    _Gauge(
        "mocop_snapshot_generated_timestamp_seconds",
        "Unix timestamp when this Mocop snapshot was generated.",
        _read("generatedAt", epoch_seconds),
        "seconds",
    ),
    _Gauge(
        "mocop_persistence_enabled",
        "Whether Mocop's history persistence subsystem is enabled.",
        _within("persistence", _is_true("enabled")),
    ),
    _Gauge(
        "mocop_persistence_healthy",
        "Whether Mocop's history persistence subsystem is healthy.",
        _within("persistence", _is_true("healthy")),
    ),
    _Gauge(
        "mocop_notifications_enabled",
        "Whether Mocop's notification delivery subsystem is enabled.",
        _within("notifications", _is_true("enabled")),
    ),
    _Gauge(
        "mocop_notifications_healthy",
        "Whether Mocop's notification delivery subsystem is healthy.",
        _within("notifications", _is_true("healthy")),
    ),
    _Gauge(
        "mocop_persistence_queued_writes",
        "History records waiting for persistence.",
        _within("persistence", _read("queuedWrites")),
    ),
    _Gauge(
        "mocop_persistence_dropped_writes",
        "History records dropped since process start.",
        _within("persistence", _read("droppedWrites")),
        metric_type="counter",
    ),
    _Gauge(
        "mocop_notifications_queued_deliveries",
        "Webhook events waiting for delivery.",
        _within("notifications", _read("queuedDeliveries")),
    ),
    _Gauge(
        "mocop_notifications_dropped_deliveries",
        "Webhook events dropped since process start.",
        _within("notifications", _read("droppedDeliveries")),
        metric_type="counter",
    ),
)
_CLUSTER_GAUGES = (
    _Gauge("mocop_cluster_servers", "Configured servers.", _read("servers")),
    _Gauge(
        "mocop_cluster_servers_online",
        "Currently online servers.",
        _read("onlineServers"),
    ),
    _Gauge(
        "mocop_cluster_servers_stale",
        "Servers exposing stale last-known data.",
        _read("staleServers"),
    ),
    _Gauge(
        "mocop_cluster_servers_maintenance",
        "Servers in a maintenance window.",
        _read("maintenanceServers"),
    ),
    _Gauge("mocop_cluster_gpus", "GPUs on currently online servers.", _read("gpus")),
    _Gauge("mocop_cluster_gpus_busy", "Currently busy GPUs.", _read("busyGpus")),
    _Gauge(
        "mocop_cluster_servers_issue",
        "Servers with any current issue.",
        _read("issueServers"),
    ),
    _Gauge(
        "mocop_cluster_servers_actionable_issue",
        "Servers with a current issue excluding maintained hosts.",
        _read("actionableIssueServers"),
    ),
    _Gauge(
        "mocop_cluster_servers_incident",
        "Servers with an active incident.",
        _read("incidentServers"),
    ),
    _Gauge(
        "mocop_cluster_servers_actionable_incident",
        "Servers with an active incident excluding maintained hosts.",
        _read("actionableIncidentServers"),
    ),
    _Gauge(
        "mocop_cluster_incidents_active",
        "Raw active incidents.",
        _read("activeIncidents"),
    ),
    _Gauge(
        "mocop_cluster_incidents_critical",
        "Raw active critical incidents.",
        _read("criticalIncidents"),
    ),
    _Gauge(
        "mocop_cluster_incidents_actionable",
        "Active incidents excluding maintained hosts.",
        _read("actionableIncidents"),
    ),
    _Gauge(
        "mocop_cluster_incidents_actionable_critical",
        "Active critical incidents excluding maintained hosts.",
        _read("actionableCriticalIncidents"),
    ),
    _Gauge(
        "mocop_cluster_gpu_memory_total_bytes",
        "Total VRAM on online GPUs.",
        _read("memoryTotalMiB", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_cluster_gpu_memory_used_bytes",
        "Used VRAM on online GPUs.",
        _read("memoryUsedMiB", _mib_as_bytes),
        "bytes",
    ),
)
# Read from every host, reachable or not.
_HOST_GAUGES = (
    _Gauge(
        "mocop_host_up",
        "Whether the most recent host probe succeeded.",
        lambda server: int(server.get("status") == "online"),
    ),
    _Gauge(
        "mocop_host_stale",
        "Whether host resources are last-known stale data.",
        _flag("stale"),
    ),
    _Gauge(
        "mocop_host_maintenance",
        "Whether the host is in a maintenance window.",
        lambda server: int(server.get("maintenance") is not None),
    ),
    _Gauge(
        "mocop_host_polling",
        "Whether a probe is currently running for the host.",
        _flag("polling"),
    ),
    _Gauge(
        "mocop_host_consecutive_failures",
        "Consecutive failed probes for the host.",
        _read("consecutiveFailures"),
    ),
    _Gauge(
        "mocop_host_incidents_active",
        "Raw active incidents for the host.",
        _within("incidents", _read("active")),
    ),
    _Gauge(
        "mocop_host_incidents_critical",
        "Raw active critical incidents for the host.",
        _within("incidents", _read("critical")),
    ),
    _Gauge(
        "mocop_host_incidents_actionable",
        "Active incidents for the host excluding maintenance silence.",
        _within("incidents", _read("actionable")),
    ),
    _Gauge(
        "mocop_host_incidents_actionable_critical",
        "Active critical incidents for the host excluding maintenance silence.",
        _within("incidents", _read("actionableCritical")),
    ),
    _Gauge(
        "mocop_host_probe_latency_seconds",
        "Duration of the most recent host probe attempt.",
        _read("latencyMs", _seconds_from_milliseconds),
        "seconds",
    ),
    _Gauge(
        "mocop_host_probe_transport_retried",
        "Whether the most recent probe retried over a fresh SSH connection.",
        _flag("transportRetried"),
    ),
)
# Read from the system sample of hosts that are online and not stale.
_SYSTEM_GAUGES = (
    _Gauge(
        "mocop_host_cpu_utilization_ratio",
        "Current host CPU utilization as a ratio.",
        _read("cpu_usage_pct", _percentage_as_ratio),
    ),
    _Gauge(
        "mocop_host_load1",
        "Current one-minute host load average.",
        _read("load_1m"),
    ),
    _Gauge(
        "mocop_host_uptime_seconds",
        "Current host uptime.",
        _read("uptime_seconds"),
        "seconds",
    ),
    _Gauge(
        "mocop_host_memory_total_bytes",
        "Total host memory.",
        _read("memory_total_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_memory_used_bytes",
        "Used host memory.",
        _read("memory_used_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_swap_total_bytes",
        "Total host swap.",
        _read("swap_total_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_swap_used_bytes",
        "Used host swap.",
        _read("swap_used_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_disk_total_bytes",
        "Total monitored filesystem capacity.",
        _read("disk_total_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_disk_used_bytes",
        "Used monitored filesystem capacity.",
        _read("disk_used_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_host_network_receive_bytes_per_second",
        "Current aggregate network receive rate.",
        _read("network_rx_bps"),
        "bytes_per_second",
    ),
    _Gauge(
        "mocop_host_network_transmit_bytes_per_second",
        "Current aggregate network transmit rate.",
        _read("network_tx_bps"),
        "bytes_per_second",
    ),
    _Gauge(
        "mocop_host_disk_read_bytes_per_second",
        "Current aggregate disk read rate.",
        _read("disk_read_bps"),
        "bytes_per_second",
    ),
    _Gauge(
        "mocop_host_disk_write_bytes_per_second",
        "Current aggregate disk write rate.",
        _read("disk_write_bps"),
        "bytes_per_second",
    ),
)
# The 10-second averages are the freshest windows the kernel publishes and
# behave well under typical scrape intervals.
_PRESSURE_RESOURCES = ("cpu", "memory", "io")
_PRESSURE_GAUGES = (
    _Gauge(
        "mocop_host_pressure_some_ratio",
        "Share of the last 10 seconds with at least one task stalled"
        " on the resource (kernel PSI some avg10).",
        _read("some_avg10", _percentage_as_ratio),
    ),
    _Gauge(
        "mocop_host_pressure_full_ratio",
        "Share of the last 10 seconds with all tasks stalled"
        " on the resource (kernel PSI full avg10).",
        _read("full_avg10", _percentage_as_ratio),
    ),
)
_GPU_GAUGES = (
    _Gauge(
        "mocop_gpu_utilization_ratio",
        "Current GPU compute utilization as a ratio.",
        _read("utilization_gpu_pct", _percentage_as_ratio),
    ),
    _Gauge(
        "mocop_gpu_memory_total_bytes",
        "Total GPU memory.",
        _read("memory_total_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_gpu_memory_used_bytes",
        "Used GPU memory.",
        _read("memory_used_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_gpu_memory_free_bytes",
        "Free GPU memory.",
        _read("memory_free_mib", _mib_as_bytes),
        "bytes",
    ),
    _Gauge(
        "mocop_gpu_temperature_celsius",
        "Current GPU temperature.",
        _read("temperature_c"),
        "celsius",
    ),
    _Gauge(
        "mocop_gpu_power_draw_watts",
        "Current GPU power draw.",
        _read("power_draw_w"),
        "watts",
    ),
    _Gauge(
        "mocop_gpu_power_limit_watts",
        "Configured GPU power limit.",
        _read("power_limit_w"),
        "watts",
    ),
    _Gauge(
        "mocop_gpu_processes",
        "Current visible GPU compute processes.",
        _visible_processes,
    ),
    _Gauge(
        "mocop_gpu_process_telemetry_available",
        "Whether GPU process telemetry is available.",
        _is_true("processes_available"),
    ),
    _Gauge(
        "mocop_gpu_process_telemetry_sampled",
        "Whether the latest GPU sample attempted process telemetry.",
        _is_true("processes_sampled"),
    ),
    _Gauge(
        "mocop_gpu_process_sample_timestamp_seconds",
        "Unix timestamp of the latest successful GPU process sample.",
        _read("processes_observed_at", epoch_seconds),
        "seconds",
    ),
    _Gauge(
        "mocop_gpu_ecc_uncorrected",
        "Current volatile uncorrected GPU ECC errors.",
        _within("health", _read("ecc_uncorrected_volatile")),
    ),
    _Gauge(
        "mocop_gpu_retired_pages_pending",
        "Whether GPU page retirement is pending.",
        _within("health", _read("retired_pages_pending", _known_boolean)),
    ),
    _Gauge(
        "mocop_gpu_remapped_rows_pending",
        "Whether GPU row remapping is pending.",
        _within("health", _read("remapped_rows_pending", _known_boolean)),
    ),
    _Gauge(
        "mocop_gpu_thermal_slowdown",
        "Whether GPU thermal slowdown is active.",
        _within("health", _read("thermal_slowdown", _known_boolean)),
    ),
    _Gauge(
        "mocop_gpu_power_brake_slowdown",
        "Whether GPU power-brake slowdown is active.",
        _within("health", _read("power_brake_slowdown", _known_boolean)),
    ),
)


def _gauges(
    lines: list[str], table: Iterable[_Gauge], records: Sequence[tuple[Labels, Record]]
) -> None:
    for gauge in table:
        _family(
            lines,
            gauge.name,
            gauge.help,
            [
                (labels, value)
                for labels, record in records
                if (value := gauge.value(record)) is not None
            ],
            unit=gauge.unit,
            metric_type=gauge.metric_type,
        )


def _records(value: object) -> list[Record]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _enforce_series_budget(snapshot: Record) -> None:
    """Refuse an oversized snapshot before allocating its samples.

    A current host contributes fewer than 40 series and a GPU fewer than 20.
    """
    servers = snapshot.get("servers")
    if not isinstance(servers, list):
        return
    gpu_count = sum(
        len(gpus)
        for server in _records(servers)
        if isinstance((gpus := server.get("gpus")), list)
    )
    estimated_series = 80 + len(servers) * 40 + gpu_count * 20
    if estimated_series > OPENMETRICS_MAX_SERIES:
        raise OpenMetricsLimitError(
            "snapshot exceeds the OpenMetrics series budget "
            f"({estimated_series} > {OPENMETRICS_MAX_SERIES})"
        )


def _render_hosts(lines: list[str], servers: list[tuple[str, Record]]) -> None:
    by_host = [((("host", host),), server) for host, server in servers]
    _family(
        lines,
        "mocop_host_info",
        "Host inventory metadata.",
        [
            (
                (
                    ("host", host),
                    ("mocop_group", group if isinstance(group, str) else ""),
                ),
                1,
            )
            for host, server in servers
            for group in (server.get("group"),)
        ],
    )
    _gauges(lines, _HOST_GAUGES, by_host)
    systems = [
        (labels, _mapping(server.get("system")))
        for labels, server in by_host
        if _is_current(server)
    ]
    _gauges(lines, _SYSTEM_GAUGES, systems)
    _gauges(
        lines,
        _PRESSURE_GAUGES,
        [
            (
                (*labels, ("resource", resource)),
                _mapping(_mapping(system.get("pressure")).get(resource)),
            )
            for labels, system in systems
            for resource in _PRESSURE_RESOURCES
        ],
    )


def _render_gpus(lines: list[str], servers: list[tuple[str, Record]]) -> None:
    gpus: list[tuple[Labels, Record]] = []
    for host, server in servers:
        if not _is_current(server):
            continue
        for gpu in _records(server.get("gpus")):
            index, uuid = gpu.get("index"), gpu.get("uuid")
            if is_integer(index) and isinstance(uuid, str):
                labels = (("host", host), ("index", str(index)), ("uuid", uuid))
                gpus.append((labels, gpu))
    _family(
        lines,
        "mocop_gpu_info",
        "Current GPU inventory metadata.",
        [
            (
                (
                    *labels,
                    ("model", str(gpu.get("name") or "")),
                    ("driver", str(gpu.get("driver_version") or "")),
                    (
                        "mig_mode",
                        str(_mapping(gpu.get("health")).get("mig_mode") or "unknown"),
                    ),
                ),
                1,
            )
            for labels, gpu in gpus
        ],
    )
    _gauges(lines, _GPU_GAUGES, gpus)


def _is_current(server: Record) -> bool:
    return server.get("status") == "online" and not server.get("stale")


def render_openmetrics(snapshot: Record) -> bytes:
    """Render one immutable state snapshot as an OpenMetrics 1.0 exposition."""
    _enforce_series_budget(snapshot)
    lines: list[str] = []
    version = snapshot.get("appVersion")
    _family(
        lines,
        "mocop_build_info",
        "Mocop build information.",
        [((("version", str(version)),), 1)] if version is not None else [],
    )
    _gauges(lines, _SNAPSHOT_GAUGES, [((), snapshot)])
    _gauges(lines, _CLUSTER_GAUGES, [((), _mapping(snapshot.get("stats")))])
    servers = [
        (host, server)
        for server in _records(snapshot.get("servers"))
        if isinstance((host := server.get("host")), str)
    ]
    _render_hosts(lines, servers)
    _render_gpus(lines, servers)
    lines.append("# EOF")
    return ("\n".join(lines) + "\n").encode("utf-8")
