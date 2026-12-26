# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## [Unreleased]

### Added

- The dashboard has five pages, each answering one question: the overview,
  find GPUs (`#/find`), jobs (`#/jobs`), alerts (`#/alerts`), and usage
  (`#/usage`). The links sit in a compact header; `#<host>` still opens one
  host on the overview.
- The jobs page folds GPU processes into launches: one row per scheduler job,
  or per owner, program, host, and start time, with the GPUs used, memory held,
  mean GPU utilization, run time, and whether the job computes, idles on held
  memory, holds only a few MiB, or sits on an offline host. "Mine" filters by
  the owner chosen under Settings › Display.
- The alerts page splits active conditions into open, acknowledged, and
  silenced, lists recent state changes, and shows alert noise from
  `GET /api/brief`: openings per hour against the ANSI/ISA-18.2 guideline of
  about six, and the conditions that open most often, each with a shortcut to
  its host's maintenance window.
- The usage page puts the occupancy bill, fleet busy share per hour from
  `GET /api/reports/utilization`, busy GPU-hours per host, and current owners
  under one window selector, so every panel covers the same hours. Without
  history persistence the busy-share panel says so instead of drawing nothing.
- A host's view adds a USE table (utilization, saturation, and errors for CPU,
  memory, disk, network, and GPU, with "—" for what the probe does not
  collect) and, with history persistence, 7-day busy-share and memory charts.
- Settings › Self-check recomputes GPUs online and computing, online servers,
  GPU memory, mean CPU, active and critical incidents, and idle capacity in the
  browser and compares each with the snapshot `stats` or `GET /api/capacity`,
  then measures every text color against WCAG 2.1 AA.
- A command palette (Ctrl+K or ⌘K) jumps to pages, hosts, owners, and
  programs, and turns "找 2 张 80G" or "2x80" into a capacity search.
- A matching capacity candidate offers "复制 CUDA_VISIBLE_DEVICES" with its
  lowest-numbered matching devices.
- Settings adds text size, reduced motion, and "follow the system" between the
  carbon and paper styles.

### Changed

- The dashboard uses one layout for every visual style. The styles are carbon
  (the new default), paper, precision, glass, terminal, and ledger; they change
  color, type, corner radius, and material only. The blueprint and studio
  styles are removed, and an accent now re-tints emphasis only, following the
  style unless one is chosen. Every text tier passes WCAG 2.1 AA (4.5:1) on
  every style's page, card, and dialog surfaces.
- Display preferences are stored as `mocop.preferences.v2`. The first load
  migrates a version 1 record, keeping view choices and resetting the visual
  style and accent.
- The GPU summary card counts five states: computing (exactly the server's
  `busyGpus`), occupied (a process holds at least 256 MiB below the busy
  threshold), free, no reading, and offline. A desktop helper or codec probe
  holding a few MiB no longer marks a card as occupied in the card, the GPU
  table, the "idle" filter, or the heatmap, which labels free cards "空闲".
- The fleet disk tile counts local filesystems once per device and names
  shared volumes (NFS, Lustre, GPFS, FUSE) separately. Before, a volume mounted
  on every host was added once per host.
- The heatmap adds a memory-bandwidth mode (`utilization.memory`).
- Settings is a centered dialog with categories: appearance, display,
  monitored nodes, collection, service and data, and self-check.
- The background image status shows only whether a background is set;
  rejection reasons still explain a refused file.
- `GET /api/events` sends each client at most one snapshot per second and
  compresses the stream with gzip when the client accepts it. An open dashboard
  took 2,266 KB per minute on a deployment with eight monitored hosts; replaying
  the same revisions now takes 13 KB. The events keep their format.
- A dashboard in a background tab or a minimized window closes its event stream
  and stops polling. It received every snapshot and kept the probes on the
  viewer cadence as long as the tab existed. It has live data again as soon as
  it is shown. An armed capacity watch keeps the stream, so its notification
  still arrives.

### Fixed

- A history write that violates a SQLite constraint or still exceeds the
  size limit after pruning no longer discards valid writes queued beside it.
  `droppedWrites` counts only the items lost.
- A probe whose connection the server closes before the key exchange retries
  once over a fresh connection within the same probe timeout. Each such drop
  opened a connectivity alert for 30 seconds, although the next connection
  worked. `transportRetried` and `transportRetries` count these retries too.
- Topology discovery keeps a jump host out of the monitored hosts after every
  host behind it was excluded. Only the remaining hosts were asked for their
  routes, so the jump host became an ordinary target and raised connectivity
  alerts.
- `mocop deploy` keeps the overrides of a group whose name is padded in
  `host_groups`, and a dashboard edit keeps the overrides of a host whose
  alias is padded in `hosts`. The loader strips both; the cleanup compared
  them as written and deleted valid overrides.
- A crash while `mocop init`, `mocop deploy`, or `mocop service install`
  writes the configuration or access token no longer blocks the next run.
  They wrote the final path in place, so an interrupted write left a partial
  file that the next run refused as "configuration already exists" or
  "access token must be a private file". Every private file is now synced
  under a temporary name and published in one step.
- `mocop service install` releases its lifecycle lock when it fails and the
  old unit cannot be restored either; the lock stayed held for the life of
  the process.
- Every operator text (maintenance and incident reasons, display names, host
  groups, topology labels, condition keys, excluded mounts, and the `gpu` and
  `model` query parameters) refuses the same invisible characters. U+2028 and
  U+2029 were refused in a maintenance reason but accepted elsewhere.
- A configuration integer of the wrong type says "must be an integer"
  everywhere; some fields reported only their range.
- Persistence status reports when GPU history is paused because the clock
  once jumped ahead by more than the retention. Every GPU sample was refused
  while the next host-history write turned the status healthy again.
- GPU history resumes by itself, at most one hour after the corrected time,
  when the clock jumped ahead by more than the retention. The stored
  retention cutoff returns to the last hour that lost raw samples, so no
  sample is counted twice; it stays after a clock that was set back.
  OPERATIONS.md documents the remaining pauses and the manual reset.
- History persistence keeps reporting "hourly rollups wait for retention to
  free space" until restart. The next successful history write cleared it,
  so status read healthy while every GPU sample was still rejected, and the
  rejected writes said "history database write failed" instead of why.
- Only a full database postpones the hourly rollups. Any other SQLite error
  while creating them (for example a conflicting `gpu_hourly` table) was
  reported as waiting for space and turned GPU sample history off for the
  life of the process. Startup now exits with `Persistence error: cannot
  initialize SQLite history persistence` (exit code 2).
- Rollup pruning keeps the hour that straddles the retention cutoff. A
  `GET /api/reports/utilization` over the full 2,160 h retention always
  lacked its first hour.
- A configuration edit made before the first successful host discovery no
  longer wipes restored state. The scheduler treated "no discovery yet" as an
  empty host list: every restored incident resolved (with a `resolved`
  webhook) and restored history was dropped.
- A configuration edit installs discovery's host groups and topology in the
  same state change. Before, the configured groups were published first and
  the inferred ones a moment later, so a sample in between could be judged
  by the wrong group thresholds.
- Incidents and storage totals use one rule for a shared volume: a shared
  filesystem type (now including `sshfs`), or a `//server/share` or
  `server:/path` device of any type. A full GPFS, BeeGFS, Lustre, or FUSE
  volume now gets one `groupKey` and one attention entry across hosts.
- `GET /api/brief` dates in-memory usage from the timeline's earliest
  retained record, as the dashboard does, instead of claiming the whole
  window.
- `earliestDataAt` in usage is the oldest utilization sample, not the first
  stored one; samples can be stored out of order after a clock step.
- A process whose name starts with `"` no longer blanks its host's process
  view. `nvidia-smi` does not quote CSV fields, and the parser read the quote
  as CSV syntax: the host's process sample failed every cycle, or a quoted
  name swallowed the rows after it. Names are now taken verbatim, including
  quotes and newlines.
- An SSH `Include` glob that matches a directory no longer stops discovery
  of every host; the directory is skipped, as `ssh` itself does.
- A cycle with malformed GPU rows no longer stores its process rows as an
  idle sample. That cleared the forced retry and stretched the next process
  query.
- `mocop doctor` reads `controlmaster true`, the `ssh -G` spelling of
  `ControlMaster yes`, as reuse enabled, and `proxyjump none` as a direct
  route. It lists discovery warnings (`discoveryWarnings` in `--json`), such
  as an alias whose route `ssh -G` could not resolve, and reports why a
  reused connection failed when the cold one succeeded.
- `mocop doctor` no longer reports `staleCode` after an interpreter writes
  bytecode into the installed package, and its per-host time budget now
  counts the `--profile` stage.
- `mocop api` ignores `http_proxy` and the other proxy variables. With one
  set, the request and its `Authorization: Bearer` header went to the proxy
  instead of the local listener.
- An inventory edit no longer deletes valid group overrides. The pruner kept
  only groups of explicit hosts and compared unstripped names, while the
  loader accepts any group in `host_groups`, discovered hosts included.
- With `listen_host` `0.0.0.0` or `::`, the foreground banner and
  `mocop service install` print a loopback URL. The printed
  `http://0.0.0.0:<port>/` was refused by the dashboard's own Host check.
- `listen_host` is stored in canonical form, so `"[::1]"` binds and connects
  as `::1` instead of failing.
- A successful release check clears an earlier "release check failed"
  detail.
- Scoped `incident_overrides` thresholds take the global ranges:
  `disk_min_free_gib` accepts up to 1,048,576 GiB instead of 100.
- Webhook targets under the NAT64 prefix `64:ff9b::/96` are judged by their
  embedded IPv4 address, so a translated loopback or private address no
  longer passes as public.
- Reading the access token no longer blocks forever when a FIFO sits at its
  path; the file is refused as not private.
- Dashboard requests without their own deadline now give up after 20 s. A
  snapshot request stuck on a half-open connection held every recovery
  attempt until the operating system's TCP timeout, because all callers share
  one request.
- The GPU table, the CSV export, and the "busy" and "has free GPUs" server
  filters now use the same activity rule as the summary card. A GPU with no
  utilization reading or no process sample reads "无读数" instead of "空闲",
  and a host whose GPUs all hold memory at 0 % no longer counts as free.
  Missing utilization or memory readings show "—" instead of "0%" and
  "0 MiB".
- On the find page, "复制 CUDA_VISIBLE_DEVICES" follows the requested GPU
  count; after a smaller second request it kept copying the earlier list.
- Changing the usage window while a utilization report loads no longer
  keeps the old window's chart, and an open alerts or usage page now
  refreshes its report every minute instead of only on entry.
