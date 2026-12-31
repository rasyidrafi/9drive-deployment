# MySQL write growth and log retention

Distinguish disk I/O from retained bytes. InnoDB can repeatedly rewrite existing pages without making the data directory grow. MySQL binary logs can accumulate rapidly even when every write updates an existing row. Track them separately from redo, undo, data files, debug logs, container logs, and backups.

## People grouping

Grouping requests can carry large, immutable evidence. Under row-based MySQL logging with full row images, changing a timestamp on a row with embedded evidence logged both the before and after copies. Keep `processing_jobs` small. New `people.grouping` jobs store their request once in `processing_grouping_evidence` and remove it after the attempt, with bounded cleanup after crashes. Renewals do not update that table. Retrying unchanged unavailable grouping work is backed off in the application, not by disabling binary logging.

Apply the additive schema before enabling application code that writes detached evidence. A newer coordinator can claim legacy inline and detached jobs. An older coordinator excludes the new claim modes; drain or let in-flight grouping attempts settle before rollback so they are not paused waiting for a compatible claimant. Worker payloads and authentication are unchanged.

## Check storage and recovery separately

- Before and after a rollout, measure binary-log bytes over the same workload and interval, alongside grouping submissions, claims, cancellations and expirations. Compare those with InnoDB write and log-byte deltas. Inventory file sizes by class; do not collect row payloads, raw SQL, or signed URLs. Monitor free bytes and time to exhaustion separately from the write rate.
- Backup, replication and CDC owners must confirm the oldest binlog still required by a verified restore chain, point-in-time recovery policy, and longest supported disconnected-consumer window. Retention must cover the longest requirement plus an outage margin. Test restore/replay in isolation before approving a shorter, server-managed expiry. Never remove binlog, redo, undo, or table files manually. Compression is a separate option to measure with the actual recovery and CDC readers and a CPU budget; archive compressibility is not a runtime benchmark.
- Only rotate logs proved disposable. Confirm whether MySQL diagnostic output is a file, table, journal, or container stream and apply the matching rotation and size caps. Do not use a generic hourly deletion job in the MySQL data directory.

See [production releases](../../ops/release/README.md) for deploy and rollback checks. These diagnostics are not a release validation against production.
