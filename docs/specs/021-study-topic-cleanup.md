# Spec 021: study-owned Kafka namespace cleanup

Status: specified; validation evidence recorded separately. Date: 2026-12-06.

## Scope and requirements

- **CLEAN-1:** Add one `kafka.delete_topics(bootstrap_servers, topics: TopicSet)` helper. Delete exactly the three supplied topic names through the Admin API; wait for every returned future with a 30-second bound and expose failures. Never enumerate topic names to select deletions, use wildcards, or delete a consumer group's unrelated resources.
- **OWNER-1:** Cleanup is a study-controller policy only. After `run_experiment` returns, its workers/monitor/logs have closed. When enabled, accept only returned experiment metadata with a prefix exactly matching `experiment-[0-9a-f]{16}`, derive its three names with `TopicSet.named`, then call the shared helper. Do not trust arbitrary topic-name arrays. No cleanup is added to standalone experiment, replay, worker, or fault-integration lifecycles.
- **CONFIG-1:** Add strict-boolean `cleanup_topics_after_run`, default true, to study configuration and persist the effective value in the plan. False explicitly retains broker topics. Missing experiment metadata in controlled test summaries is recorded as a skipped cleanup; malformed present metadata is a cleanup failure, never permission to guess names.
- **FAIL-1:** Cleanup failures retain the run and its measurement artifacts, mark that study run failed/invalid with the cleanup reason and exact intended names, and do not skip later scheduled cases. Successful cleanup does not overwrite measurement summaries or source snapshots. Any failed cleanup invalidates overall study evidence.

Topic deletion bounds broker metadata accumulation between repeated cases; it does not erase audit artifacts or establish identical broker cache/disk state. The root-controlled preparation of stale historical pilot/test topics is separate. In-progress fault/replay scenarios retain their topics until their explicit owning workflow finishes.

## Acceptance

Use Admin futures and experiment doubles to verify exact three-name deletion, all-future completion, run-return-before-cleanup ordering, safe prefix refusal, disabled policy, and continuation after a cleanup failure. Never delete real broker topics in these unit tests. Existing schedule construction and statistical estimators remain unchanged.