- An empty address (Back to `/`) and the 总览 link both return to the
  fleet overview; before, the previous page or the selected host stayed.
  Clicking a resolved transition on the alerts page and "全局查找" from a
  GPU opened from the jobs page now land on the overview.
- The alerts page updates as soon as incidents change, the jobs page's run
  time advances every second, and the update pill shows its failed and busy
  colors again.
- Hidden pages no longer rebuild the overview or fetch its host history on
  every snapshot.

- The snapshot `stats.diskTotalMiB` and `stats.diskUsedMiB` now cover local
  filesystems only. Before, they also included every shared filesystem
  (NFS, Lustre, GPFS, FUSE), once per host that mounts it, so a cluster
  filesystem dominated the total and a volume mounted on several hosts was
  counted several times. On one 10-host deployment, 4,646.5 TiB of the
  4,707.0 TiB total were five shared volumes, against 60.5 TiB of local
  disks. The new `stats.sharedDisks`, `stats.sharedDiskTotalMiB`, and
  `stats.sharedDiskUsedMiB` count each shared volume once, and the dashboard
  self-check compares its own disk totals with these fields.
- Conditions of the `gpu_processes`, `gpu_memory`, and `pressure` categories
  now carry Chinese titles and next steps in the dashboard; they showed the
  server's English diagnosis before.
- Removing a host, through the dashboard, a configuration reload, or SSH
  discovery, now resolves each of its open conditions with a `resolved`
  transition that is persisted and delivered to webhooks. Before, the
  conditions disappeared without a transition, so webhook receivers kept those
  alerts open forever, and the history database kept them open.
- A host whose NVIDIA driver hung no longer collects one stuck `nvidia-smi` per
  probe. Before any NVIDIA command, the fixed script (now `MONITOR_V9`) checks
  `/proc` for an `nvidia-smi` that has stayed in uninterruptible sleep (state D)
  for at least ten seconds without being rescheduled, and then starts none; the
  host stays online with the message `nvidia-smi is stuck in the NVIDIA driver`,
  a GPU availability incident whose diagnosis says to reboot the node, and the
  same skip and warning in `mocop doctor --profile`. Before, SIGKILL could not
  end the stuck processes, so every probe added one more process and one more
  unit of load until the node was rebooted.
- A host with a hung NFS, CIFS, or Lustre mount no longer collects one stuck
  `df` per probe. The same `/proc` check that guards `nvidia-smi` now finds a
  `df` stuck in state D; the script then skips the disk pass and reports
  `DISKS_HUNG`. The host stays online with `system.disks_hung` above 0, a
  critical `disk_availability` condition names the hung filesystem and how to
  release it, and disk usage conditions stay open instead of recovering on the
  empty disk list. `mocop doctor --profile` skips `df` the same way.
- A host whose login shell prints text from `~/.bashrc` or `~/.zshenv` (a
  banner, an environment notice) is collected again. The parser skips up to
  64 such lines before the protocol line; before, every sample from that host
  failed as an unknown protocol version.
- Integer query parameters (`limit`, `hours`) accept only ASCII digits. Before,
  `1_0`, surrounding spaces, a `+` sign, and full-width digits were read as
  numbers, unlike the documented contract.
- While a legacy history database waits for space to create its metadata or
  hourly rollups, only the incident and GPU writes it cannot store are
  dropped. Before, any such write failed the whole write batch, so host
  history queued beside it was lost too.
- With history persistence, an incident action whose generation resolved before
  a restart no longer binds to the first new occurrence of that condition after
  the restart. Before, such a recurrence started out silenced or acknowledged.
- `POST /api/update/apply` now answers `409` while the service restarts into
  an installed update, instead of starting a second reinstall that systemd
  would stop half-way when the old process exits.
- An SSH banner timeout (`Connection timed out during banner exchange`) now
  reports `SSH connection closed during key exchange` with the sshd-load
  guidance, instead of `SSH connection timed out`, whose routing and firewall
  advice does not apply once the TCP connection was accepted.
- The fixed script no longer uses POSIX character classes such as
  `[[:space:]]` in awk. mawk 1.3.3, the default awk on Ubuntu 18.04 and
  Debian 10, reads `[[:space:]]` as a set of letters followed by a literal
  `]`, so those hosts reported no disks and did not strip control characters
  from hostnames and workload labels.
- The incident dialog shows Chinese guidance for GPU availability conditions,
  including the reboot instruction for a hung NVIDIA driver, instead of the
  server's English text.
- A webhook delivery that waits in the queue while other hosts produce more
  than 1,024 transitions (a receiver outage, or an endpoint subscribed to only
  some states) is still delivered. Before, the service forgot which host
  incarnation the event belonged to and withdrew it as suppressed. An event is
  now withdrawn only when its host was removed after the event.
- Incident transition ids (`eventId`, the webhook idempotency key) no longer
  repeat after a restart. Before, a service without history persistence
  numbered from 1 after every restart, so a receiver that deduplicated on
  `eventId` dropped the new run's alerts. A starting service now numbers from
  the larger of the last persisted id + 1 and the Unix time in milliseconds
  ([ADR-0034](adr/0034-event-ids-unique-across-restarts.md)).
- `GET /api/brief` and `mocop brief` no longer fail with an error when an
  owner's GPU usage has no classified utilization samples, for example in the
  first minute after a start or at a cadence slower than 60 seconds. Such an
  owner reports `idleSharePct: null`, and hours without utilization samples are
  left out of `busySharePct`.
- A resource condition whose readings alternate around its critical line now
  opens at warning once the readings meet the cycle count and duration floor.
  Previously each severity change restarted confirmation, so such a condition
  never opened. It escalates once critical readings alone meet both.
- After a restart with history persistence, an incident action bound to an
  earlier generation of a condition no longer silences or acknowledges the
  restored newer generation at the first live sample.
- `GET /api/usage` no longer fails when two samples of one GPU share a second
  and only one of them reports utilization. The later sample of that second
  classifies the following segment, matching the row the history database keeps.
- Configuration values of the wrong JSON type for `workloads.mode`,
  `ssh_discovery.mode`, `updates.mode`, and `incident_actions[].action`, and
  integers too large for a float in `incidents` durations or
  `ssh_discovery.resolve_timeout_seconds`, are now rejected as configuration
  errors. Before, `mocop config check --json` and startup failed with a
  traceback instead of the documented refusal.
- A write body nested deeper than the JSON decoder's recursion limit now
  answers `400 INVALID_JSON`; before, Python 3.10 and 3.11 dropped the
  connection without a response.
- `mocop api` refuses a target containing spaces, control characters, or
  non-ASCII text with `INVALID_TARGET` and exit code 2; percent-encode them
  instead. Before, the command failed with a traceback.
- `mocop api` and `mocop brief` reject a `--timeout` that is not above 0 and
  at most 3600 seconds as a usage error. Before, a negative, non-finite, or
  huge value failed with a traceback, and 0 was reported as an unreachable
  service.
- The dashboard aborts an event stream that delivers no byte for 35 seconds
  and falls back to polling, then reconnects. Before, a half-open connection
  (a sleeping laptop, a dropped NAT flow) kept the status at 实时连接 forever
  while data refreshed only through the 16-second snapshot poll.
- A dashboard refused at the 16-stream limit retries the event stream after
  1.2 s, doubling to at most 30 s. Before, it retried every 1.2 s, each time
  with an extra snapshot request, for as long as the limit held.
- Public requests with the dashboard marker no longer enable attended collection.
- Webhooks withdrawn before delivery (silenced, recovered, in maintenance, or
  host removed) now count as suppressed deliveries, preserving the dropped
  count and last delivery error.
- Self-update apply refreshes release metadata before downloading, installing a
  newly published release and refusing a withdrawn release with nothing newer.

- Reloaded host exclusions now take effect even when SSH discovery fails.
- Shutdown keeps completed probe results and returns without waiting for probes
  or topology discovery still running, while cancelling owned child processes.
- Expired topology discovery refreshes no longer delay collection or scheduling
  from the last accepted discovery inventory.
- Foreground and managed configuration readers reject FIFO paths without
  waiting for a writer.

- Collection deadlines now include script delivery to clients that stop reading
  stdin. CPU totals count guest time once, and disk capacity includes sources
  and mount points containing spaces.
- SSH topology discovery skips ProxyCommand option arguments when identifying
  hops, while preserving destinations and ProxyJump chains. It also applies
  options after the destination and honors the first ProxyJump value, including
  `none`. Conflicting `-J` commands remain unresolved routes.

- Failed SQLite index creation now logs a warning while existing metadata tables
  stay in use. Retention preserves expired GPU memory maxima at the size cap,
  so replacement after a restart cannot lower the hourly maximum incorrectly.

- Unchanged incident criteria now skip SQLite work in the writer's committed
  cache. Startup adds a host/condition index to existing databases so restored
  and changed criteria avoid scanning retained transitions at fleet scale.

- Critical incident criteria now persist when the threshold changes without a
  severity transition. Legacy startup records the GPU expiry cutoff atomically
  with raw expiry, preventing re-admission after a clock rollback. Retention
  preserves resolved sequence markers so expired resolutions cannot resurrect
  earlier critical transitions.

- SQLite history now preserves critical incident thresholds and open generations
  through restart and retention. Legacy critical transitions restore their
  condition's numeric policy line; recovery counters still reset.
- Repeated GPU timestamps replace their hourly contributions. Expired writes
  are rejected even after a clock rollback, and historical aggregate totals
  remain unchanged on upgrade.
- History drop counts include admitted writes lost on writer failure and every
  write in a failed batch. `flush()` reports losses completed before its call
  and acknowledges them only when the barrier completes.

- Resource incidents now respect the duration floor even with a one-sample
  opening count. Unavailable ECC measurements freeze recovery of an open ECC
  incident on a present GPU, and samples older than an incident's opening
  cannot advance its recovery.
- The selected-server view now keeps its process inventory above the GPU list,
  labels low-utilization GPUs that still have active processes, reports when a
  process sample is unavailable, refreshes process labels when workload
  identity changes, and aligns fleet and selected-server GPU table headers
  with their data columns. Cached process samples now say that they are
  reused, empty GPU filters offer a one-click reset, and dashboard section
  labels describe their content in Chinese.

## [0.13.0] - 2026-09-20

### Added

- Hysteresis for numeric conditions: `incidents.recovery_margin` (default 5).
  An open condition stays open until its reading falls the margin below the
  threshold that opened it, and a critical one stays critical until it falls
  the margin below the critical line; readings inside the band carry
  `belowThreshold: true` in `GET /api/incidents` and webhook events and read
  回落中 on the dashboard. They hold an open condition but never open or
  confirm one, so a dip also breaks a confirmation streak. On the live fleet
  one GPU's VRAM at 90% ± 5 crossed the line 216 times in six hours without
  ever falling under 85%, and `gpu_memory` alone produced 241 of the day's
  352 openings; each such reading is now one incident. The idle-VRAM
  condition applies the margin to both sides of its claim.
