# Concurrency & retries — check these

- Give every retried or client-repeated mutation an idempotency key; replaying it returns the first result, never acts twice.
- Name the delivery semantics in the design: at-most-once or at-least-once. "Exactly-once" = at-least-once delivery + dedup at the consumer; never assume it from the transport.
- Design consumers for duplicates: upsert or dedup by key *before* side effects, so a redelivered message is harmless.
- Never rely on arrival order across partitions/threads/connections; if order matters, key related work to one partition or carry sequence numbers.
- Every network call gets an explicit timeout. No infinite waits, ever.
- Bound retries: cap attempts, exponential backoff with jitter, and never retry non-retryable failures (validation, auth, 4xx-class).
- Retry only idempotent operations; a non-idempotent call must gain an idempotency key before it gains a retry.
- Bound every queue, buffer, and pool. On overflow pick a policy explicitly — block, shed, or dead-letter — and dead-letter poison messages after N failures instead of retrying forever.
- Guard shared mutable state with atomic ops, compare-and-swap, or optimistic locking (version check, retry on conflict) rather than long-held locks.
- Make check-then-act atomic: a read-modify-write race (uniqueness check, quota check, balance check) needs a transaction, unique constraint, or CAS — an `if` is not a guard.
- Acquire multiple locks in one global order; keep critical sections small; no I/O while holding a lock.
- Lease in-flight work with a TTL so a crashed worker's claim expires; fence the zombie — a stale holder's late write must be rejected (lease token or monotonic version), not applied.
- Exercise the race in tests: fire two concurrent requests with the same key/resource and assert one effect, not two. Happy-path serial tests prove nothing here.
