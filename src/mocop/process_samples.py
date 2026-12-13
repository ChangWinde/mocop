"""What changed between two live process samples of one GPU.

Pure functions the ``StateStore`` applies under its lock: carry first-seen
stamps from one sample to the next, notice a new instance behind a reused
PID, and list what started and stopped in between.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace

from .models import GpuProcess
from .process_transitions import ProcessKey, process_transition
from .telemetry_points import GpuProcessTransition

ProcessTable = Mapping[ProcessKey, GpuProcess]


def same_process_instance(previous: GpuProcess, current: GpuProcess) -> bool:
    """False only when both samples carry workload start times that differ.

    The workload's real start time (V7 protocol) distinguishes a new
    process behind a reused PID from a continuously running one. When
    either side lacks it (workloads disabled), the (pid, name) key alone
    keeps identifying the process and first-seen stays a documented
    lower bound.
    """
    previous_started = previous.workload.started_at if previous.workload else None
    current_started = current.workload.started_at if current.workload else None
    if previous_started is None or current_started is None:
        return True
    return previous_started == current_started


def observe_processes(
    previous: ProcessTable, processes: Iterable[GpuProcess], observed_at: str
) -> tuple[dict[ProcessKey, GpuProcess], frozenset[ProcessKey]]:
    """Return the sample's process table and the keys of replaced instances.

    The monitor-relative first-seen stamp carries across samples and
    newcomers are stamped, so operators get a runtime lower bound without
    any extra remote reads. A same-key process whose workload start time
    changed is a new instance behind a reused PID: it restarts the
    observation instead of inheriting it.
    """
    current: dict[ProcessKey, GpuProcess] = {}
    replaced: set[ProcessKey] = set()
    for process in processes:
        process_key = (process.pid, process.name)
        prior = previous.get(process_key)
        first_seen_at = None
        if prior is not None and same_process_instance(prior, process):
            first_seen_at = prior.first_seen_at
        elif prior is not None:
            replaced.add(process_key)
        current[process_key] = replace(
            process, first_seen_at=first_seen_at or observed_at
        )
    return current, frozenset(replaced)


def diff_transitions(
    previous: ProcessTable,
    current: ProcessTable,
    replaced: frozenset[ProcessKey],
    observed_at: str,
    gpu_id: str,
    gpu_index: int,
) -> tuple[GpuProcessTransition, ...]:
    """What started and stopped between two samples of one device.

    A replaced instance stops and then starts, in that order: both carry the
    same key and second, and their start times tell them apart on restore.
    """
    changes = [("started", current[key]) for key in sorted(current.keys() - previous)]
    changes += [("stopped", previous[key]) for key in sorted(previous.keys() - current)]
    for key in sorted(replaced):
        changes += [("stopped", previous[key]), ("started", current[key])]
    return tuple(
        process_transition(observed_at, gpu_id, gpu_index, event, process)
        for event, process in changes
    )
