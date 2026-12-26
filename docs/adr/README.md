# Architecture decision records

ADRs preserve consequential choices, rejected alternatives, and observable
impact. See the [documentation governance contract](../README.md#decision-lifecycle)
for status and superseding rules.

## Index

| ADR | Status | Decision |
|---|---|---|
| [0001](0001-repository-layout.md) | Superseded by 0019 | Repository layout |
| [0002](0002-local-targets-and-dashboard-preferences.md) | Accepted | Local targets and dashboard preferences |
| [0003](0003-gpu-reliability-and-authoritative-incidents.md) | Accepted | GPU reliability signals and authoritative incidents |
| [0004](0004-dashboard-managed-ssh-inventory.md) | Accepted | Dashboard-managed SSH inventory |
| [0005](0005-dashboard-persisted-collector-settings.md) | Accepted | Persist bounded collector settings from the dashboard |
| [0006](0006-browser-local-visual-assets.md) | Accepted | Browser-local visual assets |
| [0007](0007-time-bounded-maintenance-overlay.md) | Accepted | Time-bounded maintenance as an incident overlay |
| [0008](0008-configured-ssh-connection-topology.md) | Accepted | Configured SSH connection topology |
| [0009](0009-orthogonal-visual-style-and-accent.md) | Superseded by 0035 | Orthogonal visual style and accent |
| [0010](0010-independent-host-scheduling.md) | Accepted | Independent host scheduling |
| [0011](0011-bounded-operations-extensions.md) | Accepted | Bounded operational extensions |
| [0012](0012-supervised-dashboard-restart.md) | Accepted | Supervised dashboard restart |
| [0013](0013-operational-diagnostics-and-gpu-history.md) | Accepted | Operational diagnostics and per-GPU history |
| [0014](0014-tiered-gpu-process-telemetry.md) | Accepted | Tiered GPU process telemetry |
| [0015](0015-attended-cadence-and-identity-tier.md) | Accepted | Attended-aware process cadence and identity workload tier |
| [0016](0016-single-version-protocol-and-agent-api.md) | Accepted | Single-version collection protocol and agent-facing API conventions |
| [0017](0017-per-install-dashboard-capability.md) | Accepted | Per-install dashboard capability |
| [0018](0018-browser-process-search.md) | Accepted | Browser-side process search over the authenticated snapshot |
| [0019](0019-repository-and-documentation-governance.md) | Accepted | Repository and documentation governance |
| [0020](0020-process-centric-gpu-inventory.md) | Accepted | Process-centric GPU inventory and task workspace |
| [0021](0021-incremental-module-boundaries.md) | Accepted | Incremental module boundaries and growth budgets |
| [0022](0022-resolved-ssh-topology-discovery.md) | Accepted | Resolved SSH topology discovery and proxy grouping |
| [0023](0023-non-destructive-host-migration.md) | Accepted | Non-destructive cross-machine configuration migration |
| [0024](0024-fresh-host-fast-deployment.md) | Accepted | Fresh-host fast deployment |
| [0025](0025-src-package-layout.md) | Accepted | src/ package layout |
| [0026](0026-dashboard-self-update.md) | Accepted | Dashboard self-update |
| [0027](0027-restored-incident-generations.md) | Accepted | Incident generations survive a service restart |
| [0028](0028-duration-floor-for-resource-conditions.md) | Accepted | Wall-clock duration floor for resource conditions |
| [0029](0029-process-inventory-observation-gaps.md) | Accepted | Observation-gap semantics for the GPU process inventory |
| [0030](0030-optional-dashboard-authentication.md) | Accepted | Optional dashboard authentication |
| [0031](0031-compatible-persistence-metadata.md) | Accepted | Compatible persistence metadata and retention |
| [0032](0032-incident-criteria-and-expiry-order.md) | Accepted | Criterion-only incident updates and atomic expiry ordering |
| [0033](0033-optional-persistence-indexes.md) | Accepted | Optional indexes and retention with existing metadata |
| [0034](0034-event-ids-unique-across-restarts.md) | Accepted | Transition ids do not repeat across restarts |
| [0035](0035-dashboard-pages-and-token-styles.md) | Accepted | Dashboard pages by question and token-only visual styles |
| [0036](0036-release-gpu-cutoff-after-clock-jump.md) | Accepted | Release a GPU cutoff that a clock jump left in the future |
| [0037](0037-pace-and-compress-the-event-stream.md) | Accepted | At most one snapshot per second to each client, in one gzip stream |
| [0038](0038-isolate-rejected-history-writes.md) | Proposed | Isolate rejected history writes |
