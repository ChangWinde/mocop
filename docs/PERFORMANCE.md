# Performance

Mocop spends most collection time waiting for SSH connection and network I/O. Python is appropriate for the current workload because changing the implementation language would not remove a remote round trip or shorten a connection timeout.

This document defines reproducible measurement conditions and architecture thresholds. It contains no production inventory or telemetry.

Every measurement below is dated and names its Python or browser build; unless a
paragraph says otherwise, the dated figures were taken on the 0.9.0 tree
(2026-08-10 to 2026-08-15). [QUALITY.md](QUALITY.md) carries the most recent
re-run of the runtime profile against the current tree.

## Hot-path design

- One bounded transport process collects system metrics, GPU metrics, compute tasks, and optional GPU health for one host per cycle; remote targets use one logical SSH session and the optional local target bypasses SSH.
- Base GPU and hardware-health fields share one `nvidia-smi` query. Compute tasks use a second query. If combined health fields are unsupported, collection falls back to base GPU fields without retrying the SSH connection or hiding system telemetry.
- Core GPU and system data retain the host cadence. The independent process cadence defaults to 15 seconds, so three five-second core samples execute four NVIDIA commands instead of six. Skipped task cycles reuse a timestamped last-good sample without creating process transitions.
- A device that keeps sampling zero processes stretches its own process cadence
  (doubling per idle sample, capped at four times the base interval), which removes
  about a fifth of steady-state NVIDIA commands on an idle host: at the default
  5-second core and 15-second process cadences a fully stretched idle device runs 13
  instead of 16 NVIDIA commands per minute (12 core plus 1 process versus 12 plus 4).
  Any activity in
  the five-second core telemetry — a running process, utilization at or above the
  busy threshold, or VRAM above the idle-memory threshold — cancels the stretch, so
  a new job is picked up within one base interval, exactly as before the stretch.
- Without a connected dashboard (no event stream and no marked read for 30 seconds),
  every device stretches its process cadence to sixteen times the base interval —
  busy hosts included, since the process list then serves only the event timeline.
  A read is "marked" exactly when it carries the `X-Monitor-Request: dashboard`
  header, and a connected `/api/events` stream marks presence on every wake, so
  non-viewer automation must not send that header or it silently pins the fleet to
  the attended cadence. A dashboard in a background tab or a minimized window closes
  its stream and stops polling, so it does not count either, unless a capacity
  watch is armed in it.
  At the defaults this cuts a watched-nobody busy host from 16 to about 12.25 NVIDIA
  commands per minute; the first returning viewer forces a catch-up process sample
  on the next core cycle, and core telemetry, trends, and incidents never change
  cadence.
- One persistent pool avoids per-cycle executor churn. `max_workers` bounds active
  probes, while a scheduler-owned deadline independently paces each host and prevents
  self-overlap. Oldest due deadlines run first, and an event wakes the scheduler only
  for an earlier deadline, completed probe, inventory change, or shutdown.
- A validated per-host override can pace a measured slow target and extend only its complete-probe timeout; it should not be used without repeated timing evidence.
- Repeated failures back off to at most 60 seconds; bounded per-host jitter prevents synchronized retries after a shared path recovers.
- Every remote probe enforces `ServerAliveInterval max(2, connect_timeout / 2)` with
  `ServerAliveCountMax 2`, so a transport that dies mid-session is detected near the
  operator's connect tolerance instead of consuming the whole probe timeout. A stale
  multiplex socket is retried once inside the same deadline, and the retry is visible
  per host (`transportRetried`, `mocop_host_probe_transport_retried`) and cumulatively
  in `/healthz`.
- Stdout and stderr are drained incrementally under one byte limit; timeout and overflow terminate the process group. A collection timeout reports whether the transport produced no output at all or stalled after partial output, which separates dead connections from a wedged remote command.
- The fixed Linux sample combines CPU, memory, load, uptime, network, block-I/O, and
  hostname reads in one `awk` pass (the hostname arrives through a bounded in-process
  `getline`, not a second `awk`). On the default no-workload path this reduces
  external utility invocations from 14 to 5 per host sample, plus one `awk` for
  the hung-process scan below. Active process groups
  accept a lifecycle cancellation signal delivered through a wake-up descriptor
  registered in the probe selector, so a service restart interrupts waits immediately
  instead of polling four times per second.