- A situation brief: `GET /api/brief?hours=N` and `mocop brief [--hours N]
  [--json]`. The operator's morning scan as one document, in reading order:
  fleet status by the dashboard's badge rule; the actionable conditions worst
  first with their correlations, conditions on one network filesystem
  collapsed into a single entry across its hosts; openings, recoveries, and
  escalations over the window with the conditions that opened three or more
  times (on the live fleet this named one VRAM alert that had flapped 39
  times in a day); idle GPUs by host from the capacity matcher; per-owner
  GPU-hours with the share their reservation sat idle, flagging owners idle
  at least half the window across a working day of GPU-hours; and the hosts
  inside maintenance windows. Every number comes from a projection the
  dashboard already shows, so the brief cannot disagree with the screen, and
  the transition feed's coverage is reported (`coveredFromAt`) rather than a
  partial count being presented as a total. `GET /api/incidents` now carries
  `eventCapacity`, the size of its transition ring.
- Optional `authentication: "none"` for direct dashboard and API access without
  a token. New tabs and reloads open immediately; CLI and service lifecycle
  commands support the same mode. Bearer authentication remains the default.
  Direct access grants the operator role to every reachable client while
  retaining Host, Origin, Fetch Metadata, and request validation.

### Fixed

- The header's last-sync label no longer collapses to a one-character
  column around 800 px. Flex shrink was squeezing `.sync-time` to ~11 px,
  so CJK wrapped glyph-by-glyph; the control now keeps its width, and the
  header wraps as a row before that width. Remaining `10px` type uses
  `--text-xs`, so compact density actually reaches the GPU table and
  filters.
- `flush()` on the history writer reports a dropped write even when the
  write and the flush barrier landed in different batches. The writer
  batches whatever is queued when it wakes, so a write could be processed
  (and dropped) alone and the barrier that followed it committed trivially;
  the barrier now answers from the drop counter. This was the intermittent
  CI failure of the prune-failure test on Python 3.10.
- A single failed probe no longer closes a host's whole GPU process
  inventory. On a live deployment behind an SSH relay, every transient
  failure emitted a hidden `stopped` for each process, re-seeded them all a
  few seconds later, reset every `first_seen_at` (the dashboard's observed
  runtime), and flooded the retained timeline with these pairs. The inventory
  now follows the same staleness definition as the rest of a host's data: it
  is kept as a blind spot until the host has failed for
  `collection_stale_cycles` consecutive cycles, then closed at its last
  confirmed sample. A real process change across a shorter gap is attributed
  to the first sample after it. The usage rollup counts a failing host's live
  processes only up to that last confirmed sample, so a blind gap is never
  billed as occupancy.
- `/api/usage` no longer loses the occupancy of runs whose `started` edge has
  left the retained event window. On a live deployment a 24-hour report
  dropped 644 records, 592 of them orphan `stopped` events from GPUs that
  churn hundreds of processes a day (the restore keeps the last 500
  transitions per device). Every transition now carries `firstSeenAt`, this
  monitor's first observation of the process on the device — a genuine
  GPU-occupancy observation, unlike the process start time — so an orphan
  stop is a complete run on its own; the value rides inside the existing
  `workload_json` column, keeping the process table's nine-column contract,
  and the dashboard's GPU timeline states how long each finished run held
  the device.
- `/api/usage` reports `partialGpus`: the devices whose retained transition
  timeline is full yet begins inside the requested window, so their occupancy
  before that point is missing from the totals. `earliestDataAt` alone could
  not show this because it is the earliest record across all devices, and a
  quiet device made a report look complete while a busy one's timeline
  reached back only an hour; the dashboard's owner summary names the count.
- Incidents that were open when the service stopped resume their generation
  at startup instead of opening again. A live deployment had re-emitted
  `opened` for every persisting condition after each restart — 17 per restart
  for 14 full filesystems and 3 unreachable hosts — which duplicated webhook
  deliveries, reset `firstObservedAt`, and filled the transition log with
  restart noise. With history persistence, each condition's latest persisted
  transition (read across the whole retained table, not just the display
  window) decides whether it was open, its last `opened` supplies
  `firstObservedAt`, the first live sample confirms or recovers it under the
  usual rules, bound acknowledgements keep applying, and webhook workers are
  primed so the eventual `resolved` still pairs with the `opened` an earlier
  process delivered.
- The startup `VACUUM` that returns expired pages is best-effort: when it
  cannot run (typically a full disk, since it needs temporary space up to the
  file's size) the service starts anyway, reclaims what the bounded online
  path can, and leaves the condition to the persistence status it already
  reports, instead of refusing to start over it.
- The README and the API reference no longer describe a `no_nvidia_smi` host
  status: `servers[].status` is `pending`, `online`, `unreachable`, or
  `error`, and a host without `nvidia-smi` is `online` with the message
  `nvidia-smi is unavailable` and an empty `gpus` array, as the probe test
  has always pinned. The Chinese README gains the same sentence.
- The attention panel marks a resource condition whose host is not online
  with `（离线前）`: the service keeps such conditions open across failed
  probes, so their figures date from the last successful sample. On a live
  deployment a node unreachable for 533 consecutive probes was listed with
  three VRAM figures that were two days old and read as current.
- A GPU that vanishes from an online host (an XID fault or a bus drop takes
  the device out of `nvidia-smi`) now closes its confirmed process occupancy
  at the last process sample, the way a failed process query already did.
  The rollup previously had to drop that occupancy as an unanchorable start,
  undercounting the owner and raising `droppedRecords`.
- Restored process starts on a host that is unreachable across a restart are
  closed once that host turns stale. Reconciliation of the transitions read
  from the history file waited for the device's first live process sample; a
  host that was already down when the service restarted and stayed down never
  delivered one, so a run confirmed up to the shutdown was dropped from
  `/api/usage` as an unanchorable start and its `started` lingered in the
  timeline until it fell out of the ring. Staleness — `collection_stale_cycles`
  consecutive failures — now closes such starts hidden at the device's last
  restored GPU sample, where observation ended, and an online host whose GPU
  list no longer contains the device closes them the same way; a device that
  is observed but skips a process sample still waits for its live table. The
  pure transition arithmetic (`process_transitions.py`) left `service.py` so
  this fits under the ratchet, and the ceiling dropped from 2175 to 2150.
- A process seeded and closed in the same second no longer comes back from
  the history file as an open start. The process table has no sequence
  column, and the restore ordered every same-second `stopped` before the
  `started`, which is right for a reused PID (the collector emits
  stop-then-start) but inverted the zero-length run a host leaves when it
  answers one sample and then goes stale. On a live deployment the two
  unreachable hosts' "orphan" starts were all 28 such pairs, and on online
  hosts a phantom start paired with the next re-seed of the same PID into a
  run across the blind gap: replaying the live file through the store, a
  48-hour rollup went from 698 dropped records and 1502 GPU-hours to 249 and
  1394. The restore now uses the one distinction the collector guarantees —
  a PID reuse carries two different workload start times — and orders every
  other same-second pair start-then-stop.
- The history writer prunes expired records once per minute while idle, as
  documented, instead of on every 100 ms wake-up. The short queue timeout
  exists so `close()` is answered promptly; treating it as the prune cadence
  ran the four retention deletes and the bounded page reclaim about ten times
  a second on an idle deployment (0.15 % of a core on a 386 MB file — cheap in
  steady state, but 600 times the intended reclaim rate while a backlog
  drained).
- A history writer that has stopped (it could not open the database, or a
  corrupt internal record ended it) keeps that cause in the persistence
  status. Producers used to keep queueing behind the dead thread until the
  4096 slots ran out and then overwrite `lastError` with `history write queue
  is full`, so the status suggested back-pressure where the writer had in
  fact stopped; writes are now counted as dropped immediately and the writer's
  own message stands. The writer's failure paths — open failure, crash,
  prune failure, and a full disk whose recovery prune also fails — are under
  test for the first time.

### Changed

- Dashboard design pass against published dark-UI practice (Linear's
  luminance-stacked system, WCAG 2.2 AA, the data-dense dashboard
  guidance): every corner radius comes from one eight-step scale
  (`--radius-2xs` … `--radius-pill`) instead of twenty distinct values, so
  controls of one height share a corner; the two secondary text tiers pass
  4.5:1 on every static surface of all six visual styles (the default
  `--muted-2` sat at 2.6:1, studio at 2.8:1), which a repository test now
  computes from the tokens, resolving `color-mix` and translucent surfaces;
  keyboard focus wears a two-layer ring (2 px at 55 % plus 5 px at 22 %)
  that reads on dark surfaces where the former 3 px 18 % ring did not, and
  the browser smoke presses a real Tab to check it; the network card's two
  rates stack instead of colliding when a reading is wide. No dependency,
  build step, or new style.
- Dashboard legibility and small-screen layout. Secondary text no longer
  uses 7, 8, or 9 px sizes (146 declarations, below what CJK text needs at
  desk distance): it goes through a `--text-2xs/--text-xs/--text-sm` scale of
  9/10/10.5 px, and the compact density alone dials the scale back down. On
  narrow screens the header wraps its controls beneath a one-line title and
  a truncated one-line kicker instead of squeezing the title into three
  lines (135 px → 94 px of header at 390 px). Summary cards place their
  progress bar in normal flow beneath the footnote, so no visual style can
  push the footnote under the bar (the glass style did). The first card is
  titled 节点健康 rather than 节点可用性, because its badge reports fleet
  health, not availability. Attention items carry their severity as a left
  bar and dot, with the text badge kept for assistive technology, freeing
  the line for the message. A repository test keeps literal font sizes at
  or above 9 px, and the browser smoke pins the mobile header geometry.
- Resource conditions must now be sustained by the clock as well as by
  sample count: `incidents.resource_open_seconds` (default 60, range 0–3600)
  is the minimum span the confirming samples must cover before a CPU, memory,
  swap, filesystem, pressure, GPU-memory, temperature, idle-memory, or
  hardware-health condition opens or changes severity. On a live deployment
  polling every five seconds, VRAM spikes of ten to fifteen seconds satisfied
  `resource_open_cycles: 2` and produced 43 `gpu_memory` incidents in five
  hours, 42 of them shorter than ten minutes and most resolved within twenty
  seconds. The idle-VRAM condition gets its own floor,
  `incidents.gpu_idle_memory_seconds` (default 300), because the same
  deployment logged sixteen two-minute `gpu_idle_memory` incidents from
  checkpoint and evaluation pauses. Connectivity and GPU-availability
  conditions still open immediately; set either floor to `0` to confirm by
  cycles alone as before.
- Seven modules crossed their line ceilings during this round and were split
  along existing seams instead: the struct-packed history records moved from
  `service.py` into `telemetry_points.py`, the bounded HTTPS delivery
  transport (pinned DNS, SSRF guards) from `notifications.py` into
  `webhook_transport.py`, the telemetry-domain rules from `incidents.py` into
  `incident_domains.py`, and the SQLite DDL and row contracts from
  `persistence.py` into `persistence_schema.py`; the duration floor then
  pushed two more over, so the incident vocabulary (`incident_types.py`) left
  `incidents.py` and the integration section parsers
  (`config_integrations.py`) left `config_loader.py`, the maintenance window
  type (`maintenance.py`) left `config.py`, the restore path
  (`persistence_restore.py`) left `persistence.py`, occupancy pairing
  (`occupancy.py`) left `usage.py`, and the snapshot's fleet totals
  (`fleet_stats.py`) left `service.py`. Every ceiling ratchets down.
- A connectivity incident's `diagnosis.nextSteps` (and the dashboard's
  incident dialog) now open with the step that follows from the failure
  classification — check the jump host's forwarding, the node's `sshd`
  load or a ban, `known_hosts`, `authorized_keys`, DNS, routing — ahead of the
  generic batch-mode check; unclassified failures keep the generic guidance.
  The dashboard's dialog guidance moved from `incident-text.js` into its own
  leaf, `diagnosis-text.js`.
