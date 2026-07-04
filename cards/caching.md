# Caching — check before shipping any cache entry

- Every entry has an invalidation story before it ships: which events stale it,
  and which code path evicts or refreshes it on each. No story, no cache.
- TTL is a backstop for missed invalidations, never the strategy. If correctness
  depends on expiry winning a race, invalidate explicitly instead.
- Protect expensive recomputes from stampedes: single-flight the miss (one
  loader; others wait or serve stale) and jitter TTLs so entries don't expire
  in lockstep.
- Never cache authorization decisions — a cached "allowed" outlives revocation.
  Re-evaluate permissions on every request.
- Never cache per-user or per-tenant data under a shared key. The key must
  encode every input that changes the value (user, tenant, locale, params,
  schema/format version); audit it against the loader's full argument list.
- Write down the staleness bound per entry, in seconds, on the surface it
  serves. Undefined "fresh enough" is a deferred bug report.
- The system must meet its stated requirements with a cold or absent cache;
  otherwise the cache is a hard dependency — size, monitor, and fail it as one.
- Don't cache errors or empty results by accident; intentional negative
  caching gets its own short, separate TTL.
- Bound every cache: explicit max size plus eviction policy. An unbounded
  in-process cache is a memory leak.
- On writes, commit the source of truth first, then evict — and check what a
  concurrent reader repopulating mid-write leaves behind.