- Snapshots use explicit serializers that allocate each response container once; they
  do not recursively convert immutable models and then deep-copy the complete result.
  Trends and incidents use bounded memory structures. In-memory host/GPU trends use
  compact immutable records. Optional SQLite persistence receives non-blocking inserts
  through a bounded queue and batches writes on one dedicated thread; when persistence
  is disabled, collection performs no persistence serialization or write call.
  Healthy batches use no savepoints. After a constraint violation the writer
  uses savepoints to avoid replaying earlier rows for each invalid item.
  Repeated size failures can still replay the surviving prefix of the
  128-item batch. Exercise both paths with
  `python3 -m unittest tests.test_persistence_regressions -v`.
- Before `df` and any NVIDIA command, one `awk` reads `/proc/<pid>/comm` for every
  process and opens `stat` and `status` only for processes named `nvidia-smi` or
  `df`. A stuck one (state D, at least ten seconds old) costs a one-second recheck
  and then replaces both NVIDIA queries, or the `df` pass, so a hung driver or a
  hung mount stops collecting stuck processes instead of adding one per probe. On 2026-11-21 the scan took
  2.51 ms median and 3.83 ms P95 over 40 runs under `dash` and `mawk` on a
  725-process host, against 0.26 ms for an empty `dash`; time one run with
  `python3 -c 'from mocop.remote_script import _HUNG_NVIDIA_SMI_GUARD as g; print(g)' | time sh`.
- Optional workload identity adds bounded `/proc` reads only for active GPU PIDs
  (at most the first 512 distinct PIDs per sample) and is disabled by default. One
  awk per PID owns the `status` and `stat` reads through in-process `getline`, with
  the `stat` lines joined into a single logical record, so the `identity` tier runs
  three external processes per PID (down from seven) and `auto` runs six (down from
  eight). It never calls a scheduler API.
- SSE publishes each completed host result and the latest completed submission-batch
  timing; it does not duplicate the full snapshot when a probe merely starts.
  Concurrent SSE readers share one read-only projection per observable state revision,
  and the HTTP server serializes that revision once. Public snapshot reads receive a
  deep copy, so client mutation cannot alter cached state. The browser coalesces
  same-frame work with `requestAnimationFrame`.
- Each event-stream client receives at most one snapshot per second, in one gzip
  stream when it accepts that. Replaying a 128-second recording of a deployment
  with eight monitored hosts (162 revisions, 30.6 KB on average), the stream
  needed 13 KB per minute instead of 2,266 KB
  ([ADR-0037](adr/0037-pace-and-compress-the-event-stream.md) compares the
  alternatives).
- GPU groups, host lists, heatmap cells, and incident panels reuse DOM when their input signature is unchanged; the browser consumes backend incident decisions instead of re-evaluating thresholds.
- GPU groups start collapsed, which bounds initial table rendering in the cluster-wide view.
- Maintenance evaluation is an in-memory pass over the configured host-window map during snapshot publication; it starts no timer, process, probe, or database write.
- Capacity matching scans the existing browser snapshot only while its dialog is open; it starts no request and groups devices by host and model in linear time before sorting the bounded candidate set.
- Program search scans the authenticated browser snapshot only while a literal
  query is present. Each immutable process/GPU object normalizes its fields once
  as one boundary-delimited NFKC search projection and caches that projection in
  a weak map, so repeated terms and the inventory predicate reuse it without
  pinning an old snapshot. A fixed 200-record max-heap reports the full match
  count without retaining or sorting every matched wrapper, and only those 200
  keyed result nodes can enter the DOM.
- The main GPU process summary and detail insights share one weak-map-cached pure
  projection per immutable GPU object. The projection scans that GPU's process
  list once, retains only aggregate counters and the top/oldest records, and
  creates no request, remote command, or old-snapshot reference.
- Host-group metadata adds one constant-time lookup per server snapshot; grouped fleet headers and host rows reuse cached DOM signatures across SSE updates.
- The connection map builds its bounded static tree only when topology changes; live snapshots update existing node state and unmapped-host controls in place.
- Topology correlation is a bounded in-memory tree pass only when incidents are read or
  a transition is sent. Webhook targets use independent background queues and cannot
  block collection.
