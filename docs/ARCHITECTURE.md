# Mocop architecture

## Goals and constraints

Mocop monitors 10 to 200 Linux servers through the operator's existing OpenSSH aliases and credentials. A target requires no resident agent, database, or inbound monitoring port. One failed or slow host must not delay completed results from other hosts.

The browser receives current state after one page load. It may persist a bounded projection of fleet collection policy and promote or remove aliases through the constrained configuration controller. SSH arguments, thresholds, remote commands, listeners, paths, and arbitrary destinations remain local administrative inputs.

The installed runtime contains no inventory and has no third-party Python dependency. A blank installation starts with an empty allowlist and a loopback listener. AI-native refers to the GPU capacity, VRAM, diagnosis, and scheduling workflows; collection does not require an external AI service.

## System view

```text
local JSON configuration
        ├── explicit allowlist + optional OpenSSH alias/route discovery
        │
        ▼
  HostSource Protocol
        ▼
   MonitorService ──────────────────┐
        │ independent host deadlines│
        │ + bounded worker pool     │
        ▼                           │
 ResourceProbe Protocol             │
   OpenSshLinuxResourceProbe        │
        │ fixed argv and script     │
        ▼                           │
 local shell or OpenSSH → /proc + /sys + df + nvidia-smi
        │ immutable results         │
        ▼                           │
     StateStore ◀───────────────────┘
      │       │        │
  snapshot  history  readiness
      │       ├── optional bounded SQLite writer
      │       └── IncidentPolicy → transition ring → maintenance overlay
      │                               ├── topology correlation
      │                               └── bounded webhook workers
      ├── JSON / SSE → dashboard
      └── runtime config ← ConfigInventory ← bounded settings + eligible aliases

 configured/cached resolved topology ── ConfigInventory ── `/api/topology` ── dashboard
```

The dependency direction is `web → StateStore ← service → protocols/models/config`.
The web layer has no knowledge of the SSH implementation. The entrypoint constructs
the one repository-owned host source and OpenSSH collector behind `HostSource` and
`ResourceProbe` protocols, keeping environment-specific collection behind stable
interfaces without a runtime plugin registry.

## Components

