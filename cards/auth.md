# Auth — check on any change touching authentication or authorization

- Derive identity from the validated auth token/session only. Never trust user ids,
  roles, or tenant/org ids taken from request bodies, query params, or client headers.
- Validate tokens fully on every request: signature, expiry, issuer, audience/scope.
  Fail closed on any failure — never fall through to a default or anonymous identity.
- Check authorization at every entry point — API handler, RPC method, queue consumer,
  scheduled job, admin route, websocket message. Hiding a UI control is not access control.
- Enforce object-level access: verify the caller may act on THIS record
  (owner/tenant check), not merely that the endpoint is reachable.
- Default to least privilege: new roles, scopes, service accounts, and API keys start
  with minimum grants; widen only with a recorded reason.
- Never write secrets, tokens, session ids, API keys, or password material into logs,
  error messages, crash reports, or URLs. Redact before logging request/response bodies.
- Return identical errors and comparable timing for "unknown user" and "wrong
  password" — no account enumeration. Compare secrets with constant-time functions.
- Store passwords only as salted slow hashes (argon2/bcrypt/scrypt) — never
  reversible encryption, never fast hashes.
- Invalidate sessions/tokens server-side on logout, password change, and privilege
  change. Keep access tokens short-lived; make refresh tokens revocable.
- For browser clients: cookies HttpOnly + Secure + SameSite; protect state-changing
  endpoints against CSRF.
- Rate-limit and lock out repeated authentication failures.
- Never invent custom crypto, token formats, or session schemes — use the
  platform/library primitive.