- Every module above roughly 800 lines now sits under the line-budget
  ratchet (`persistence.py`, `doctor.py`, `__main__.py`, `incidents.py`, and
  `notifications.py` join it), so growth anywhere in the core has to come
  with an extraction.
- The owners dialog's aggregation and the usage bill's wording left `app.js`
  (seven lines under its ceiling) for the `owner-usage.js` leaf with a Node
  contract test; `app.js`'s ceiling ratchets from 5850 to 5770 lines.

### Added

- The dashboard's owners dialog bills usage from `GET /api/reports/usage`
  when history persistence is on — complete over the retained window instead
  of capped per device — and falls back to the in-memory rollup only when the
  service answers `HISTORY_UNAVAILABLE`. The summary names the source and its
  coverage, and a per-day strip shows the split the report carries.
- `mocop api PATH --data JSON` performs writer-tier POSTs from the monitor
  host — maintenance windows, incident acknowledgements and silences, host
  add/remove, collector settings, manual probes, restart, and update — so an
  agent or operator can act on what the read routes show without a browser.
  The client presents the listener's own loopback origin and the same-origin
  marker exactly as the dashboard does, the server validates the body against
  the manifest as always, a writer route without `--data` is refused
  (`BODY_REQUIRED`, so nothing restarts by accident), `--data` on a read route
  is refused (`METHOD_NOT_ALLOWED`), and reader routes stay `DASHBOARD_ONLY`
  because their marker on a read changes the collection cadence. Possession
  of the private capability file is the authority, as it already was.
- Long-window reports from the history database. `GET /api/reports/usage`
  pairs every retained process transition (no per-device cap, so
  `partialGpus` is always zero and owner GPU-hours are exact over the raw
  retention), classifies idle occupancy from hourly rollups, and adds a
  per-day split; `GET /api/reports/utilization` gives hourly busy share,
  utilization and memory per host or per device over up to 90 days. The
  rollups (`gpu_hourly`) are maintained by the writer in the same
  transaction as the raw samples and backfilled at startup from the raw
  table in well under a second per million rows; a database at its size cap
  keeps starting as before and the rollups wait for retention to free space.
  Both endpoints answer `503 HISTORY_UNAVAILABLE` without persistence, and
  the usage-accounting playbook points long windows at them. The work split
  six modules along existing seams to stay under their ceilings:
  `api_describe.py`, `persistence_api.py`, `persistence_rollups.py`,
  `persistence_transitions.py`, `usage_views.py`, and `reports.py`; the
  GET dispatcher in `web.py` became a table.
- `GET /api/incidents` correlations gain a `simultaneous_connectivity_loss`
  kind: when at least three hosts and half of the monitored fleet lose
  connectivity within 120 seconds of each other, one fleet-wide correlation
  (`anchor: null`) says the monitor's own uplink or a shared relay is the
  likely cause, instead of leaving N unrelated-looking connectivity incidents.
  It needs no topology configuration, subsumes configured-path groups inside
  it, rides along in webhook payloads like the existing kind, and the
  dashboard's attention panel lists it first as "疑似监控端链路故障". The
  grouping logic moved from `attention.js` into an `attention-groups.js`
  leaf.
- Maintenance windows can recur daily: `recurrence: {daily: true, start,
  duration_minutes}` (duration strictly below one day) beside the existing
  weekly form. A fleet reached through a link that degrades at the same hour
  every evening — a home uplink whose relay reconnects nightly — can silence
  the hosts behind it for that span instead of alerting every night. Window
  objects in `/api/snapshot` and `/api/inventory` carry `cadence`
  (`weekly` or `daily`) beside `recurring`, the dashboard labels the plan
  badge accordingly, and the dashboard's inventory contract accepts the key.
- Two SSH failures that a fleet behind a bastion sees often now have their own
  sanitized classification instead of the generic `SSH connection failed`:
  `SSH jump host could not reach the target` (the `ProxyJump`/`ProxyCommand`
  host refused or could not open the forward) and `SSH connection closed
  during key exchange` (the peer closed or reset the connection before the
  banner or key exchange completed). A live deployment had shown the generic
  message for three hosts across 180 consecutive probes; the root cause was
  the jump host every time.
- `servers[].message` is a published vocabulary: `GET /api/meta` lists every
  string it can hold as `serverMessages` (exact strings plus the two prefixes
  that end in an exit status), the API reference tabulates each with its
  meaning, and the repository test that already kept the probe and the
  dashboard translations aligned now holds the manifest and the reference
  table to the same set. The SSH failure classification and the stale-multiplex
  retry rules moved from `probe.py` into `ssh_failures.py`, the module that
  owns that vocabulary's emit sites.
- The API reference specifies the webhook receiver contract — request headers,
  the HMAC-SHA256 signature over the raw body, the JSON body with its `event`
  and `correlation` shapes, the test delivery marker, and the retry, throttle,
  and suppression rules — and a repository test keeps the documented example
  body's keys equal to what the delivery code sends.
- An agent playbook for `/api/usage` in the API reference: how to bound
  `hours`, read `earliestDataAt` against `sinceAt`, `partialGpus`, and
  `droppedRecords`, quote `idleShare` with its `sampledSeconds` basis (on a
  live deployment about one hour of samples against days of occupancy), and
  when `owner` can be attributed at all; `AGENTS.md` points at it.
- Three decision records for this round's architectural choices:
  [ADR-0027](adr/0027-restored-incident-generations.md) (incident generations
  resume from each condition's latest persisted transition, webhook workers
  primed with the restored keys), [ADR-0028](adr/0028-duration-floor-for-resource-conditions.md)
  (the wall-clock confirmation floor beside the cycle count), and
  [ADR-0029](adr/0029-process-inventory-observation-gaps.md) (the process
  inventory as a blind spot until `collection_stale_cycles`, self-anchored
  stops through `firstSeenAt`, `partialGpus`), each with the rejected
  alternatives and the live figures that motivated them.
- The self-update worker's `uv` install path — the one a `uv tool install`
  deployment takes, since those environments have no `pip` — and every
  refusal of the update state machine are under test (`updates.py` coverage
  76% → 90%), and a governance test proves every routed dashboard asset is
  shipped by the wheel's package-data globs.

## [0.12.0] - 2026-09-06

### Added

- GPU task rows now lead with the real entry point instead of a bare
  interpreter name: when argv0 is `python`, `torchrun`, `bash` or another
  generic launcher, the module after `-m` or the first script argument
  becomes the row title, with the interpreter and the detected Python
  environment (conda env, project venv, uv tool, poetry virtualenv) shown
  as chips. The fleet-wide program search, the per-card top-process label
  and the name sort follow the same display name.
- The workload identity pass now also reports each PID's host-side
  footprint — cumulative CPU seconds and resident memory from the same
  `/proc` reads it already performs — and the task row renders it as
  "CPU 均值 N 核 · 主机内存 N GiB", so a stalled data loader is visible
  without shelling into the node. Snapshot `workload` objects gain
  `cpu_seconds` and `rss_mib` (both nullable).
- The truncated command line in a task row expands in place on click
  instead of requiring copy-and-paste to read the training config.
- `mocop deploy --help`, `mocop migrate --help`, and `mocop service --help`
  now describe every flag and action, and help output names the program
  `mocop` instead of `__main__.py`. The operations runbook gained a command,
  flag, and exit-code reference (`0`, `1`, `2`, `75`).
- `GET /api/meta` is now a complete machine-readable contract: every GET
  route lists its accepted `query` parameters with type, bounds, and default,
  every write lists its `body` field schema and `bodyLimitBytes`, every route
  names its `responseType`, and the document also publishes `conventions`,
  writer requirements, the error-code catalog, and a `documentation` URL for
  the running release. The manifest is generated from the same declarative
  table (`api_manifest.py`) the handlers validate against, replacing five
  hand-written query parsers.
- `mocop --version` prints the package version. `init`, `deploy`, `migrate`,
  and every `service` action accept `--json` and write one `{ok, code?, ...}`
  document, matching `config check --json` and `doctor --json`. Refusals stay
  on that envelope so an agent never has to parse English from stderr.
- `mocop api PATH` asks the running service any public or authenticated GET
  question from the monitor host without knowing the listen address, the
  capability file, or the Bearer header: both come from the configuration
  directory, the response body is written to stdout unchanged (`/api/events`
  streams until interrupted), and the exit code follows the CLI table (`0` for
  a 2xx, `1` for any other status or an unreachable service, `2` for usage or
  configuration problems) with a JSON `{error, code}` envelope on every
  failure. Reader and writer routes are refused with `DASHBOARD_ONLY` because
  their marker header and same-origin checks belong to the dashboard.
- `GET /api/meta` capabilities now include `updateSupported`. Excess
  connections answer `503 CONNECTION_LIMIT` as JSON instead of an empty body.
- Error envelopes carry `field` whenever exactly one query parameter or body
  field is at fault — an unknown parameter's name, a malformed or out-of-bounds
  parameter, a wrongly typed or unaccepted body field, and the single-field
  cross checks on maintenance, host-group, and incident-action writes — so an
  agent maps a rejection back to its input without parsing the message.
