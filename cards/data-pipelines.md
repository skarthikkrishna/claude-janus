# Data pipelines — check these

- Design for backfill from day one: parameterize every run by an explicit data interval (start/end), never "now". Reprocessing last Tuesday must need zero code edits.
- Backfill runs the same code path as the scheduled run — a separate backfill script diverges from production logic and then lies about it.
- Late events are normal: process on event time, not arrival time. Define a watermark/allowed-lateness bound and state where too-late data goes (dropped-and-counted, or a correction path) — never silently wrong aggregates.
- Duplicate events are normal: dedupe on an explicit event/natural key at the ingestion boundary. "The source only sends once" is hope, not a design.
- Loads are idempotent: overwrite-the-partition, MERGE/upsert by key, or delete-then-insert the interval. Rerunning a completed load yields identical output, never doubled rows.
- Survive partial failure by restart, not repair: process in atomic units (partition/batch/checkpoint) so a rerun skips or safely redoes completed units; write to staging then atomically swap/commit, so readers never see a half-written batch.
- Keep raw input immutable — land it before transforming it. If raw is preserved, any bug is recoverable by reprocessing; if not, the data is gone.
- Have a schema evolution plan before the first deploy: additive changes by default; decide how new, renamed, dropped, or retyped source fields are handled — fail loudly or quarantine, never silently null out.
- Validate before publishing: row counts vs source, null/duplicate rate on keys, value-range spot checks. A failing batch blocks or quarantines; it never propagates downstream.
- Track completeness explicitly (watermark or high-water mark per source/partition) so downstream knows which interval is trustworthy — "job succeeded" is not "data complete".
- Alert on freshness/lag, not just job failure — a stuck pipeline that raises no error is the worst failure mode.
- Partition output by time (and dominant access pattern) so backfill scope, idempotent-overwrite scope, and query pruning all align to the same unit.
- Treat output tables/topics as API contracts: downstream consumers exist; version or coordinate schema changes, never rename/retype in place.