- GPU history adds one bounded in-memory append per device and one non-blocking
  persistence batch per completed host probe. Manual requests enter the existing host
  scheduler and cannot create a second pool or overlap the same host.
- `/metrics` performs one bounded snapshot copy and a linear serialization pass in the HTTP request thread; it starts no probe, worker, timer, database query, or write.

## OpenSSH connection reuse

Mocop always delegates connection behavior to the selected OpenSSH configuration. It does not maintain a second connection pool. Inspect an alias with:

```bash
ssh -G gpu-node-01 | grep -E '^(controlmaster|controlpath|controlpersist) '
```

or run the bundled read-only diagnosis, which also verifies non-interactive
reachability and the control-socket directory permissions:

```bash
mocop doctor
```

If `ControlMaster` is enabled, its control directory must be accessible only to the operator. Mocop does not change that policy.

Connection reuse is the single largest controllable cost on remote paths. The
recommended per-alias template (operator-managed, never written by Mocop) is:

```sshconfig
Host gpu-node-01
    ControlMaster auto
    ControlPath ~/.ssh/sockets/%r@%h:%p
    ControlPersist 600
```

with `~/.ssh/sockets` created as mode `0700`. Reference measurement on 2026-08-11,
from the monitoring host over production tunnels, ten interleaved samples per mode
(`ssh <alias> true`, milliseconds):

| route | cold median | reuse median | reduction |
|---|---|---|---|
| alias behind one `ProxyJump` bastion | 915.2 | 214.0 | 76.6% |
| alias over one loopback FRP visitor | 414.0 | 63.6 | 84.6% |

The cold path pays key exchange, authentication, and any jump-host or tunnel setup
on every probe; the multiplexed path reuses the established transport. `ControlPersist`
must exceed the collection interval or the master closes between cycles and reuse
saves nothing. `mocop doctor` flags both conditions.

## Reproducible checks

The scheduler fault-injection test holds one host probe open and requires a peer to
complete three independent submissions without overlapping the blocked host:

```bash
python3 -m unittest \
  tests.test_service.MonitorServiceTests.test_run_schedules_each_host_without_waiting_for_a_slow_peer
```

This proves the scheduling invariant; it is not a throughput benchmark.

The browser fixture uses three fictional nodes and eight GPUs:

```bash
node --experimental-websocket tests/browser_smoke.mjs
```

This test covers collapsed GPU groups, GPU task and health details, capacity matching, shared node grouping, drag ordering, display preferences, the scheduling heatmap, resource cards, authoritative incidents, transient SSE errors, responsive layout, and the runtime-cadence race. CI duration is not a performance benchmark.

To reproduce the backend state, serialization, retention, and HTTP lifecycle
profile without a GPU or SSH target, run:

```bash
python3 -m tests.benchmarks.runtime_profile
```

The JSON output includes its environment and fixture shape. It distinguishes
cold serialization from revision-cache retrieval, stops allocation tracing
before latency measurements, and reports thread/file-descriptor counts before,
during, and after the HTTP lifecycle. It is an opt-in diagnostic, not a timing
gate. The current cross-dimensional interpretation is in
[Quality and resource assessment](QUALITY.md).

To compare cached status updates with a forced rebuild of a synthetic 513-node
connection tree in the same browser process, run:

```bash
MOCOP_TOPOLOGY_BENCHMARK=1 node --experimental-websocket tests/browser_smoke.mjs
```

The output reports 20 warmed-up samples with median, P95, and maximum durations. It is
diagnostic evidence rather than a timing gate because runner hardware is not stable.

To measure the program-search projection and compare its bounded selector with a
collect-all-and-sort reference over the same 65,536-process snapshot, run:

```bash
MOCOP_PROGRAM_SEARCH_BENCHMARK=1 \
  node --experimental-websocket tests/browser_smoke.mjs
```

The output includes `programSearchBenchmark`. It reports the first bounded query
over a fresh snapshot, then runs three warm-up pairs before ten measurements per
implementation. Correctness assertions require the same full count and first
result while the production selector retains exactly 200 rows. Warm and cold
figures are separate because every parsed SSE snapshot contains new objects.