- `403 AUTHENTICATION_REQUIRED` responses carry a `hint` naming the header to
  send and where the capability file lives, plus the `documentation` URL, so
  an agent can recover from a cold start without out-of-band knowledge.
- `mocop config check --json` writes the validation report as one JSON
  document on stdout (also for a rejected configuration), matching
  `doctor --json`.
- `GET /api/capacity?gpus=N&min_vram_gib=G&model=M` answers the placement
  question from one bounded authenticated call: ranked same-host, same-model
  GPU groups with the available devices, deficit, minimum free VRAM, and the
  maintenance and health exclusions, using exactly the dashboard's matching
  rules. A shared fixture pins the browser leaf and the new `capacity.py` to
  one ranking, and the browser leaf now orders hosts by code point instead of
  the locale so both agree everywhere.
- `tests/gpu_tasks_test.mjs` now runs in CI: the workflow globs every browser
  leaf and contract test instead of maintaining a list that had drifted.
- `AGENTS.md` at the repository root is the entry point AI coding agents read
  by convention: the reading order, the drift tests that enforce each
  contract, the boundaries that must hold, and how to operate a deployment,
  each pointing at the document that owns the detail.

### Changed

- `doctor --json` now includes the local host in `hosts[]` (with
  `local: true`) and adds `ok` alongside the existing `status` field.
  `--once` / `--strict` with a subcommand are rejected as usage errors.
  Inventory payloads must publish `infrastructureHosts` and
  `sshDiscoveryMode`; the dashboard no longer defaults those fields.
- Workload record parsing moved from `probe.py` into a new `workloads.py`
  module, and the GPU task projections moved from `app.js` into the
  `gpu-tasks.js` leaf ([ADR-0021](adr/0021-incremental-module-boundaries.md));
  both budgets ratcheted down. The per-owner GPU occupancy rollup behind
  `GET /api/usage` moved from `StateStore` into a pure `usage.py` module that
  takes a copied timeline and is unit-tested on its own; `service.py`
  ratcheted from 2,725 to 2,425 lines. The test-only
  `parse_linux_resource_payload` wrapper left `probe.py` for the test module,
  and the doctor and the route resolver share one `ssh -G` option resolver in
  `ssh_topology.py` instead of two copies that had already drifted on how a
  bare option line is read. Configuration loading moved out of `config.py`
  into `config_loader.py` (`load_config`, `load_private_config`,
  `resolve_config_path`, and friends), and the single 575-line parser became
  one function per configuration section, run in the same order so every
  error message and its precedence are unchanged; `config.py` keeps the
  schema — limits, typed sections, validators — and ratchets from 1,550 to
  375 lines. The same split applies to the HTTP contract: `api_schema.py`
  owns the query and body field types and the two validators, `api_manifest.py`
  the route tables built from them. The Host, marker, Origin, and Fetch
  Metadata guards for dashboard reads and writes moved from the request
  handler into `hostnames.py` beside the trust policy they enforce.
- The dashboard's payload normalizers (snapshot and incidents envelopes,
  inventory, collector settings, maintenance windows, host groups, topology)
  moved from `app.js` into the `api-contracts.js` leaf, which now has its own
  Node contract test covering every accepted shape and rejection. The host
  trend and per-GPU history loaders, previously two copies of the same
  bounded-backoff state machine spread over sixteen `view` fields, now share
  the `keyed-loader.js` leaf, whose retry, single-flight, and stale-response
  rules are tested with fake timers; selecting another host now also drops a
  pending history retry. The custom-background code (IndexedDB storage,
  container sniffing, size caps, WebP re-encoding) moved into the
  `background-asset.js` leaf over injected browser primitives, so its quality
  bisection and shrink loop are tested in Node for the first time; `format.js`
  gained the contract test the leaf pattern always required, and a repository
  test now checks that every leaf is routed, loaded before `app.js`, and
  tested. The attention panel's decisions — which active conditions a host
  contributes, the shared-path and shared-storage grouping that consumes the
  conditions it explains, per-host issues, and ranking — moved into the
  `attention.js` leaf with a contract test that pins every grouping rule
  previously exercised only through the browser journey. The operator-facing
  wording for collector failures, incident conditions, state labels, evidence
  rows, and diagnosis guidance moved into the `incident-text.js` leaf, and a
  repository test now requires one translation for every failure message the
  probe or collector can emit and no dead translation. The `app.js` ceiling
  ratcheted down to 5,850 lines.
- Every HTTP server instance now requires the Bearer capability: the
  unauthenticated server mode that only tests used is gone, `GET /api/meta`
  no longer reports the constant `authenticationRequired` flag, and the
  dashboard prompts for a missing capability without a `/api/meta` round trip.
- `GET /api/update` now enforces the reader tier its manifest entry always
  advertised (a marker-less request answers `403 UNTRUSTED_ORIGIN`), and a
  test proves every manifested tier against its handler.
- Every GET route whose manifest `query` is empty now answers a query string
  with `400 QUERY_NOT_ALLOWED`; `/api/snapshot`, `/api/events`, `/healthz`,
  and `/readyz` used to ignore one silently while five other routes rejected
  it. The rule is enforced once in the dispatcher from the manifest, and a
  test checks it for every route.
- Every write route now validates its body through the same manifest the
  `/api/meta` `body` schemas are generated from, in one documented order:
  shape and JSON-type problems are `INVALID_SCHEMA`, well-typed values
  outside the published alias grammar, `values`, bounds, or text length are
  `INVALID_SETTINGS`, and only cross-field rules stay in the handlers.
  `POST /api/settings/hosts` and `POST /api/probe` therefore answer an unsafe
  alias or unknown action with `INVALID_SETTINGS` (previously
  `INVALID_SCHEMA`), and a non-integer `durationSeconds` is `INVALID_SCHEMA`
  (previously `INVALID_SETTINGS`). The manifest also publishes the text
  `maximum` of every reason, group, and condition-key field, `nullable` on
  `incidentStartedAt`, the three request-framing codes it had omitted, and
  drops the one-route `500 INTERNAL_ERROR`: a host-group persist failure is
  `503 SERVICE_UNAVAILABLE` like every other configuration write. The
  collector bounds and the dashboard duration set now have one owner
  (`api_manifest.py`) instead of copies in `web.py` and `inventory.py`, and
  `web.py` shrank by 230 lines.
- A managed unit that omits `--access-token-file` now exits `2` with a
  message pointing at `mocop service install` instead of minting a token
  nobody was shown; units generated since 0.9.0 always pass the flag.
- The dashboard search box re-renders only the program-search panel and GPU
  table, and GPU groups are keyed on the rows they show rather than on the
  query text, so typing no longer rebuilds every visible group. Active
  incidents are indexed by host on acceptance; the GPU history, capacity
  candidate, owner, webhook endpoint, and All-servers resource views rebuild
  their DOM only when the data they show changes; and the per-second tick
  compares before it writes and skips cosmetic updates while the tab is hidden.
- Documentation gives each fact one owner: CONTRIBUTING.md owns the quality
  gate list, OPERATIONS.md the systemd unit and pinned install command,
  PERFORMANCE.md the architecture thresholds, API.md the capability rules.
  The architecture table lists every module and browser leaf, QUALITY.md
  re-measures the runtime profile and coverage against the current tree, and
  six ADRs record how later releases changed their decisions.

### Fixed

- The history database now actually shrinks after a bulk expiry. Python's
  `sqlite3` steps `PRAGMA incremental_vacuum` once per `execute()`, so every
  prune since persistence was introduced had returned exactly one page to the
  filesystem. In steady state inserts reuse the freed pages and nothing shows,
  but after a long downtime or a shortened retention the pages stay in the
  file: on a copy of a 438 MB live history where two of its three days had
  expired at once, 79,000 free pages (310 MB) remained, and because the
  startup cap check counts free pages, lowering `persistence.max_bytes` below
  that high-water mark refused to start even though the live data fitted.
  Startup now rebuilds a file that has free pages with `VACUUM` before the cap
  is compared (0.5 s for that copy, which came back at 115 MB), and each
  60-second prune reclaims up to 8 MiB online in a bounded number of pragma
  calls, because CPython 3.11's `sqlite3` frees one page per call regardless
  of how the cursor is consumed.
- Restoring history at startup no longer scans the whole SQLite database: the
  newest points of each host and GPU are read through the tables' primary
  keys instead of a window function that SQLite executed as a full scan plus
  temporary sort. Against a copy of a 476 MB live history (2 million GPU
  points) the restore fell from 2.85 s to 0.4 s with identical results, and
  from 9–18 s on the live host where the writer thread contended for the
  lock; no schema change is involved.
- `mocop service install` could not verify a service publishing the complete
  `/api/meta` manifest: the installer's liveness probe rejected any manifest
  longer than 4 KiB, so installing a build with the complete manifest rolled
  back with `SERVICE_UNHEALTHY`. The cap is now 64 KiB and a test pins the
  real manifest under it with headroom. The verification window also grew from 8 to 60
  seconds, because the service restores its retained history before binding
  and a 476 MB history measured 9–18 s on a loaded host.
- The capacity-watch notification and title marker now fire while the tab is
  in the background. They were evaluated inside the `requestAnimationFrame`
  render, which browsers pause for hidden documents, so the alert the feature
  exists for arrived only when the operator returned to the tab.
- The release pill now starts on the polling recovery path, not only when the
  first snapshot arrives over the live stream.
- The owners dialog shows when its data was last collected instead of a
  static "实时更新" label.
- The incident detail dialog no longer overwrites a reason the operator is
  typing every time a snapshot arrives, and a condition that recovers while
  the dialog is open is shown as resolved with its actions withdrawn instead
  of closing the dialog under the cursor.
- Fleet rail items are valid HTML: the rows inside each `<button>` are now
  phrasing content, so assistive technology no longer has to flatten them.
- Two collector failure messages reached operators in English because the
  dashboard had no translation for them: `Local SSH client could not be
  started` and `nvidia-smi output was malformed`. A stale translation for a
  message the collector no longer emits was removed at the same time.

### Removed

- `GET /api/service` and `POST /api/settings/poll-interval`, deprecated in
  0.9.0. Use the `capabilities` block of `GET /api/meta` and
  `POST /api/settings/collector` (any non-empty subset) instead.
- Dashboard fallbacks for server shapes that cannot occur (older snapshot,
  collector, maintenance, and capability payloads, the native `EventSource`
  transport, browser-side threshold defaults, and the `createImageBitmap`
  and `indexedDB` feature probes), plus unused leaf exports, dead CSS, and
  Python methods, protocol duck-typing, and Linux flag probes with no callers
  or purpose.

