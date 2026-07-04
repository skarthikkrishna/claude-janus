# API contracts — check before changing any consumer-visible interface

- Version breaking changes: removing/renaming a field, changing a type, tightening validation, or changing a default or meaning ships under a new version — never in place.
- Prefer additive evolution: a new optional field, endpoint, or enum value beats reshaping an existing one.
- Never repurpose an existing field, status code, or error code; add a new one instead.
- Tolerate unknown fields on read: ignore them, don't error; preserve them when round-tripping a payload.
- Treat enums as open on read: route unrecognized values to an explicit fallback, not a crash.
- Send only documented fields; a peer's tolerance is not permission to smuggle extras.
- Error shapes are contract: document the structure (machine-readable code/type + message), keep it stable across versions; clients branch on codes, never on message text.
- Fix wire formats once and hold them: timestamps as ISO 8601 UTC, IDs as strings, money in minor units or decimal strings.
- Pagination, sort order, filter params, and their defaults are contract surface; changing them is a breaking change.
- Deprecate before removing: mark it in the spec, signal it on the wire where the protocol allows (headers/annotations), and state a migration window.
- Remove only in a new version, and only after usage evidence (logs/metrics) shows consumers are off it — elapsed time alone is not evidence.
- Keep the spec (OpenAPI/proto/schema) authoritative: a behavior change without a spec change is a bug; generate or contract-test against the spec.
- A failing contract test means renegotiating with consumers, not editing the test.