Reference measurement on 2026-08-14 used Chrome 151 on an AMD Ryzen 9 9950X.
With 128 hosts, eight GPUs per host, and 64 matching processes per GPU, weak-map
projection caching first reduced the warmed bounded-search median from 1,538.8
ms to 33.9 ms. Normalizing all fields in one boundary-delimited pass then reduced
the measured cold query from 628.5 ms to 116.0 ms (5.4x); the resulting warmed
bounded selector measured 24.8 ms median (4.69 ms standard deviation), while the
collect-all reference measured 23.8 ms median (0.91 ms standard deviation). The
bounded selector retained 200 rather than 65,536 result wrappers. The primary
benefit of the heap is bounded allocation, not a claimed sorting speedup.

Two 2026-08-15 reruns on the same processor, after adding the process-centric GPU
workspace, measured 90.4–96.0 ms cold search. The warmed bounded-selector medians
were 26.9–30.6 ms and the collect-all reference medians were 27.9–30.5 ms. Over
the same 65,536 process records, all GPU summaries took 1.6–1.7 ms cold and at
most 0.1 ms median after weak-map caching. The correctness checks retained 200
search rows while preserving the full match and summary counts; these
single-machine values are diagnostic rather than CI limits.

Reference measurement on 2026-08-10 used Chrome 149 on an AMD Ryzen 9 9950X with a
513-node synthetic tree, three warm-up pairs, and 20 measured pairs. A forced rebuild
measured 28.0 ms median, 33.9 ms P95, 39.5 ms maximum, and 3.64 ms standard deviation.
The cached unchanged-snapshot path measured 0.2 ms median, 0.4 ms P95, 0.5 ms maximum,
and 0.12 ms standard deviation. These numbers document the optimization on one machine;
the command above is the reproducible contract.

The same host, with one NVIDIA GeForce RTX 4090 on driver 580.173.02, measured 20
warmed, interleaved local fixed-script samples before and after combining base GPU and
health fields into one `nvidia-smi` query. Both paths included payload parsing. Median
complete collection fell from 40.7 ms to 29.5 ms, P95 from 42.4 ms to 32.2 ms, and
standard deviation from 1.2 ms to 1.1 ms: a 27.5% median reduction (1.38x throughput)
with identical parsed GPU, task, and health data. Remote SSH latency is not included in
this local comparison.

On the same host, five warm-ups followed by 30 local samples compared the separate
POSIX helper pipeline with the combined system pass while keeping both NVIDIA queries
and payload parsing unchanged. External utility invocations fell from 14 to 6 (57.1%).
Median complete-sample time fell from 31.63 ms to 29.75 ms (5.9%), and P95 from
32.25 ms to 31.18 ms. This is intentionally reported as a remote-process overhead
reduction, not a claim that end-to-end SSH latency improved by 50%.

A synthetic snapshot fixture used 200 hosts, 1,600 GPUs, 3,200 GPU processes with
workload metadata, and four disks per host. Five warm-ups preceded 30 samples. Removing
duplicate recursive conversion and the redundant final deep copy reduced median
snapshot time from 81.05 ms to 2.18 ms (97.3%), P95 from 83.91 ms to 3.90 ms, and peak
transient allocation from 9,278,691 to 4,270,259 bytes (54.0%). The returned response
remains deeply isolated from store state, as enforced by a mutation regression test.

## Controllable-overhead ceiling

On 2026-08-11, on the reference host with one RTX 4090, 30 samples after five warm-ups
measured the complete fixed script at 31.43 ms median while the two `nvidia-smi`
queries alone accounted for 30.64 ms. Everything Mocop controls in a local sample —
`sh`, the combined `awk` pass, `df`, parsing hand-off — is 0.79 ms (2.5% of the
sample).

Merging the hostname read into the system `awk` pass (six external commands down to
five) reduced the isolated helper path from 0.813 ms to 0.537 ms median over 50
samples (33.9% of that slice, 0.28 ms absolute) while the complete-sample median
stayed at 31.4 ms, inside run-to-run noise. Local collection overhead is therefore at
its measured floor: further shell or interpreter tuning cannot produce a meaningful
end-to-end change while NVIDIA query wall time dominates. Remaining leverage lives in
the connection layer (reuse above) and in failure detection (below), not in the
sample script.

## Silent-death detection

A transport that stops responding mid-session previously consumed the entire probe
timeout before the host was marked unreachable. With the enforced keepalive
discipline, detection is bounded by `ServerAliveInterval x (ServerAliveCountMax + 1)`.