## [0.11.0] - 2026-08-25

### Added

- Added an opt-in release-currency pill to the dashboard header
  ([ADR-0026](adr/0026-dashboard-self-update.md)). `updates.mode: "check"`
  polls the hardcoded official repository on a bounded interval and shows
  whether the running release is current; `"self-update"` also enables a
  one-click apply that downloads the release wheel, verifies it against the
  release SHA-256 manifest, installs it with the environment's own pip or
  uv, proves the installed version through the target interpreter, and
  restarts through the supervised-restart path before the page reloads
  itself. The shipped default stays `"off"` with no outbound requests; the
  browser can never name a version, and a failed attempt keeps the running
  version serving with a visible manual-recovery hint
  (`GET /api/update`, `POST /api/update/apply`).

## [0.10.2] - 2026-08-25

### Changed

- Service-install health verification no longer transmits the dashboard
  capability. It confirms liveness with an unauthenticated request the
  service must reject, closing a narrow window where the token could reach a
  process that had bound the loopback port while the real unit crash-looped,
  and it now also flags a service that started without a readable token.
- Webhook status reports `suppressedDeliveries` separately from
  `droppedDeliveries`, so a deliberately withheld recovery (an unpaired
  resolved event, for example inside a maintenance window) no longer inflates
  the failure count or marks an endpoint unhealthy.

### Fixed

- Fixed the generated systemd unit's `EnvironmentFile=` line, which a prior
  change had quoted; systemd treats the whole line as one unquoted path, so
  the quoted form failed the absolute-path check and every install silently
  dropped its webhook credentials. The path is now emitted bare (verified
  with `systemd-analyze`), and paths with spaces load correctly.
- A malformed `nvidia-smi` payload is now treated as unavailable GPU
  telemetry. It previously degraded to an authoritative empty inventory that,
  combined with identity-absence recovery, silently resolved every per-GPU
  hardware incident within two cycles without opening an availability alert.
- Resolved-topology grouping now follows ADR-0022 exactly: only a trailing
  numeric segment (`training-1`/`training-2`) forms an inferred group. Shared
  word prefixes (`paris-web`/`paris-db`) and embedded model numbers
  (`gpu-a100`) no longer group hosts that are not one numbered fleet;
  explicit `host_groups` remain the override.
- `mocop migrate` no longer rejects deploying the monitor onto a machine that
  is already a topology node when the source has no local host; the topology
  collision guard now fires only for an actual local-host rename.
- The dashboard capacity watch reconciles with shared browser storage on
  every evaluation, so a watch stopped or replaced in one tab is no longer
  resurrected or overwritten by another tab. A wall-clock rollback no longer
  freezes its notification cooldown, and a watch on a long (up to 256-char)
  GPU model name now saves instead of failing silently.
- GPU severity escalation now requires consecutive confirmable samples,
  matching incident opening: two critical observations split by a probe-
  failure gap no longer accumulate into an escalation.

## [0.10.1] - 2026-08-25

### Fixed

- One exotic literal `Host` entry in the OpenSSH configuration (an IPv6
  literal, a token carrying `:` or `#`) no longer stops discovery for every
  monitored host: unsafe aliases now leave the candidate set with a visible
  scan warning while explicit hosts stay monitored (ADR-0022).
- Proxy-chain expansion for resolved topology is now iterative, so a
  pathologically deep `ProxyJump` chain can no longer overflow the
  interpreter stack and stop the collector.
- `mocop migrate` now refuses a new local alias that already appears in the
  configured topology with a direct explanation instead of a downstream
  schema error about self-links.
- After the webhook pairing table hits its capacity bound, unpaired
  recoveries are delivered instead of suppressed, so a long-lived incident
  whose pairing record was evicted can still resolve on the receiver.

## [0.10.0] - 2026-08-25

### Added

- Added `mocop deploy` as the fresh-server fast path. After package installation, one
  non-overwriting command configures the current host, enables safe SSH alias/topology
  discovery, creates a fresh capability, and installs and verifies the user service.
- Added non-destructive `mocop migrate` configuration generation for moving the
  monitor to another machine. It rebinds local identity, drops reported machine-bound
  policy, upgrades bounded topology discovery, preserves host admission by default,
  refuses existing targets/copied capabilities, and never copies secrets or history.
- Added opt-in, cached SSH topology discovery from bounded `ssh -G` resolution.
  Effective `ProxyJump` chains and common SSH-backed `ProxyCommand` forms identify
  infrastructure aliases, keep automatically discovered jump hosts out of the probe
  inventory, build the display tree, and group targets by their closest known hop,
  with shared numbered alias prefixes as a fallback for direct targets.
  Explicit inventory, exclusions, groups, and configured topology remain authoritative;
  group metadata may predeclare auto-discovered aliases without authorizing probes;
  raw commands, users, and addresses are never published.
- Added HTTPS-only `trusted_web_hosts` suffix entries (for example,
  `*.preview.example`) for ephemeral Host-rewriting dashboard proxies. Suffix entries
  authorize browser Origin only; exact backend Host validation and Bearer
  authentication remain mandatory.
- Added an explicit dashboard token prompt for bare and forwarded URLs. Submitted
  credentials are retained only after successful API authentication; malformed or
  rejected tokens remain unstored and do not trigger automatic retries.
- Added a capacity watch to the capacity matcher: one saved demand
  (count/model/per-GPU free VRAM) is re-evaluated on every accepted snapshot in
  the browser. The ready edge shows an in-page banner and title marker, sends an
  opt-in browser notification with a 60-second cooldown, re-arms only after the
  demand stops being satisfied, and persists per browser. No new API or SSH
  work is involved.
- Added one-click `ssh <alias>` copy to capacity candidates and the GPU detail
  dialog. The copied command uses the configured OpenSSH alias; display names
  stay presentation-only.

### Changed

- Moved the runtime package to `src/mocop` ([ADR-0025](adr/0025-src-package-layout.md)).
  Package names and wheel contents are unchanged. A source checkout still runs
  tests without installation: `tests/__init__.py` prepends `src` to `sys.path`,
  and discovery now names the repository root (`python3 -m unittest discover
  -s tests -t .`). Contributor commands reference `src/mocop` paths.

### Fixed

- Applied configured host display names consistently across node navigation, resource
  inventory, heatmap, topology, GPU details, search placement, incidents, and alerts.
- Fixed managed-service shutdown when no host-specific probe timeout is configured.
- Kept the `nvidia-smi` fallback query from emitting an empty success line when the
  combined query is unsupported and the base query returns no rows.
- Fixed the collection script for hosts without block devices: an empty
  `/sys/block` glob aborted the system `awk` pass and dropped every core CPU,
  memory, load, network, and I/O row, permanently misreporting a healthy host
  as failed. Exotic mounts (for example FUSE backends reporting `-` capacity),
  a malformed `nvidia-smi` row, and malformed pressure rows now degrade only
  their own section instead of rejecting the whole host sample.
- Restoring SQLite history now drops rows whose required percentage columns are
  NULL (foreign writers or partial corruption) instead of crashing the
  collector on every start until the row was deleted by hand.
- Non-ASCII Bearer credentials now fail closed with the documented 403 instead
  of crashing the comparison and resetting the connection; trusted-host and
  Origin checks now canonicalize the absolute DNS form (trailing dot).
- The generated unit now quotes `EnvironmentFile=` so configuration paths with
  spaces load webhook credentials instead of being silently ignored, and
  service health polling tolerates malformed HTTP responses during startup.
- Resolved incident transitions now always reach the webhook queue, so an
  alert that recovers inside a maintenance window or silence no longer leaves
  the receiver hanging. Opening a condition now requires consecutively
  confirmable samples, so two isolated spikes separated by a probe-failure gap
  can no longer open an incident. Conditions bound to a GPU identity that left
  a fully observed inventory (a replaced card) now recover instead of pinning
  ghost alerts until a restart.
- The dashboard now establishes its event stream and corrects the connection
  badge after recovering from a failed first snapshot, rejects structurally
  broken snapshots before they can freeze rendering, and backs off snapshot
  polling up to 30 seconds during an outage.

## [0.9.0] - 2026-08-16

### Added

- Added process occupancy to the main GPU inventory and reorganized GPU detail as
  a process-first workspace with allocation/attribution/runtime insights,
  owned/unowned filters, owner/workload drill-down, PID/command copy actions, and
  a direct transition into fleet-wide search. Current-results CSV now includes
  aggregate process count, allocation coverage, and freshness without exporting
  process identity. The shared weak-map summary reuses authenticated snapshot data
  and adds no remote command or API surface.
- Added enforceable repository line budgets, release/version drift tests, a
  measured 85% branch-coverage floor, tag-driven GitHub release workflow,
  structured issue/PR intake, and ADR-0021's incremental module boundary.
- Extracted the bounded process-search projection into a dependency-free static
  leaf with an independent Node contract test while preserving the browser path.
- Added a reproducible synthetic runtime/resource profile and a cross-dimensional
  quality assessment covering backend/browser performance, bounded retention,
  lifecycle resources, robustness evidence, scale thresholds, and explicit
  unmeasured boundaries.
- Added global and selected-server GPU process search over the authenticated
  snapshot, including literal matching for command, PID, owner, workload,
  queue, and namespace; results open the exact GPU, preserve focus across live
  refreshes, report stale/unavailable coverage, and remain bounded to 200 DOM
  rows. The per-GPU dialog now filters before its 100-row display cap and adds
  program-name sorting alongside VRAM and runtime.
- Added a private per-install Bearer capability for every telemetry, SSE,
  OpenMetrics, and write route; service and foreground startup print a fragment
  capability URL that the dashboard scrubs immediately and retains in tab-scoped
  session storage for reload-safe operation.
- Added explicit P/A/R/W API access tiers, authenticated curl/SSE/OpenMetrics
  examples, ADR-0017's authentication trade-off, a complete configuration-boundary
  reference, and an upgrade/rollback/uninstall operations runbook.
- Added documentation contract tests for the exact route/tier manifest, stable error
  codes, Bearer examples, configuration fields, and current collection protocol, plus
  an installed-wheel smoke job in CI.