| Module | Responsibility |
|---|---|
| `config.py` | the configuration schema: limits, typed sections, and the alias/text validators the HTTP layer and configuration controller reuse |
| `config_loader.py` | path resolution, bounded and private file reads, strict JSON decoding, and one parser per configuration section, run in a fixed order |
| `config_integrations.py` | section parsers for topology links, SQLite history, workload identity, and webhook endpoints |
| `maintenance.py` | time-bounded maintenance windows: the one-shot and weekly recurring window type and its UTC recurrence arithmetic |
| `config_values.py` | the one bounded-number, bounded-integer, and visible-text rule every configuration section and dashboard write uses, and `ConfigError`; imports nothing from Mocop |
| `privatefiles.py` | the private lock and the one crash-safe write behind the configuration, access token, migrated configuration, and service unit |
| `hostnames.py` | canonical Host/Origin hostname normalization, the trusted web policy, and the Host/marker/Origin/Fetch-Metadata guards for dashboard reads and writes |
| `discovery_policy.py` | dependency-free SSH discovery policy parsing and bounds |
| `discovery.py` | explicit inventory and optional OpenSSH alias discovery |
| `ssh_topology.py` | the one bounded `ssh -G` option resolver (shared with the doctor), effective-route resolution, infrastructure classification, topology and grouping projection |
| `inventory.py` | typed dashboard configuration projection and private atomic mutation |
| `metrics.py` | deterministic OpenMetrics 1.0 snapshot exposition |
| `capacity.py` | server-side twin of the browser capacity matcher behind `GET /api/capacity` |
| `brief.py` | the situation brief behind `GET /api/brief` and `mocop brief`: fleet status, actionable conditions with shared filesystems collapsed, changes and recurring conditions over a window, idle capacity, per-owner usage with idle share, composed from the projections the dashboard already shows, plus its text rendering |
| `ssh_failures.py` | sanitized classification of OpenSSH client failures into the published `servers[].message` vocabulary, and the decision to retry once over a fresh connection |
| `probe.py` | fixed remote probe and its production `ssh` command (shared with the doctor), protocol section parsing, metric baselines |
| `nvidia_csv.py` | field validation and the nvidia-smi GPU, process, and combined GPU-and-health parsers, each bounded and raising on malformed input; process names are taken verbatim because nvidia-smi does not quote them |
| `probe_process.py` | collector process ownership and cancellation, with script delivery and output collection sharing one deadline and selector |
| `remote_script.py` | the fixed `MONITOR_V9` collection script: protocol constants, template, the guard against stuck `nvidia-smi` and `df`, rendering |
| `monitor_command.py` | the default command: loads configuration and capability, opens history and webhooks, runs the collector beside the HTTP server, and shuts both down in order |
| `doctor.py` | read-only SSH reachability, connection-reuse, and collection diagnosis |
| `workloads.py` | strict workload-identity record parsing, including per-PID CPU/memory footprint |
| `service.py` | thread-safe current-state store and public service interfaces |
| `service_scheduler.py` | configuration replacement, manual and periodic probes, background topology discovery, failure backoff, and completion draining during shutdown |
| `process_samples.py` | what changed between two live process samples of one GPU: first-seen stamps, reused PIDs, started and stopped processes |
| `process_transitions.py` | lock-free arithmetic over GPU process transitions: building one transition, matching a restored start to a live process, the open starts of a ring, and closing or reconciling restored open starts against the first live sample |
| `telemetry_points.py` | compact in-memory history records: struct-packed host and GPU samples, process transitions |
| `fleet_stats.py` | the snapshot's fleet-wide `stats` block: host, incident, GPU, and capacity totals over the serialized servers |
| `storage_totals.py` | fleet storage totals that count each volume once: local filesystems per host and device, shared filesystems once per device; `tests/fixtures/storage_totals.json` pins it to the browser's `fleet-state.js` |
| `usage.py` | pure per-owner GPU occupancy rollup over a copied process timeline, behind `GET /api/usage`; a failing host's live processes count only up to its last confirmed sample |
| `usage_views.py` | the store's usage views over one consistent copy of its state: the in-memory rollup and the history-backed reports |
| `reports.py` | long-window reports from the history database: owner occupancy over the retained transitions with hourly idle classification and a per-day split, and hourly utilization per host or device |
| `occupancy.py` | pairing a device's process transitions into runs: start/stop pairing, first-observation anchors, owner attribution, same-owner merging |
| `models.py` | immutable resource result types |
| `incident_types.py` | the incident vocabulary: conditions, transition events, restored open incidents, the policy protocol |
| `incidents.py` | condition evaluation, bounded transition history, restored generations, and raw/actionable counts |
| `incident_rules.py` | pure rules the tracker applies: the duration floor, the critical-severity hold inside the recovery margin, the first transition id after a start, and whether restored transitions show a generation ended |
| `incident_availability.py` | the conditions that name an unavailable telemetry source on an online host: a failed or stuck `nvidia-smi`, and a `df` stuck on a hung filesystem |
| `incident_domains.py` | which telemetry domains a condition's recovery needs and when a sample is blind to them |
| `incident_health.py` | GPU hardware-health conditions (ECC, pending memory repair, slowdown) derived per device from a sample's health block |
| `correlation.py` | possible shared-path grouping without changing incident truth |
| `diagnostics.py` | deterministic incident guidance and redacted support bundles |
| `persistence.py` | optional bounded asynchronous SQLite history: the writer thread, hourly GPU rollups kept beside the raw samples, retention, and the size cap |
| `persistence_batches.py` | batch transactions, loss accounting, and publication of the committed criterion cache |
| `persistence_criteria.py` | writer-owned cache of open incident criteria; skips unchanged updates and hydrates restored conditions through the host/condition index |
| `persistence_api.py` | the persistence contract the store programs against, and the in-memory answer when history is off |
| `persistence_rollups.py` | the hourly GPU rollup table: creation after the size cap, backfill, upserts, retention, and the reads behind the reports |
| `persistence_transitions.py` | persisted process transitions: hidden rows, the first-observation sidecar, and emission order |
| `persistence_restore.py` | restore of the retained window per host and device, and of the incidents open at shutdown |
| `persistence_schema.py` | the history database's DDL, required metadata tables, and optional companion indexes |
| `persistence_validation.py` | stored column type contracts and row validity filters |
| `persistence_incidents.py` | transition decoding, legacy critical thresholds, and generation-preserving retention |
| `persistence_gpu.py` | raw GPU replacement, rollup contribution deltas, expired memory maxima, and the durable retention cutoff |
| `persistence_writes.py` | transactional record serialization |
| `persistence_records.py` | immutable queue payloads, including incident state bundles |
| `persistence_incident_state.py` | confirmed criterion snapshots under the store lock and coalesced SQLite updates |
| `persistence_retention.py` | companion-table presence, the GPU cutoff's release after a clock jump, and atomic legacy GPU cutoff initialization, memory archiving, and expiry |
| `persistence_space.py` | bounded SQLite page reclaim and startup rebuilding |
| `notifications.py` | webhook endpoint validation, deduplication, throttling, pairing, and retry policy |
| `webhook_transport.py` | one bounded HTTPS delivery attempt: pinned DNS, SSRF guards, response bound |
| `updates.py` | opt-in release polling, verified wheel-only self-update, restart gating |
| `api_bodies.py` | static types of the write routes' JSON bodies; a test holds them to the schemas the manifest publishes |
| `api_schema.py` | query-parameter and body-field types with their JSON descriptions, and the two validators that turn a raw query or parsed body into accepted values with stable codes and the rejected field |
| `api_manifest.py` | the machine-readable HTTP contract: routes, tiers, query and body schemas, body caps, error catalog; `/api/meta` publishes it and every GET query and POST body is validated through it |
| `api_describe.py` | how the manifest is published through `GET /api/meta`: the meta document, field conventions, write requirements |
| `web.py` | fixed HTTP routes, JSON/SSE delivery, bounded configuration controls |
| `web_events.py` | the snapshot event stream: at most one frame per second, named heartbeats, viewer presence, and optional gzip |
| `web_auth.py` | non-public request authentication: default Bearer validation or explicit direct access with trusted Host and Fetch Metadata checks |
| `web_json.py` | strict UTF-8 JSON body decoding, rejecting duplicate keys and non-finite numbers before schema validation |
| `client.py` | the local client behind `mocop api`: listener from the configuration, capability from the private file, public and authenticated GETs, and writer-tier POSTs presenting the listener's own origin |
| `cli_arguments.py` | the `mocop` command line: every subcommand, flag, and help text, separate from the runtime that acts on them |
| `cli_client_arguments.py` | the subcommands that talk to a running service, `api` and `brief`, and the listener/capability options they share |
| `config_report.py` | the `mocop config check` report and its two renderers; names environment variables, never their values |
| `static_assets.py` | static asset route table, strong ETags, and conditional-delivery validators |
| `lifecycle.py` | private config creation and user-level systemd management |
| `migration.py` | non-destructive cross-machine config transformation and private target creation |
| `static/` | dependency-free dashboard: `app.js` plus the browser leaves listed under [Maintainability boundary](#maintainability-boundary) |

## Boundaries and canonical formats

Configuration uses JSON. Startup rejects unknown keys, invalid types, unsafe aliases, and values outside documented limits. Optional host overrides can pace a measured slow target and give only that target a longer complete-probe timeout; shared host groups attach bounded navigation metadata to explicit active aliases. Resolution prefers an explicit path, then the environment, the standard user configuration directory, a development-only local path, and finally the bundled empty configuration.

The optional connection topology is a validated, directed tree of safe display aliases.
Links contain an enumerated logical transport and an optional bounded label. A topology
alias may describe the monitoring host, an excluded jump host, an FRP endpoint, or a
monitored server; it becomes a live resource node only when the independent active
inventory contains the same alias. Configured topology fields never enter a process
argument or command. With `ssh_discovery.mode: "topology"`, a cached `HostDiscoverySnapshot`
is instead built from bounded `ssh -G` output: raw proxy commands, users, and addresses
are discarded; inferred infrastructure aliases leave the automatic probe candidate set;
the closest known hop supplies a group, with shared numbered alias prefixes as the
fallback for direct targets. Explicit inventory, exclusions, groups, and a configured
topology override inference. The dedicated `/api/topology` projection remains
separate from telemetry SSE and never opens a remote connection. [ADR-0008](adr/0008-configured-ssh-connection-topology.md)
owns configured topology; [ADR-0022](adr/0022-resolved-ssh-topology-discovery.md) owns
resolved discovery.

Collection produces immutable `ProbeResult`, `SystemMetrics`, `DiskMetrics`,
`GpuMetrics`, `GpuHealthMetrics`, `GpuProcess`, and optional `WorkloadMetadata`
values. The system section uses the versioned `MONITOR_V9` tab-separated protocol;
up to 64 lines that the remote login shell's startup files print before the
protocol line are skipped.
The parser accepts only that current version: the fixed script and its parser ship
in one process and the script is re-sent on every probe, so no emitter of an older
version can exist ([ADR-0016](adr/0016-single-version-protocol-and-agent-api.md)
records this single-version policy). NVIDIA device and
hardware-health fields share one CSV query at the host cadence. Compute processes use
a second query on the independent, config-bounded process cadence; skipped samples
reuse the last successful process snapshot and preserve its observation time. Optional workload mode reads
bounded `/proc` metadata only for those returned PIDs and recognizes Slurm or Kubernetes
identity without calling their control APIs. If the combined query is unsupported, the
fixed script falls back to base GPU fields and marks health unavailable. Before any NVIDIA
command, the script reads `/proc` for an `nvidia-smi` that has stayed in uninterruptible
sleep (state D) for at least ten seconds without a context switch across a one-second
recheck. Such a process means the driver hung and survives SIGKILL, so the script then
starts no NVIDIA command and reports the hung driver as a GPU availability condition
instead of adding one more stuck process per probe. The same scan finds a `df` stuck
on a hung NFS, CIFS, or Lustre mount; the script then skips the disk pass and reports
`DISKS_HUNG`, which opens a `disk_availability` condition and freezes disk conditions
until `df` runs again. All sections
and record counts are bounded. [ADR-0003](adr/0003-gpu-reliability-and-authoritative-incidents.md)
and [ADR-0011](adr/0011-bounded-operations-extensions.md) record the health and workload
decisions. [ADR-0014](adr/0014-tiered-gpu-process-telemetry.md) records process pacing.

The HTTP manifest in `api_manifest.py` assigns every route one of four explicit
tiers: public API discovery/health (P), Bearer-authenticated automation reads (A),
authenticated same-origin dashboard reads (R), or authenticated same-origin writes
(W). The same table declares each GET route's query parameters and each write's
body schema and byte cap; the handlers validate against it and `/api/meta`
serializes it, so an agent can discover exactly how to call a deployment
without the prose reference. The
per-install capability and browser delivery trade-off are recorded in
[ADR-0017](adr/0017-per-install-dashboard-capability.md). `/api/snapshot` supports
cold start and diagnostics. `/metrics` renders the same current snapshot as
authenticated OpenMetrics 1.0 with an exact media type and no collection side effect;
stale host resources are omitted from current resource series. Host and GPU history
queries accept only discovered telemetry identities and at most 300 points. The
redacted diagnostic projection requires a dashboard read marker and exposes neither
raw connection errors nor process identity. Incident queries accept limits from 1 to
200. The collector route accepts a non-empty subset of cadence, complete-probe
timeout, and integer worker concurrency within documented bounds. The inventory route accepts one exact add/remove action and
one validated alias. An add must match a fresh, eligible OpenSSH scan; a remove must
match the current configuration. The host-group route accepts one explicit host and
one bounded visible group or clear action. Maintenance and condition-action routes
accept only an explicit host, fixed finite duration or clear action, and bounded
reason; the service generates the UTC expiry. A manual-probe route accepts one active
alias and only advances that host's existing fixed probe deadline. The
notification-test route accepts an empty object and exercises only preconfigured
endpoints. All write routes use the same bounded same-origin dashboard-request guard,
serialize durable changes through `ConfigInventory`, and hot-apply the validated
immutable `MonitorConfig` after atomic persistence. The exact endpoint and error
contracts live in [API.md](API.md); JSON configuration fields and bounds live in
[CONFIGURATION.md](CONFIGURATION.md).

The optional `local_host` alias must be present in the explicit host allowlist. It executes the same repository-owned script through a local `sh` process; every other target uses a structured OpenSSH argument vector. Stdout and stderr are drained incrementally into buffers that share one configured byte limit. A timeout or limit violation terminates the isolated process group.

## State and collection lifecycle

Each host has one scheduler-owned deadline and at most one in-flight probe. Results are
published as soon as they complete; later due work does not wait for an older slow
batch. Topology discovery runs on a separate worker while collection uses the last
accepted discovery inventory. A configuration exclusion removes a host from that
inventory even if discovery fails; discovery from an older configuration cannot
replace a newer inventory. A completed submission batch updates the latest
collection time and duration.
Shutdown drains completed probe results through `StateStore.apply` and its existing
persistence policy, preserving host-incarnation checks. The scheduler returns
without joining probes or topology discovery still running; `stop()` cancels
probe-owned and discovery-owned child processes when supported.
The state version increases on observable changes, which lets SSE clients reject older
snapshots that arrive after a cadence update. Concurrent SSE readers share the same
read-only snapshot projection for one state revision; general snapshot callers receive
a deep copy, and the HTTP layer separately reuses the serialized bytes. Each client
receives at most one snapshot per second, in one gzip stream when it accepts that
([ADR-0037](adr/0037-pace-and-compress-the-event-stream.md)).

`StateStore` retains the current snapshot, bounded successful history per host and GPU,
bounded GPU-process transitions, a bounded last-good process sample per host, and a bounded incident ring. History uses immutable
slotted records internally and materializes API dictionaries only when read or queued
for enabled persistence. Process transitions require two consecutive samples with
available and actually sampled process telemetry. An intentional skip preserves the
comparison baseline; a failed probe, unavailable task query, or missing GPU
invalidates the comparison baseline instead of inventing starts and stops. A
failing host keeps its process inventory as a blind spot until it has failed
for `collection_stale_cycles`, then its confirmed occupancy closes at the last
successful sample; every transition carries the monitor's first observation of
the process, so a stop whose start left the retained window still anchors a
complete run, and `/api/usage` names the devices whose retained timeline begins
inside the window ([ADR-0029](adr/0029-process-inventory-observation-gaps.md)). Persistence
is disabled by default. When enabled, a dedicated writer stores successful trend points, GPU
samples, process transitions, and incident transitions in SQLite; collection threads
only attempt bounded, non-blocking queue insertions.
The writer commits the surviving queue items together after an individual
write violates a constraint or runs out of space.
[ADR-0038](adr/0038-isolate-rejected-history-writes.md) describes retry order
and the errors that still roll back a whole batch.
Startup restores bounded history and transition context, not stale current resource
state. Restored data for hosts outside the active configuration is discarded on
inventory initialization. Retention and database page limits are configuration bounds.
OpenMetrics remains current-state only.

The HTTP boundary authenticates every private route with the per-install Bearer
capability by default. Explicit `authentication: "none"` transfers caller authorization
to deployment reachability and checks Host/Fetch Metadata for all non-public requests.
`web_auth.py` owns both checks; `/api/meta` advertises the selected mode.
[ADR-0030](adr/0030-optional-dashboard-authentication.md) records the trade-off.
Browser writes additionally require an exact trusted backend Host and a
trusted Origin. Deployments with ephemeral Host-rewriting preview names may authorize
a bounded `*.example` HTTPS Origin suffix; suffix entries never authorize Host and no
`X-Forwarded-*` header participates in the trust decision.

`IncidentPolicy` is the sole authority for connectivity, CPU, memory, swap, filesystem, GPU availability, pressure, temperature, and hardware-health conditions. `IncidentTracker` applies bounded activation and recovery cycles plus a wall-clock duration floor for resource conditions (`incidents.resource_open_seconds`) while preserving previous resource conditions across failed probes, so transient samples, cadence-dependent spikes, and missing telemetry are not mistaken for stable failure or recovery. [ADR-0028](adr/0028-duration-floor-for-resource-conditions.md) records why the floor is a wall-clock span alongside the cycle count rather than a per-deployment cycle tuning or a smoothed value.

Time-bounded maintenance and condition-level actions are overlays on that authority,
never inputs to collection or condition state. Acknowledgement records ownership while
retaining recovery delivery; silence suppresses new notifications for that condition.
Snapshots retain raw active and critical counts and add actionable counts that exclude
maintained, acknowledged, or silenced conditions. Action changes and natural expiry
advance the incident-view revision without inventing an incident transition.
With history persistence, the conditions that were open at shutdown resume
their generation at startup: each condition's latest persisted transition decides
whether it was open and with which severity, its last `opened` transition supplies
`firstObservedAt`, and the first live sample confirms, recovers, or freezes it
under the same rules as any later sample. No duplicate `opened` is emitted, bound
actions keep applying, and webhook workers are primed so the eventual `resolved`
of a restored condition pairs with the `opened` an earlier process delivered.
Persistence keeps the opening and latest transitions of each open generation
through retention. It also keeps the latest resolved transition as a sequence
marker, regardless of wall-clock order. Numeric critical thresholds travel with
transitions and criterion-only updates in an additive metadata table; legacy
thresholds and durability reporting are described
in [Operations](OPERATIONS.md#history-continuity-and-durability).
[ADR-0031](adr/0031-compatible-persistence-metadata.md) records the additive
metadata and compatibility choice.
[ADR-0032](adr/0032-incident-criteria-and-expiry-order.md) extends it for
criterion-only updates and atomic expiry ordering.
[ADR-0036](adr/0036-release-gpu-cutoff-after-clock-jump.md) releases a GPU
retention cutoff that a corrected clock jump left in the future.

Without persistence, active conditions are rebuilt from live post-start probes,
and a durable generation-bound action gets one startup rebinding opportunity for
a matching condition; a healthy observation or subsequent recovery consumes it,
preventing the action from suppressing a later recurrence.
[ADR-0027](adr/0027-restored-incident-generations.md) records this restore and
the rejected live-rebuild and tracker-snapshot alternatives.
[ADR-0007](adr/0007-time-bounded-maintenance-overlay.md) records the rejected
pause-collection and drop-incident alternatives; [ADR-0013](adr/0013-operational-diagnostics-and-gpu-history.md)
records the condition-action, GPU-history, manual-probe, and diagnostic boundaries.

The correlators consume only actionable connectivity conditions. The topology
correlator may emit one possible shared-path projection for multiple descendants;
the simultaneous-loss correlator emits one fleet-wide projection when at least three
hosts and half of the fleet lost connectivity within 120 seconds of each other, which
points at the monitor's own uplink or a shared relay rather than the nodes and
subsumes the configured-path groups inside it. The raw active list and transition
log remain unchanged. Webhook workers consume actionable transitions after this
overlay and may include the current correlation context.

## Dashboard rendering

The dashboard has five pages, each answering one operator question: the overview (`#/overview`, or `#<host>` for one host), find GPUs (`#/find`), jobs (`#/jobs`), alerts (`#/alerts`), and usage (`#/usage`). Page links are plain hash links, so history, bookmarks, and the command palette reach them; a render skips every hidden page. Secondary text sizes come from the `--text-2xs/--text-xs/--text-sm` scale (11/12/12.5 px; the compact density lowers it), and a repository test refuses literal sizes below 9 px. Corner radii come from the eight-step `--radius-*` scale (no literal radius may appear), all four text tiers (`--text`, `--text-2`, `--muted`, `--muted-2`) pass WCAG AA on the page, card, and dialog surfaces of each visual style (computed from the tokens by a repository test), and keyboard focus is a two-layer `--focus` ring the browser smoke checks with a real Tab key. The first summary layer counts GPUs in five states: computing is exactly the server's `busyGpus` (utilization at or above `gpu_busy_pct`); below it a GPU is occupied when a process holds at least 256 MiB, free when no process does and the process sample is available, and otherwise without a reading; offline GPUs belong to hosts that are not online. The heatmap, the GPU table state, the idle filter, and the jobs page use the same rule from `fleet-state.js`. The fleet disk tile counts local filesystems once per host and device and shared volumes (NFS, Lustre, GPFS, FUSE) once per fleet, because every host that mounts a shared volume reports it; the snapshot `stats` disk fields use the same rule from `storage_totals.py`, and the self-check compares the two. The capacity matcher ranks same-node, same-model groups from the current snapshot by requested device count, per-device free VRAM, health, utilization, and CPU context; it excludes stale and maintained nodes and never triggers collection. One optional capacity watch persists a saved demand in the browser and re-evaluates it on every accepted snapshot: the satisfaction edge raises an in-page banner, a title marker, and an opt-in browser notification under a bounded cooldown, then re-arms only after demand stops being satisfied. The watch is a browser-only projection and never adds an API call or SSH command. Agents and scripts get the identical ranking from `GET /api/capacity`, served by `capacity.py` from the same in-memory snapshot and active conditions; `tests/fixtures/capacity_match.json` pins the browser leaf and the Python module to one result so neither can drift. The fleet rail can render config-backed host sections without changing telemetry order or collection. The scheduling heatmap follows, then system resources and native per-host GPU groups. GPU groups are collapsed by default. Search and status filters temporarily expand matching groups without losing the user's explicit expansion state.

The unified inventory query also builds a bounded process result projection from
the authenticated in-memory snapshot. Its scope follows the selected host, so
the same control searches the fleet or one server without a new API request or
remote command. Literal NFKC-normalized terms match process identity, command,
PID, owner, workload, queue, and namespace; result DOM is capped while the full
match count remains visible. Results reuse keyed nodes across snapshots and open
the exact GPU with a dialog-local filter that runs before the 100-row display
limit. Stale cached process records and unavailable task telemetry remain
explicit. [ADR-0018](adr/0018-browser-process-search.md) records the rejected
GPU-row-only and server-side search alternatives.

The main GPU inventory also derives a weak-map-cached process summary for each
current GPU object, so active-process count, the largest known allocation, and
allocated process VRAM are visible without opening a device. The GPU detail dialog
is process-first: its bounded task workspace exposes attribution coverage, owner and
workload filtering, stable sorting, copy actions, and a transition back to fleet-wide
program search before showing historical charts. These are browser-only projections;
device utilization is never presented as per-process utilization, and no interaction
adds a remote NVIDIA command. [ADR-0020](adr/0020-process-centric-gpu-inventory.md)
records the rejected server-query and per-process sampling alternatives.

SSE updates are coalesced with `requestAnimationFrame`. GPU groups, host rows, attention items, incidents, and heatmap cells reuse DOM when their input signature is unchanged. A successful SSE snapshot is authoritative for connection state; transient errors are debounced, and snapshot fetches provide bounded degraded-mode synchronization during recovery. Capacity matching, process search, and compute, VRAM, and temperature heatmap modes transform the in-memory snapshot without another request. CSV export is generated from visible rows in the browser.

Display-only preferences use a versioned, validated browser-local record (`mocop.preferences.v2`; a version 1 record is migrated once, keeping view choices and resetting the style and accent). They control one visual style, one accent, background visibility, information density, text size, motion, the viewer's own owner name for the jobs page, fleet focus, server order, GPU sort, heatmap metric, and optional columns. The six styles (carbon, paper, precision, glass, terminal, ledger, plus "follow the system" between carbon and paper) are token sets over one layout: they change color, type, corner radius, and material, never the arrangement. An accent re-tints emphasis only and follows the style unless one is chosen. A separately bounded raster background may be retained as one IndexedDB `Blob`; it is decoded before storage, rendered through a revocable object URL and never uploaded. These values never enter the server configuration or overwrite another viewer's choices. Cluster inventory and the narrow collector-policy projection cross the serialized configuration controller. The attention view consumes backend incident conditions and only groups them for presentation; threshold decisions are never duplicated in JavaScript. [ADR-0035](adr/0035-dashboard-pages-and-token-styles.md) records the pages, the token-only styles, and the view leaves; it supersedes [ADR-0009](adr/0009-orthogonal-visual-style-and-accent.md), which records the rejected custom-CSS alternative. [ADR-0002](adr/0002-local-targets-and-dashboard-preferences.md) records the rejected server-persisted presentation and on-demand remote-query alternatives. [ADR-0004](adr/0004-dashboard-managed-ssh-inventory.md) records the constrained inventory boundary; [ADR-0005](adr/0005-dashboard-persisted-collector-settings.md) records the collector-settings allowlist and rejected general editor; [ADR-0006](adr/0006-browser-local-visual-assets.md) records the local visual-asset boundary and rejected server upload.

The alerts page splits active conditions by handling (open, acknowledged,
silenced), lists recent transitions, and shows alert noise from
`GET /api/brief`: openings per hour over the brief's window against the
ANSI/ISA-18.2 guideline of about six, and the most frequently reopened
conditions. The usage page keeps the occupancy bill, the hourly fleet busy share
from `GET /api/reports/utilization`, busy GPU-hours per host, and current owners
under one window. A host's view adds a USE table (utilization, saturation, and
errors per resource, "—" where the probe collects nothing) and, when history
persistence is on, 7-day busy-share and memory charts from the same report; a
`HISTORY_UNAVAILABLE` answer hides that panel. Report-backed panels fetch at most
once per minute while their page is shown. Settings › Self-check recomputes the
headline numbers in the browser and compares them with the snapshot `stats` and
`GET /api/capacity` over the same snapshot, then measures each text tier's
contrast; a comparison without an independent referee is omitted, not passed.

The connection-topology dialog builds its static tree only when requested and reuses
that DOM across telemetry updates. Health, staleness, CPU use, and GPU count come from
the current in-memory snapshot. Topology-only aliases are neutral infrastructure nodes;
unmapped monitored aliases remain visible as a configuration gap. Opening the dialog
never initiates collection.

## Process and service model

Package installation remains separate from local service deployment. On a fresh host,
`mocop deploy` composes configuration creation with verified service installation: it
uses the current hostname as the local target, enables resolved SSH discovery by default,
and refuses existing configuration or capability state. `mocop init` remains the
non-overwriting lower-level configuration command. `mocop service install` validates a
configuration, creates or validates the sibling private token in Bearer mode, generates a unit
for the active Python environment, enables the user service, starts it, verifies active
state, and prints a dashboard URL (with a capability fragment in Bearer mode). [ADR-0024](adr/0024-fresh-host-fast-deployment.md)
records the composition and rejected remote-script alternative.

The user service is intentional because OpenSSH configuration, `known_hosts`, keys,
and agent sockets belong to that identity. The unit invokes `systemctl --user` without
a shell and applies only enforceable, portable hardening directives; the exact unit
contents, the reason it claims no mount-namespace sandbox, and the private
`environment` file for webhook secrets are owned by
[OPERATIONS.md](OPERATIONS.md#installed-state-and-ownership).

The generated unit also marks the process as supervised. Only this mode exposes the
bounded dashboard restart capability: the HTTP handler acknowledges an exact
same-origin request, signals a graceful exit, and lets systemd's existing restart
policy create the replacement. It never invokes `systemctl` or a shell. The browser
waits for the snapshot `startedAt` identity to change before reloading its static
assets. Foreground processes fail closed, and cancellable probes terminate active SSH
process groups during shutdown. [ADR-0012](adr/0012-supervised-dashboard-restart.md)
records the alternatives and security boundary.

The opt-in `updates` policy layers release currency on the same restart
authority: `check` polls the hardcoded official repository on a bounded
interval and the header pill reports it, while `self-update` also accepts one
fixed empty apply request that downloads the release wheel, verifies its
SHA-256 manifest entry, installs it with the environment's own toolchain,
proves the installed version through the target interpreter, and only then
signals the supervised restart. The browser never names a version; a failed
attempt leaves the running process serving.
[ADR-0026](adr/0026-dashboard-self-update.md) records the boundary and the
rejected notification-only and bootstrap-script alternatives.

## Failure model

- Host sets are refreshed independently of probe completion; configuration changes wake the scheduler immediately.
- Connection and complete-probe timeouts are independent and bounded.
- Repeated host failures use exponential backoff capped at 60 seconds. A bounded, deterministic per-host jitter disperses shared-path recovery load; healthy hosts retain the normal cadence.
- A stale OpenSSH multiplexed transport may retry once inside the original complete-probe deadline. Authentication, host-key, timeout, refusal, and routing failures are never retried immediately.
- A discovery failure uses a bounded retry deadline and cannot spin the scheduler.
- A measured slow host may use a bounded longer timeout and slower cadence without changing the browser-controlled fleet cadence.
- A persisted cadence change wakes the scheduler and rebases existing retry deadlines; timeout and worker changes apply to future probe cycles.
- A manual probe advances one known host's deadline without changing cadence, never overlaps an in-flight probe, coalesces duplicate requests, and enforces a per-host cooldown.
- Removing a host clears its retry, manual-probe cooldown, GPU-process and rate baselines, and restored-history state before the alias can be added again, and resolves its open conditions with `resolved` transitions.
- Maintenance windows never change scheduling; their UTC expiry automatically restores active conditions to the actionable view.
- Raw SSH stderr is classified locally and never crosses the browser boundary.
- Failed hosts keep their last successful data, marked stale and excluded from current totals.
- SSE sends a named heartbeat every 15 seconds. The dashboard consumes it through
  fetch streaming because native `EventSource` cannot attach the Bearer capability;
  the same parser serves the explicit `authentication: "none"` mode without a header.
  A stream that delivers no byte for 35 seconds is treated as half-open and
  aborted; the dashboard then polls snapshots and reconnects.
- A hidden dashboard closes its stream and stops polling, so it is no viewer and
  the probes return to the unattended cadence. Showing it opens a new stream,
  which starts with the current snapshot. An armed capacity watch keeps the
  stream open, because its notification is meant for a page in the background.
- `/healthz` reports process liveness; `/readyz` requires a discovered target and one successful sample.
- The default listener is loopback. Remote access requires external TLS and authenticated authorization.
- A fatal collector scheduler failure exits the process non-zero so the user service restarts it.

[ADR-0010](adr/0010-independent-host-scheduling.md) records the scheduler alternatives;
[ADR-0011](adr/0011-bounded-operations-extensions.md) records persistence, correlation,
workload, and notification boundaries.

## Performance decision

SSH connection and network wait dominate current collection cost. Existing evidence does not justify a Rust rewrite because it would not remove those round trips. Re-evaluate the language or agent architecture only when one of the [architecture thresholds](PERFORMANCE.md#architecture-thresholds) that PERFORMANCE.md owns becomes real.

The reproducible measurement contract lives in [PERFORMANCE.md](PERFORMANCE.md).
Security boundaries live in [SECURITY.md](SECURITY.md); deployment, upgrade, and
rollback procedures live in [OPERATIONS.md](OPERATIONS.md).

## Repository layout

```text
.github/   contribution, conduct, security, and CI policy
docs/      governed references, decision records, assets, and localized onboarding
examples/  publication-safe operator examples
src/mocop/ runtime package and embedded dashboard
tests/     unit, contract, fixture, and browser coverage
```

The package lives under `src/` so the checkout can never shadow an installed
release and packaging stays isolated. `tests/__init__.py` prepends `src` to
`sys.path`, which preserves direct, dependency-free test execution from a
source checkout. Standard build and project entry files stay at the root:
`README.md` is the human entry point and `AGENTS.md` the entry point AI coding
agents read by convention, pointing at the governed documents rather than
repeating them. Local agent configuration, caches, build output, and
dependency-solver state are not
repository structure. [The documentation portal](README.md) owns the audience
map and update triggers. [ADR-0025](adr/0025-src-package-layout.md) records the
`src/` migration; [ADR-0019](adr/0019-repository-and-documentation-governance.md)
still owns documentation governance and supersedes the earlier layout decision
in [ADR-0001](adr/0001-repository-layout.md).

## Maintainability boundary

Every module above roughly 800 lines has an executable line ceiling; the
ceilings are a ratchet, not a target. A change that would cross one extracts a coherent leaf and
lowers the ceiling instead of increasing it. Browser leaves remain dependency-free
classic scripts loaded before `app.js`, expose one frozen namespace/factory, and
consume the authenticated snapshot rather than creating a second API or state
store. `app.js` keeps request transport, notification delivery, routing, the
overview's DOM rendering, and dashboard lifecycle. View leaves build page nodes
through the element factory `app.js` injects and never fetch; their Node tests
use the small element model in `tests/fake_dom.mjs`. Each leaf owns one concern
and is unit-tested in Node by `tests/<leaf>_test.mjs`:

| Leaf | Owns |
|---|---|
| `dashboard-auth.js` | capability ingestion, fragment scrubbing, tab-scoped retention, the token prompt |
| `format.js` | pure numeric, memory, rate, and relative-time formatting; SSE chunk normalization |
| `incident-text.js` | the operator-facing wording for collector failures (the exact probe vocabulary, kept aligned by a repository test), incident conditions, state labels, and evidence |
| `diagnosis-text.js` | the incident dialog's guidance: fixed title, summary, and next steps per condition category, with the first connectivity step chosen by the failure classification |
| `keyed-loader.js` | bounded-backoff loading of one keyed resource: single flight, success-confirmed keys, one 4–30 s retry timer, stale-response rejection |
| `event-stream.js` | one authenticated read of `/api/events`: SSE framing over fetch streaming, and a 35 s idle watchdog that aborts a half-open stream so the dashboard falls back to polling |
| `live-connection.js` | when a stream is open: one at a time while the page is seen or a capacity watch is armed, none otherwise, and the 1.2–30 s reconnect backoff after failed or refused streams |
| `api-contracts.js` | payload contracts: bounded normalizers for snapshot, incidents, inventory, collector, maintenance, group, and topology responses that throw on anything malformed |
| `process-search.js` | NFKC term normalization, bounded process/GPU matching, ranking and memory ordering |
| `process-inventory.js` | selected-server process listing and truthful empty-state copy for unavailable samples |
| `gpu-tasks.js` | entry point, environment, footprint, and per-card summary projections of a GPU process |
| `capacity-match.js` | ranking same-host, same-model GPU candidates against a demand |
| `capacity-watch.js` | the durable watch, its armed/notified edge, cooldown, and presented text |
| `csv-export.js` | CSV cell escaping (including formula-injection defense) and row building |
| `update-pill.js` | release-currency polling cadence, pill state, and the fixed apply action |
| `attention-groups.js` | shared-cause grouping for the attention panel: configured-path and fleet-wide simultaneous-loss correlations, shared storage devices, each marking the conditions it explains |
| `attention.js` | the attention panel's decisions: which active conditions a host contributes, per-host issues after the shared-cause groups, and ranking |
| `background-asset.js` | the custom background: IndexedDB storage of one asset, container sniffing that refuses animated or mislabelled files, size and dimension caps, and the WebP quality bisection and shrink loop, over injected browser primitives |
| `owner-usage.js` | the usage page's owner projections: the current per-owner aggregation over online hosts (offline hosts counted and excluded, one PID across a host's GPUs counted once, unknown VRAM disclosed), and the usage bill's wording: GPU-hours unit, retention and `partialGpus` caveats, kinds, idle share; the usage summary names the history source, its coverage, and the per-day split |
| `preferences.js` | the versioned display-preference record: allowed values, field-by-field validation, the version 1 migration, and storage failures that never block rendering |
| `fleet-state.js` | GPU activity states consistent with `stats.busyGpus` and the 256 MiB holder rule, the five-state fleet breakdown, and storage totals that count shared volumes once |
| `use-check.js` | the host USE table: utilization, saturation, and error cells per resource against the snapshot thresholds |
| `gpu-jobs.js` | folding GPU processes into jobs (scheduler id, or owner, program, host, and start), their state, filtering, and ordering |
| `alert-noise.js` | openings per hour from `/api/brief` judged against the alarm-rate guideline, and the most frequent recurring conditions |
| `self-check.js` | reconciling browser-derived numbers with `stats` and `/api/capacity`, WCAG contrast arithmetic, and the layout check |
| `command-palette.js` | ranking pages, hosts, owners, and programs for a query and recognizing a GPU demand |
| `palette-view.js` | the palette result list, arrow-key selection, and Enter to run |
| `trend-charts.js` | sparklines for live history, hourly report series with visible gaps, the report memory share, and the wide busy-share chart |
| `usage-view.js` | the usage page's owner cards, bill cards, and fleet busy share with per-host busy GPU-hours |
| `jobs-view.js` | the jobs table rows and their state labels |
| `alerts-view.js` | alert rows by handling tab, the noise card, and the maintenance list |
| `topology-view.js` | the connection-topology tree, built once per revision and refreshed with live host state |
| `inventory-forms.js` | monitored-node settings: each host's row (badges and actions), its group form, and its maintenance-window form with the draft that survives list rebuilds |

A repository test compares the leaf directory with the static route table, the
`index.html` script order, and `tests/<leaf>_test.mjs`, so a new leaf cannot be
half-registered. Python extraction must keep each lock-owned invariant inside
one module.

[ADR-0021](adr/0021-incremental-module-boundaries.md) compares immediate splitting,
incremental leaf extraction, and adding a build/registry layer. It selects the
incremental boundary and records the first extraction: bounded process search.
