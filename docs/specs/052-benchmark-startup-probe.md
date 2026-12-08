# Spec 052: startup application probe without recurring benchmark JVM load

Status: prospective benchmark-only deployment profile, specified after the
four-arm healthcheck component and before a new pipeline generation.

## Evidence and limits

The pinned Kafka CLI inherits the broker's heap flags. In the retained
ON/OFF/OFF/ON component, recurring checks added 0.2528 and 0.2728 average cgroup
CPU cores in the two pairs. Charged-memory maxima also differed; these are not
isolated probe RSS measurements. All metadata requests succeeded, and an OFF arm
retained a latency outlier and observation gaps. This establishes avoidable
probe work, not the historical timeout cause or future four-hour stability.

## Contract

- Keep the default development Compose profile unchanged.
- Add an explicit benchmark overlay that changes only healthcheck scheduling:
  retain the exact application-level Kafka CLI command, five-second timeout and
  retry count; use a 90-second startup period with five-second startup checks,
  then a 24-hour normal interval. Require Docker Engine 25+ and Compose support
  for `start_interval`.
- A passing startup probe is a **startup receipt**, not continuous Docker health
  evidence. The new campaign is bounded to six hours, below the normal interval.
  Record actual probe start/end history; a recurring probe in the measured
  campaign is a profile discrepancy to retain, not silently ignore.
- Preserve broker image, CPU/memory/heap limits, replication, ports, volumes,
  topic durability and all client settings. Native echo and worker/group
  readiness remain mandatory before the source starts. During observation,
  complete fresh native lag queries retain the existing two-second budget and
  zero-error qualification rule. Do not replace those with TCP liveness or a
  stale Docker `healthy` flag.
- Capture the actual resolved overlay and container health configuration in the
  new environment ledger; old checksums/results remain unchanged. This profile
  cannot be pooled with the original recurring-probe generation.

Docker documents startup probe scheduling and the Engine 25 requirement in its
[HEALTHCHECK reference](https://docs.docker.com/reference/dockerfile/#healthcheck).
The resolved configuration is tested without creating a container; real startup
and observed probe history must additionally pass before load qualification.

## Acceptance

Observe the missing-overlay test fail first. Verify the new resolved profile
changes only the three scheduling fields, retains the application-level command
and all resource/durability settings, and preserves the requested isolated
endpoint and named-volume identity. Existing default-profile tests must pass.
Do not interpret configuration tests as serving or stability evidence.