- Added pressure stall telemetry (kernel PSI): the collector reads `/proc/pressure/{cpu,memory,io}` in the existing awk pass, the snapshot carries per-resource `some`/`full` averages under `system.pressure`, the dashboard shows a PSI tile, and `/metrics` exports `mocop_host_pressure_some_ratio` / `mocop_host_pressure_full_ratio`. New `pressure` incidents fire on the memory and I/O `some avg60` windows (`thresholds.psi_memory_some_pct` default 20, `thresholds.psi_io_some_pct` default 30; twice the threshold escalates to critical), catching nodes that stall while utilization still looks normal. Kernels without PSI degrade silently. Protocol bumps to `MONITOR_V8`.
- Added Docker and Podman container attribution to the `auto` workload tier: anchored cgroup segments (`docker-<hex>.scope`, `/docker/<hex>`, `libpod-<hex>.scope`) map GPU processes to `kind: "docker"`/`"podman"` with the runtime's 12-character short container ID, so a busy device points at the container occupying it.
- Added `GET /api/usage`: a per-owner GPU occupancy rollup over a bounded window (1–720 hours) pairing the process timeline with utilization samples — occupancy seconds, classified idle seconds and idle share, hosts, GPUs, and workload kinds per owner, with explicit coverage (`earliestDataAt`) and dropped-record reporting. The workload owners dialog gains a matching usage-window section with a selectable window.
- Added `mocop config check`, which parses and validates the configuration without starting the web server or opening SSH connections and reports the resolved path, host count, subsystem state, and each webhook's environment-variable names with their set/unset status (exit 0 valid, 2 invalid).
- Added `mocop doctor --probe`, which runs one real production collection per alias and reports probe status, latency, GPU and process counts, and workload coverage; it requires live connection tests and conflicts with `--no-connect`.
- Added `mocop --once --strict` for scripts and cron jobs: it exits 1 unless every configured host produced an online sample and lists the failing hosts on stderr.
- Added `thresholds.disk_min_free_gib` (default 5) so filesystem severity reflects absolute headroom, not only percentage: an alerting mount with less free space than that becomes critical even below the percentage-critical mark, while partitions under the warning threshold are never escalated. Disk diagnoses now also carry `freeSpace` and `capacity` evidence in GiB, which previously left percentages as the only triage signal.
- Added a doctor warning when several aliases resolve to the same expanded `ControlPath`, since a shared multiplex socket can attach sessions to the wrong host.
- Added a self-describing `GET /api/meta` endpoint reporting the API version, app version, schema version, capability flags, and the complete endpoint manifest with access tiers.
- Added a stable machine-readable `code` to every API error envelope, JSON 404/405 responses (with an `Allow` header) for API-family paths, and a `Retry-After` header on manual-probe rate limits.
- Added per-endpoint webhook delivery status (health, queue depth, last attempt and success) to the notifications status and the settings page.
- Added weekly maintenance schedule visibility: the settings view lists every configured window with its `active` flag and a recurring badge even outside the active instance, while recurring windows stay editable only through the configuration JSON.
- Added strong `ETag` validators with `If-None-Match` revalidation (304) to the static dashboard assets.
- Added post-install verification to `mocop service install`: it waits for the unit to report active, then prints the dashboard URL and the log-follow command.
- Added optional per-host display names (`host_overrides.<alias>.display_name`) that label the fleet list without changing collection identity.
- Added weekly recurring maintenance windows (`maintenance_windows.<alias>.recurrence` with UTC weekday, start, and duration) that silence actionable alerts during every instance while collection continues; the dashboard badge shows the current instance's end time.
- Added a browser-local "workload owners" view that aggregates current GPU memory, device, host, and process counts per Slurm/Kubernetes/process owner from the existing snapshot without extra requests.
- Added the stale-transport retry flag to per-host trend history points, so link flapping is visible over time and survives optional persistence restarts.
- Added a read-only `mocop doctor` command that verifies non-interactive SSH reachability under the probe transport discipline, reports cold versus multiplexed connection latency, and flags disabled `ControlMaster`, missing or group-accessible control-socket directories, and ineffective `ControlPersist`.
- Added `mocop doctor --profile`, which decomposes each alias's collection latency into transport, fixed-script, and NVIDIA-query stages so slow hosts can be attributed to the network path or to remote execution.
- Added a best-effort doctor check that warns when the installed package is newer than the running user service, so an upgrade is not silently left unapplied.
- Added per-host stale-transport retry visibility (`transportRetried` in snapshots, `mocop_host_probe_transport_retried` in OpenMetrics) and a cumulative retry counter in `/healthz`.
- Added an optional `trusted_web_hosts` list so the dashboard accepts browser `Host`/`Origin` headers beyond the loopback and non-wildcard `listen_host` defaults; writes and protected reads now require a trusted `Host`, closing a DNS-rebinding path when the service is bound to a non-loopback address or fronted by a proxy.
- Added a `workloads.mode: "identity"` tier that reports each GPU process's owner (real UID via passwd), bounded command line, and true start time from `/proc` at roughly a third of the full tier's per-PID reads; protocol `MONITOR_V7` carries the new columns.
- Added per-process runtime to the GPU dialog: the true start time when a workload tier reports it, otherwise a monitor-observed first-seen lower bound tracked at zero remote cost; process rows also show the command line when available, sort by memory or runtime, and refresh in place without losing scroll position.

- Added a centered per-GPU workload view with aggregate and per-process VRAM, PID and optional job context; parsing is bounded and the browser renders at most the 100 largest processes.
- Added an explicit `local_host` target that uses the fixed resource probe without an SSH connection.
- Added draggable server ordering, GPU/CPU activity in the fleet list, and browser-local display preferences.
- Added optional GPU ECC, memory-repair, hardware-slowdown, and MIG telemetry without making base collection depend on the health query.
- Added validated expected GPU counts, VRAM pressure, sustained idle-VRAM detection, and configurable incident stability windows.
- Added validated per-host pacing and timeout overrides for empirically slow GPU nodes.
- Added a dashboard SSH-alias inventory scan with Git/GitHub/GitLab filtering, constrained add/remove, private atomic persistence, and live scheduler updates.
- Added six structurally distinct browser-local visual styles and six independent accent palettes.
- Added a centered, responsive settings workspace with browser-local density and fleet-focus preferences.
- Added durable dashboard controls for collection cadence, complete-probe timeout, and worker concurrency.
- Added a validated, browser-local custom background with visibility control.
- Added persistent, time-bounded maintenance windows with continuous collection, automatic expiry, and separate raw/actionable incident counts.
- Added a snapshot-only GPU capacity matcher with same-node/model constraints, free-VRAM requests, health exclusions, and ranked near matches.
- Added config-backed host groups with bounded dashboard editing, live state updates, grouped fleet navigation, and cached rendering.
- Added a dependency-free OpenMetrics 1.0 endpoint for current collection, cluster, host, GPU, and hardware-health gauges.
- Added low-cardinality per-host raw and maintenance-aware actionable incident gauges.
- Added bounded browser-local compression for background sources between 8 MiB and 32 MiB.
- Added a validated SSH/FRP connection map whose display-only infrastructure nodes stay outside the probe allowlist.
- Added optional bounded SQLite persistence for restart-safe trends and incident context.
- Added possible shared-path incident aggregation from the configured topology without hiding node incidents.
- Added opt-in read-only Slurm and Kubernetes identity for active GPU processes.
- Added environment-backed HTTPS webhooks with HMAC signing, deduplication, throttling, and bounded retries.
- Added dashboard and OpenMetrics health visibility for optional persistence and notification workers.
- Added a confirmed dashboard restart for the supervised user service with automatic browser recovery.
- Added condition-level acknowledgement and silence with durable expiry, scoped incident thresholds, and exact disk-mount exclusions.
- Added deterministic incident diagnosis, a redacted support bundle, and bounded per-GPU trends with process start/stop timelines.
- Added coalesced, rate-limited per-node probes and a guarded webhook delivery test from the dashboard.

### Changed

- Established a governed documentation portal and complete ADR index, moved the
  Simplified Chinese onboarding README under `docs/locales/zh-CN/`, kept stable
  reference URLs intact, and classified local agent/solver files as non-project
  workspace state.
- Replaced the authenticated dashboard's native `EventSource` connection with
  incremental fetch-based SSE parsing so every stream carries the explicit Bearer
  header; the named heartbeat and reconnect/fallback behavior remain unchanged.
- Accepted any non-empty subset of the collector settings on `POST /api/settings/collector`, exposed the read-only `connectTimeoutSeconds` floor in the inventory's collector settings, and deprecated `POST /api/settings/poll-interval` and `GET /api/service` (their responses now carry `Deprecation: true`).
- Restricted the workload owners view to online nodes; a footnote reports how many offline nodes were excluded and when the shown data was captured.
- Marked every dashboard read with the viewer header so any open dashboard view — not only the event stream — keeps probes on the attended process cadence.
- Capped workload identity collection at the first 512 distinct GPU process PIDs per sample and merged the per-PID `/proc` reads into one awk, cutting external processes per PID from seven to three in `identity` mode and from eight to six in `auto`.
- Folded scheduler batch completion into the final host result of that batch, so a completed batch publishes one state revision instead of two.
- Served HTTP snapshot reads from a shared read-only state projection instead of deep-copying the full state per request.
- Named the SSE keepalive frame (`event: heartbeat`) so EventSource clients can observe stream liveness instead of relying on unobservable comment frames.
- Stretched the process-telemetry cadence on devices that keep sampling zero processes (doubling per idle sample, capped at four times the base interval); activity in the five-second core telemetry cancels the stretch, so job pickup latency never exceeds the base interval while idle hosts run about one fifth fewer steady-state NVIDIA commands (13 instead of 16 per minute at the default 5-second core and 15-second process cadences).
- Stretched the process cadence of every device to sixteen times the base interval while no dashboard is open (no event stream and no marked read for 30 seconds); the first returning viewer forces a catch-up sample on the next core cycle, and core telemetry, trends, and incidents keep their cadence. An unwatched busy host drops from 16 to about 12.25 NVIDIA commands per minute.
- Enforced a bounded SSH keepalive (`ServerAliveInterval max(2, connect_timeout / 2)`, `ServerAliveCountMax 2`) on every remote probe, so a transport that dies mid-session is detected in seconds instead of consuming the whole probe timeout; measured dead-transport detection fell from the 30-second production probe timeout to 8.9 seconds (70%).
- Distinguished collection timeouts that produced no transport output from timeouts that stalled after partial output, and classified keepalive-detected dead transports with a dedicated redacted failure reason.
- Merged the remote hostname read into the fixed system `awk` pass with a bounded in-process `getline`, reducing default remote helper invocations from six to five; measured controllable local overhead is 0.79 ms of a 31.43 ms sample, so remaining collection cost is NVIDIA query wall time.
- Replaced the bounded quarter-second cancellation poll in probe process supervision with a wake-up descriptor registered in the probe selector, so shutdown interrupts waits immediately without idle wake-ups.
- Moved the fixed remote collection script and its rendering into a dedicated `remote_script` module, keeping probe parsing and process supervision separable from script content.
- Refined all six visual styles around a shared rounded-corner language while preserving distinct density, typography, layout, and material systems.
- Made English the default README and added a synchronized Simplified Chinese guide.
- Added a first-run path from OpenSSH aliases to an explicit Mocop cluster allowlist.
- Consolidated engineering documentation, community policy, and examples into dedicated directories.
- Removed the duplicate static systemd unit; `mocop service install` remains the tested service path.
- Adopted Forge commit subjects with repository-owned hook and CI enforcement.
- Removed the heatmap legend and reduced redundant SSE snapshot publication at poll start.
- Made backend incident conditions authoritative for both the attention queue and transition history.
- Limited generated user-service hardening claims to directives enforceable across the
  supported user-manager baseline: private state/modes, `NoNewPrivileges`, restricted
  address families, and `UMask=0077`. Filesystem access relies on validated operator
  ownership/modes so required SSH agent and ControlMaster paths remain available.
