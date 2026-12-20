# FinE AI - Deployment Guide

**What was tested:** local Windows operation with Waitress and SQLite (`run.bat`), and that the PostgreSQL driver and
dialect load. **Everything else here is guidance** for a multi-user deployment and was not executed in this build.

## 1. Local demonstration (tested)

`setup.bat` once, then `run.bat`. Waitress listens on `127.0.0.1:5000` (change with `SERVER_HOST` / `SERVER_PORT` in
`.env`). Data lives in `instance/` (SQLite database, logs, models, uploads, cache) and generated reports in `reports/`.

To let other computers on a trusted network reach it you would set `SERVER_HOST=0.0.0.0` - do this only behind HTTPS
and with named accounts (sections 3-6); the demo setup is meant for one machine.

## 2. Production configuration

Copy `.env.example` and set at least:

| Variable | Value |
|---|---|
| `FINE_ENV` | `production` (enforces `SECRET_KEY`, disables demo accounts unless `DEMO_MODE=true`) |
| `SECRET_KEY` | 64 random hex characters: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DATABASE_URL` | `postgresql+psycopg://fine:<password>@db-host:5432/fine_ai` |
| `SESSION_COOKIE_SECURE` | `true` |
| `BEHIND_PROXY` / `FORCE_HTTPS` | `true` / `true` when TLS terminates at a reverse proxy |
| `ANTHROPIC_API_KEY`, provider keys | as needed - from a secret store, not a shared file |
| `LOG_LEVEL` | `INFO` |

Install production extras: `pip install --only-binary=:all: -r requirements-production.txt` (adds the PostgreSQL driver;
Gunicorn on Linux).

## 3. Database (PostgreSQL)

```
CREATE DATABASE fine_ai;
CREATE USER fine WITH PASSWORD '<strong password>';
GRANT ALL PRIVILEGES ON DATABASE fine_ai TO fine;
```
then, with `DATABASE_URL` set:
```
python manage.py init-db
python manage.py seed
python manage.py create-user admin --role admin
python manage.py refresh-data
```
Grant the application user only the privileges it needs on its own database; do not expose PostgreSQL to the internet.

## 4. Application server

```
# Windows
.venv\Scripts\waitress-serve --listen=127.0.0.1:8000 --threads=8 wsgi:app
# Linux
.venv/bin/gunicorn -w 3 -b 127.0.0.1:8000 --timeout 300 wsgi:app
```
Run it as a non-administrator service account: a Windows service wrapper or scheduled task, or a systemd unit with
`Restart=on-failure` on Linux. Background tasks and rate limits are per process; with several worker processes move
them to a shared queue and store (see the roadmap).

## 5. HTTPS reverse proxy

Terminate TLS at nginx, Caddy or IIS Application Request Routing and forward to the application on localhost. Example
nginx location block:
```
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    client_max_body_size 50m;
    proxy_read_timeout 300s;
}
```
FinE AI adds HSTS on HTTPS requests; set `BEHIND_PROXY=true` so it trusts one proxy hop for the scheme and client address.

## 6. Secrets

Never commit or copy `.env`. Prefer the service environment fed from a vault (Azure Key Vault, AWS Secrets Manager,
HashiCorp Vault) or Windows DPAPI-protected configuration. Rotate the Anthropic and provider keys periodically;
rotating `SECRET_KEY` signs everyone out.

## 7. Logging and monitoring

- Application log: `instance/logs/fine_ai.log` (rotating, 2 MB x 3, secrets redacted). Forward it to your log platform.
- Audit trail: `audit_events` table (logins, denials, data loads, training, alert and case decisions, admin actions).
- Health: `GET /api/v1/health` (no authentication, no configuration disclosed).
- Watch: failed logins and lockouts, bursts of HTTP 403/429, failed ingestion jobs (Data Sources page), provider health,
  disk space, database size.

## 8. Backups and recovery

| Database | Backup | Restore |
|---|---|---|
| SQLite | `python manage.py backup-db` (consistent online copy to `instance/backups/`) | stop the server, then `python manage.py restore-db <file> --yes` (integrity-checked; previous file kept as `.before_restore`) |
| PostgreSQL | `pg_dump -Fc fine_ai > fine_ai.dump` | `pg_restore -d fine_ai fine_ai.dump` |

Also back up `instance/models/` (trained model artefacts), `reports/` if required, and the secrets from your vault.
Schedule daily backups, keep an off-site copy and test a restore regularly.

## 9. Upgrades

1. Back up the database.
2. Replace the code, keeping `.env` and `instance/`.
3. `pip install --only-binary=:all: -r requirements-core.txt -r requirements-ml.txt`
4. `python manage.py init-db` (applies new migrations; `run.bat` does this automatically through `preflight`).
5. Run `verify.bat` (or `python -m pytest -q`) before reopening to users.

## 10. Go-live checklist

| Area | Check |
|---|---|
| Transport | HTTPS only, secure cookies, HSTS |
| Accounts | Production mode, demo accounts removed, strong unique administrator password, SSO/MFA if available |
| Access | Least-privilege roles, periodic review from the audit log |
| Hosting | Non-administrator service account; database not public |
| Secrets | In a vault; rotation schedule |
| Recovery | Backups scheduled, restore tested |
| Compliance | Jurisdiction list, screening threshold and rule thresholds signed off |
| Licences | Provider terms reviewed for your use, especially redistribution |
| Assurance | Penetration test and model validation review completed |
