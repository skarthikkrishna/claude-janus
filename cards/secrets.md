# Secrets

- Never hardcode a secret (API key, password, token, private key, connection string) in source, config, tests, or fixtures — placeholders only.
- Load secrets at runtime from environment variables or a secret manager; a committed file is never a secret source.
- Before the first commit: .gitignore every local secret file (`.env*`, `*.pem`, `credentials*`, service-account JSON). Commit a `.env.example` with placeholder values.
- A secret that reaches a commit, log, ticket, or shared channel is exposed: rotate it immediately. Rewriting git history is cleanup, not remediation.
- Use a distinct secret per environment (dev/staging/prod) so a dev leak cannot open prod.
- Never log, print, or embed secrets in error messages, stack traces, or debug output — mask to a prefix or last-4 if an identifier is needed.
- Never pass secrets as CLI arguments (visible in process lists and shell history); use env vars or permission-restricted files.
- Never put secrets in URLs or query strings — they persist in access logs, proxies, and browser history.
- Scope each credential to the narrowest access its consumer needs; no shared god-credential.
- Before ship: grep the diff for known key shapes (`AKIA`, `-----BEGIN`, `ghp_`, `sk-`, `xox`) and quoted high-entropy assignments; any hit blocks the ship until rotated and removed.