- Routed the header cadence control through validated atomic configuration persistence while preserving immediate scheduler updates.
- Refined the system and monospace font stacks and applied tabular typography consistently to live metrics.
- Combined base GPU and hardware-health fields into one `nvidia-smi` query with a base-metrics fallback, reducing measured local collection median by 27.5%.
- Added bounded deterministic per-host jitter to failure backoff so shared SSH paths do not trigger synchronized reconnect bursts.
- Replaced the fleet collection barrier with independently paced host deadlines on one bounded persistent worker pool.
- Added a private user-service state directory and optional private environment file for storage and webhook secrets.
- Reduced default remote helper invocations from 14 to 6 and made active probe processes cancellable during shutdown.
- Reused one snapshot projection and immutable JSON serialization across concurrent SSE readers of the same state revision.
- Replaced dictionary-heavy host/GPU trend storage with compact immutable records and skipped persistence serialization entirely when persistence is disabled.
- Packed retained trend values, removed idle-process container churn, parsed combined GPU telemetry once, and reused incident decoration maps per snapshot.
- Disabled Nagle buffering for HTTP responses so reused browser connections do not incur delayed-ACK stalls between headers and JSON payloads.
- Added one total-deadline-preserving retry for stale OpenSSH multiplex transports without retrying hard connection or trust failures.
- Indexed immutable host policy lookups, batched GPU-history writes, and bounded due-host selection to reduce configuration, persistence, and large-cluster scheduler overhead.
- Removed repeated numeric normalization from optional GPU telemetry parsing.
- Kept core GPU telemetry on the host cadence while moving compute-process telemetry to a validated 15-second default cadence, reducing steady-state NVIDIA commands by one third without inventing process transitions during skipped samples.

### Fixed

- Split workload records on ASCII newlines only, so a Unicode line separator inside a command line or environment-derived field can no longer break record framing and drop the workload overlay.
- Passed the captured command line and cgroup data to the per-PID awk through the environment instead of `-v` assignments, preserving backslashes verbatim.
- Joined the `/proc/PID/stat` content into one logical record before extracting fields, so a process name containing newlines can no longer shift the start-time column.
- Treated a reused PID whose workload start time changed as a new process instance: the service emits a stop/start event pair and restarts the first-seen timestamp instead of inheriting the old one.
- Showed an explicit retry affordance when the GPU dialog history request or the incident panel load fails, instead of failing silently.
- Excluded acknowledged conditions from topology correlation, matching the actionable definition used by counts and notifications.
- Kept the dashboard's snapshot-poll fallback carrying the viewer marker, so a browser in degraded SSE mode is not mistaken for an unattended system.
- Stopped reporting a healthy collection state when zero nodes are configured; the dashboard shows a guided empty state pointing at inventory setup instead.
- Collected the container root filesystem again: the disk filter dropped every `overlay` mount, so a probe running inside a container reported no root partition at all and could not warn about it filling up. An overlay mounted at `/` is now reported, while overlay mounts elsewhere stay excluded so a Docker host does not inherit its containers' layers.
- Dropped the single-file bind mounts that container runtimes inject (`/etc/hosts`, `/etc/hostname`, `/etc/resolv.conf`); they report the host's filesystem under a file path, which added phantom disks and diluted the host disk total, in one monitored container reporting 65% instead of its real 99%.
- Enforced the persistence size limit on the runtime writer connection (not only at startup), let retention pruning run during idle periods and after disk-full write failures, made schema creation and migration atomic and idempotent, and actually persisted the `transportRetried` history flag across restarts (schema v3).
- Stopped an active recurring maintenance window from invalidating the dashboard inventory response, rejected full-week recurrences that would silence alerts permanently, and serialized maintenance state from one clock sample per snapshot so an instance boundary cannot mix the active decision with the next instance's end time.
- Froze incident recovery while the corresponding telemetry domain is missing instead of counting blind samples toward resolution, emitted `opened` for immediate conditions on the first online sample, debounced warning/critical flapping, and delivered severity changes whose `opened` was suppressed instead of silently dropping them.
- Bounded every webhook delivery attempt with one monotonic deadline covering DNS, connect, TLS, send, and body read; failed over across all validated addresses; and re-checked maintenance and silence state before each attempt, including retries.
- Made the stale-multiplex retry open a fresh SSH connection (`ControlMaster=no`) instead of re-binding the dead control socket, stopped retrying hard authentication/host-key/refusal failures that mention mux markers, classified partial-output stalls as remote errors rather than connectivity loss, and survived EPIPE from fast-exiting SSH clients.
- Kept new-job discovery within the base process cadence: unknown GPU utilization or memory now counts as activity, an activity hint latches until the next successful process sample instead of being erased by a later idle sample, and a failed process query forces a retry on every core cycle until it succeeds.
- Hardened remote-payload parsing: Unicode line separators inside GPU or process names can no longer forge protocol records, a malformed process or workload row degrades only that view instead of discarding the whole host sample, and empty or duplicated GPU UUIDs can no longer misattribute processes across devices.
- Exported GPU metrics for online hosts whose system section is missing, omitted MiB samples that overflow when scaled to bytes instead of failing the whole OpenMetrics render, and declared the cumulative dropped-write/delivery series as counters.
- Rebuilt `doctor --profile` around one instrumented remote call with mutually exclusive transport/script/NVIDIA stages that sum to the total, stopped reporting non-255 remote exits as SSH failures, warmed up the control master before timing reuse latency, aligned doctor's SSH options and per-host timeouts with the production probe, and bounded per-host diagnosis time with concurrent execution.
- Located the installed package through the service interpreter (`importlib.util.find_spec`) and preferred the systemd realtime start timestamp, so stale-service detection works for user installs, dist-packages, and editable layouts and survives NTP clock steps.
- Backed off failed dashboard incident polling instead of re-requesting in a loop, kept existing trends when a history request fails, treated silenced or not-yet-loaded hardware alerts as blocking for capacity matching, deduplicated multi-GPU processes and reported unknown VRAM honestly in the owners view, broke trend lines at data gaps on a true time axis, and refreshed fleet rows when a display name changes.
- Recorded unknown GPU memory in history as missing rather than 0%, bounded per-host GPU identity growth with reclamation of stale telemetry, closed a scheduler shutdown race that could delay stop by one wait cycle, and stopped submitting probes from a configuration snapshot that a live update had already replaced.
- Isolated the commit-policy repository test from operator-level git configuration such as a global `core.hooksPath`, which made the suite fail on machines with global commit hooks.
- Debounced transient EventSource failures and added snapshot fallback so a healthy dashboard no longer sticks on a reconnecting state.
- Stabilized incident activation and recovery so transient SSH or resource samples do not repeatedly open and resolve the same condition.
- Prevented failed inventory discovery from spinning the scheduler and made fatal collector exits restartable by systemd.
- Kept expected browser disconnects from emitting misleading HTTP server tracebacks while preserving unexpected handler errors.
- Removed orphaned incident overrides atomically when their node or final group is deleted from the dashboard.
- Prevented SSH or unavailable GPU-process telemetry gaps from generating false task start/stop transitions.
- Cleared removed-node manual-probe cooldowns, process/rate baselines, policy caches, and restored history so dynamic inventory changes do not retain stale state.
- Registered a node as in flight before starting its worker so a concurrent manual probe cannot be accepted and then lost during task submission.

### Removed

- Removed read compatibility for the V4 through V7 collection protocol payloads; the parser accepts only the current `MONITOR_V8`, because the fixed script and its parser ship in one process and no emitter of an older version can exist.
- Removed the legacy probe aliases and registry names (`GpuProbe`, `OpenSshNvidiaSmiProbe`, `openssh-nvidia-smi`, and `openssh-linux-v1` through `openssh-linux-v5`).
- Removed the probe and host-source registry indirection entirely; the entrypoint constructs the single OpenSSH collector and host source directly.
- Removed the unused `--config` option from `mocop service status` and `mocop service uninstall`, which operate on the fixed user unit.
- Removed dead resolved-option query keys from doctor's `ssh -G` inspection.
- Removed the browser-local migration of pre-release legacy theme values; current style and accent preferences are unaffected.

### Security

- Required exactly one valid Bearer capability on all non-public API routes and
  `/metrics`; only `/api/meta`, `/healthz`, and `/readyz` remain unauthenticated.
- Required a trusted `Host` header (loopback, the non-wildcard `listen_host`, or `trusted_web_hosts`) for dashboard writes and protected reads, closing a DNS-rebinding path; added connection and SSE concurrency caps with socket timeouts, rejected request bodies on bodyless methods, and answered `HEAD` without leaking handler tracebacks on malformed input.
- Derived GPU workload ownership from the real process UID resolved through the root-owned passwd database instead of attacker-controlled environment variables, and anchored Slurm/Kubernetes classification to real scheduler cgroup segments so `job_1.scope` or `podcast.service` are no longer misidentified.

## [0.8.0] - 2026-08-09

### Added

- Initial public release of Mocop.
- GPU/VRAM-first dashboard, scheduling heatmap and collapsed per-server inventory.
- CPU, memory, Swap, disk, network, trends, incident history and safe CSV export.
- Explicit config-based server allowlists with portable config discovery.
- A safe bundled default and a publication-safe example configuration.
- A configurable hard limit for combined SSH stdout and stderr.
- Safe `mocop init` bootstrap and explicit user-level systemd lifecycle commands.
- Python 3.10–3.14 CI, populated browser smoke coverage and security contracts.

### Fixed

- Existing failed-host retry deadlines are rebased when the runtime polling cadence changes.
- Runtime cadence changes remain authoritative during initial snapshot and SSE races.

### Security

- Oversized remote process output now terminates the SSH process group instead of growing an unbounded in-memory buffer.
- SSH targets, command arguments, output, timeouts and browser writes are validated and bounded.