Reference measurement on 2026-08-11 against a loopback bench alias whose session-side
`sshd` was suspended with `SIGSTOP` after the remote command started: without
keepalives the client was still waiting when a 20-second observation cap expired;
with `ServerAliveInterval=3` and `ServerAliveCountMax=2` the client exited 255 after
8.9 seconds of silence. Against the 30-second probe timeout used in production
configurations that is a 70% reduction in dead-transport recovery time; against the
12-second default it is a 26% reduction, and the enforced default interval
(`max(2, connect_timeout / 2)`, giving 2 seconds at the default connect timeout of 5)
bounds detection near 6 seconds. Keepalives are answered by `sshd` itself, so a slow
`nvidia-smi` or a busy node never triggers a false disconnect; only a dead or frozen
transport does.

The measurement procedure is intentionally reproducible with a disposable restricted
key: create a loopback alias against the local `sshd`, run
`ssh <probe options> bench-local 'echo "PID=$$"; sleep 300'`, `SIGSTOP` the reported
session `sshd`, and time the client exit with and without the keepalive options.

On 2026-08-11, Python 3.10.12 on the same x86-64 development host measured JSON
delivery for a 200-host, 1,600-GPU snapshot (1,231,602 bytes). Five warm-ups preceded
30 cold serializations: median 5.225 ms with 0.140 ms standard deviation. After adding
the per-revision response cache, 1,000 repeated lookups of the already serialized
revision measured 0.000952 ms median with 0.000240 ms standard deviation. This removes
redundant serialization when several API/SSE clients consume one revision; it does not
make the first serialization or remote collection faster. The uncached snapshot model
build remained a separate 3.105 ms median measurement over 30 samples.

A 20-sample lifecycle fixture started a five-second local child, allowed 20 ms for
startup, and then cancelled the owning probe. Direct active-process interruption
reduced cancellation latency from 231.77 ms median to 0.129 ms (99.94%); post-change
P95 was 0.267 ms and every sample retained the explicit cancellation result. Real
service recovery also includes systemd's configured restart delay.

Three warm-ups followed by 15 real local samples on the same host confirmed that the
new process lifecycle tracking did not regress collection: median remained 30 ms,
with 31 ms P95 and a 29--31 ms range.

On 2026-08-11, a Python 3.10.12 synthetic retention workload applied 720 successful
samples for 50 hosts with eight GPUs each: 36,000 host points and 288,000 GPU points.
The captured pre-change retained allocation was 127.363 MiB and the run completed in
2.732 seconds. Three post-change runs retained 37.836--37.856 MiB (37.856 MiB median)
and completed in 1.668--1.731 seconds (1.701 seconds median). This is a 70.3% retained
allocation reduction and a 37.7% wall-time reduction for the fixed in-process state
workload; it does not measure SSH or browser latency. A separate five-run `cProfile`
fixture applying 12,000 samples across 100 hosts and eight GPUs measured 0.606 seconds
median after the change, compared with the captured 1.089-second pre-change profile.
The before-edit measurements were each captured once, so these figures are diagnostic
evidence rather than a release timing gate.

A same-day follow-up used independently allocated metric values to model fresh parser
output for 20 hosts, eight GPUs per host, and 300 retained samples. Two warm-ups
preceded five measurements. Packed numeric trend values, allocation-free existing-key
lookups, and disabled-persistence fast paths reduced median apply time from 0.487610
seconds (0.005581 standard deviation) to 0.357120 seconds (0.004838 standard
deviation), a 26.8% reduction. Retained allocation fell from 14.498 MiB to 7.726 MiB,
a 46.7% reduction. Separately, five thousand parses across seven measured runs reduced
the median eight-GPU combined CSV parse from 0.0596 ms to 0.0434 ms (27.2%). A
132-active-condition snapshot fixture, measured in seven runs of 3,000 snapshots,
fell from 0.2572 ms to 0.1640 ms median (36.2%) after reusing maintenance and action
maps once per snapshot. These in-process results do not include SSH latency.

A loopback HTTP/1.1 fixture then issued 200 snapshot requests over one reused
connection. Separately writing headers and JSON exposed a delayed-ACK stall: median,
P95, and maximum response time were 40.999, 41.997, and 42.090 ms. Enabling
`TCP_NODELAY` on accepted dashboard sockets reduced them to 0.132, 0.150, and 0.470
ms, respectively. New-connection behavior remained unchanged at 0.257 ms median.

