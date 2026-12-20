# Security

FinE AI is a local research and decision-support application. This document describes its security model, what is
verified by tests, and what you must add before any shared or internet-facing deployment.

## Reporting a problem

If you find a vulnerability, do not publish it with exploit details. Report it privately to the maintainer of your copy
of the project, with steps to reproduce, the affected version (`app/config.py`, `APP_VERSION`) and the impact.

## Scope and assumptions

- Default deployment: one Windows machine, server bound to `127.0.0.1` (not reachable from the network), SQLite file in
  `instance/`, demo accounts with random passwords.
- The application never needs administrator rights and never changes Windows security settings, the registry, the
  system-wide Python or the global PATH. All packages install into the project's `.venv`.
- No real trades are executed and no real customer data is included.

## Controls

| Area | Control | Verified by |
|---|---|---|
| Authentication | Flask-Login sessions; passwords hashed with scrypt (Werkzeug); 12+ characters with upper, lower, digit and symbol; lockout after 5 failures for 15 minutes (configurable); identical message for unknown users and wrong passwords | `tests/security`, `tests/application` |
| Sessions | `HttpOnly`, `SameSite=Lax` cookie named `fine_session`; `Secure` when `SESSION_COOKIE_SECURE=true`; 8-hour lifetime; sign-out is a CSRF-protected POST that ends the login session | `tests/security` |
| Authorisation | Role-based access control on every page and API operation (5 roles, 19 permissions, matrix below); the API returns 403 and the UI hides what a role cannot use | `tests/application` |
| CSRF | Flask-WTF tokens on all forms and the `X-CSRFToken` header on every state-changing API call | `tests/security` |
| Browser hardening | Content-Security-Policy without inline scripts, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, COOP; HSTS on HTTPS; `Cache-Control: no-store` for signed-in and API responses | `tests/security`, browser smoke test (CSP violations) |
| Output encoding | Jinja auto-escaping; page scripts build the DOM with text nodes, never with HTML from data | code review |
| Injection | SQLAlchemy parameterised queries only; no raw SQL from users; uploaded CSV is parsed as data, never executed | `tests/security` (SQL-injection strings inert) |
| Redirects and files | Post-login redirects restricted to local paths; report downloads resolved inside the report folder only; uploads limited to `.csv`, size-limited (`MAX_UPLOAD_MB`) and stored under random names | `tests/security` |
| Abuse limits | Per-user sliding-window rate limits on compute-heavy operations and the Copilot (HTTP 429 with `Retry-After`); message length and row limits | `tests/security` |
| Secrets | Read from `.env` or the environment; never sent to the browser, never written to logs (redacting log filter), never included in exports or the distributable package; production refuses to start without `SECRET_KEY` | `tests/security` (secrets never returned or logged) |
| Audit | Append-only audit events for logins, failures, permission denials, data loads, model training, alert and case decisions, user administration | `tests/integration` (case lifecycle and audit trail) |
| AI Copilot | Only 21 allowlisted, read-only tools, each permission-checked for the signed-in user; no operating-system commands, no free SQL, no trades or record changes; tool output and documents wrapped as untrusted data; answers cite sources; API errors and refusals shown as such, never simulated | `tests/integration` (scripted client) |
| Data provenance | Every record carries its source; synthetic data is flagged (`is_synthetic`, SYNTHETIC badges) | `tests/integration` |
| Dependencies | Exact versions pinned; pre-built wheels only (`--only-binary=:all:`); front-end libraries vendored with SHA-256 checksums (`app/static/vendor/VENDOR_MANIFEST.json`) | setup, `verify.bat` |

## Roles and permissions

| Permission | admin | research_analyst | risk_analyst | compliance_analyst | viewer |
|---|---|---|---|---|---|
| market:read - dashboards, market, macro, company data | yes | yes | yes | yes | yes |
| data:read - source registry, ingestion history | yes | yes | yes | yes | yes |
| data:ingest - refreshes, downloads, CSV imports | yes | - | - | - | - |
| research:run - indicators, scans, backtests, optimisation | yes | yes | yes | - | - |
| portfolio:read | yes | yes | yes | - | yes |
| portfolio:write - portfolios, trades, paper trades | yes | yes | yes | - | - |
| risk:read | yes | yes | yes | - | yes |
| risk:run - VaR, stress, credit models | yes | - | yes | - | - |
| ml:read | yes | yes | yes | yes | yes |
| ml:train | yes | yes | yes | - | - |
| fraud:read / fraud:write | yes | - | - | yes | - |
| aml:read / aml:write (includes screening) | yes | - | - | yes | - |
| cases:read / cases:write | yes | - | - | yes | - |
| copilot:use | yes | yes | yes | yes | - |
| reports:generate | yes | yes | yes | yes | - |
| admin:manage - users, roles, settings, audit log | yes | - | - | - | - |

The Copilot can only use tools whose permission the signed-in user holds.

## Before a shared or internet-facing deployment

1. `FINE_ENV=production`, a long random `SECRET_KEY`, and remove the demo accounts (they are refused in production unless
   `DEMO_MODE=true`).
2. Serve over HTTPS behind a reverse proxy; set `SESSION_COOKIE_SECURE=true`, `BEHIND_PROXY=true`, `FORCE_HTTPS=true`.
3. Use PostgreSQL with least-privilege credentials, encrypted backups and tested restores.
4. Keep secrets in a vault or the service environment, never in files that are copied or shared; rotate keys.
5. Add single sign-on and multi-factor authentication; review role assignments regularly using the audit log.
6. Forward logs and audit events to central monitoring; alert on lockouts, 403 bursts and failed ingestion.
7. Replace the in-memory rate limiter with a shared store if you run several processes.
8. Have compliance review the high-risk-jurisdiction list, screening threshold and rule thresholds.
9. Commission a penetration test; none has been performed on this build.

## Known limitations

- The rate limiter and background task registry are in-memory and per-process.
- SQLite has no user-level access control; protect `instance/` with file-system permissions.
- Uploaded files are kept in `instance/uploads/` for traceability; delete them according to your retention policy.
- Model outputs, alerts and Copilot answers are decision support and must be reviewed by a qualified person.
