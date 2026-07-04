# db-migrations — schema-change fundamentals

- Forward-only: to undo an applied change, write a new migration. Never roll history back in place.
- Every migration ships with its reversible pair (down/rollback) in the same change; if truly irreversible, state `irreversible: <reason>` explicitly in the down step.
- Never edit a migration that has been applied anywhere — any environment, any machine. Alembic, Flyway, Liquibase, Hibernate all checksum or chain revisions; edits fork history. Add a new migration instead.
- One logical change per migration; each independently applicable, with a stable order (revision chain, version number, or timestamp — no ties).
- Zero-downtime is additive-then-contract: add the new column/table/index → dual-write → move readers → drop the old in a later release once nothing reads it. Never rename in one step — add new, backfill, drop old.
- Separate backfill from schema change: DDL migrations stay fast; data backfill is its own batched, resumable, idempotent job — never a table-wide UPDATE inside the migration transaction.
- New columns on live tables: nullable or defaulted first; enforce NOT NULL (or a tightened constraint) in a later migration, after backfill, after a query proves the data conforms.
- Know which DDL takes exclusive locks on the target engine; prefer online/concurrent variants (e.g. CREATE INDEX CONCURRENTLY — and expect it to run outside a transaction).
- Destructive DDL (DROP/TRUNCATE/column removal) ships at least one release after the code that stopped using it — old code must still run against the new schema during rollout.
- Migrations are deterministic and self-contained: no application-code imports, no environment branching, no clock- or random-dependent data.
- Before merging, prove reversibility in a scratch database: apply → rollback → re-apply, and check the result matches a fresh apply.
- Check the migration against every consumer of the table (services, pipelines, reports) — the schema has more readers than the code in this diff.