A final same-day pass measured four independent in-process hot paths. With 1,000
configured hosts, 50,000 per-host override lookups fell from 292.192 ms to 5.343 ms
median after building immutable indexes at config construction (98.2%). Seven runs of
5,000 eight-GPU combined CSV parses fell from 0.042969 ms to 0.040099 ms per parse
(6.7%) after normalizing optional numeric fields once. Seven asynchronous SQLite runs,
each inserting 8,000 GPU points and 1,000 process events, fell from 105.184 ms to
63.804 ms median (39.3%) after batching rows per telemetry item. Finally, selecting 32
due hosts from a 10,000-host synthetic scheduler fixture fell from 1.127 ms to 0.641 ms
median (43.2%) by retaining only the earliest deadlines instead of sorting every due
host. These fixtures isolate local overhead; they do not measure or predict SSH
network latency.

The tiered-process deployment was then measured against the live 11-node, 47-GPU
inventory at the five-second global cadence. Across six completed core samples for
each of the nine standard-cadence remote nodes, 54 device queries and 18 process
queries replaced the previous 108 NVIDIA queries: 72 commands total, exactly 33.3%
fewer. Including one intentionally 30-second overridden node produced 74 commands
instead of 110, a 32.7% fleet-wide reduction. A separate 20-second observation saw 19
sampled and 32 skipped host results with no cached process-set or observation-time
mismatch. During a passive 30.005-second window, the main process used 0.233% CPU and
31.7 MiB RSS; the complete service cgroup used 1.245% CPU and 48.0 MiB while all 11
nodes and 47 GPUs remained online. These figures describe this inventory and should
not be generalized to other drivers or network paths.

The same live inventory later exposed six concurrent SSE clients. Before sharing the
snapshot projection, three 20-second samples used 0.65%, 0.55%, and 0.55% main-process
CPU (0.55% median). With the projection cache and the same client count, cadence,
worker limit, and online inventory, three post-restart samples each used 0.45% CPU: an
18.2% median reduction. Main-process RSS was 33.0 MiB, with 11/11 nodes, 47 GPUs, and
no collector error. The measurement isolates duplicate server-side snapshot work; it
does not predict CPU use for a different fleet or collection cadence.

Startup restore was measured on 2026-09-05 against a copy of a live 476 MB history
database (Python 3.14.6, SQLite 3.53.1; 519,167 host points, 1,993,362 GPU points,
14,598 process transitions, 15 hosts, 82 GPU identities). The previous restore
selected the newest points with a window function over each table, which SQLite
executed as a full scan plus a temporary sort: 2.85 s on the idle copy and 9–18 s on
the live host while the writer thread held the lock. Enumerating the partition keys
by seeking past the last one through the `WITHOUT ROWID` primary keys (about 1 ms for
all 97 keys) and reading each partition's tail with `ORDER BY observed_at DESC LIMIT`
produced identical restored data in 0.38–0.42 s over three runs; the SQL itself takes
about 60 ms and Python row validation the rest. No schema change was needed. The
service still restores before it binds its listener, so this is also the time the
installer's health probe waits on such a deployment.

Measure one complete collection in an authorized environment with:

```bash
/usr/bin/time -v mocop --once > /tmp/mocop-snapshot.json
```

The output contains inventory and telemetry. Keep it in a controlled location and remove it according to local data-handling policy.

An optimization comparison must hold these inputs constant:

- Mocop commit and configuration
- SSH configuration, connection reuse, and `known_hosts`
- target set, online state, worker count, and timeouts
- global cadence and every per-host cadence/timeout override
- warm-up count, sample count, CPU/RSS collection method, and wall-clock method
- browser version, viewport, GPU count, DOM count, and forced-layout behavior

Report sample count, median, P95, and maximum. A single best result is not evidence of improvement.

## Architecture thresholds

Profile the same workload again before considering a persistent agent, hierarchical collection, or a language rewrite when any of these conditions becomes real:

- more than 200 monitored hosts
- sustained collection below a 2-second interval
- one CPU core remains saturated
- resident memory exceeds 512 MiB
- SSH connection time is no longer the dominant cost

Every optimization must preserve timeouts, output limits, host-key checking, failure isolation, and per-host publication semantics.
