# Deploying (staging or production)

> **Production deployment needs the owner's separate written approval.** Nothing in this repository deploys automatically.

For a single AWS server, follow [aws-lightsail.md](aws-lightsail.md) instead: it has HTTPS, S3 storage and nightly backups ready to use. The steps below are for any other host.

## Prerequisites

- A Linux host or container platform with Docker Compose v2 (or equivalent), a TLS-terminating reverse proxy, and a managed or self-hosted PostgreSQL 16, Redis 7 and S3-compatible private bucket.
- DNS name for the app (for example `app.example.com`).
- Secrets created as described in [secrets.md](secrets.md).

## Steps

1. Copy `.env.example` to `.env` on the host (or set the variables in the platform's secret store) and fill every value. Set `HYD_ENVIRONMENT=staging` or `production`, `HYD_ALLOWED_ORIGINS` and `HYD_PORTAL_BASE_URL` to the real HTTPS origin, and `FORWARDED_ALLOW_IPS` to the proxy's address.
2. Build and start: `docker compose -f infra/docker-compose.yml --env-file .env up -d --build`. The `migrate` service runs `hyd migrate` before the API and worker start.
3. Create the first administrator (the operator types the password; nothing is stored in files):
   `docker compose -f infra/docker-compose.yml --env-file .env run --rm api hyd create-admin --email <owner email> --name "<display name>"`
4. Load default configuration (roles, sequences, settings) if not already present: `... run --rm api hyd seed-config`.
5. Sign in, enable two-step sign-in, fill **Settings → Organization**, numbering, tax rates (accounts review), terms and templates. Invite the second management account from **People**.
6. Point the reverse proxy at the `web` service (port 3000). Only the web service needs to be public; the API, database, Redis and storage stay on the private network.
7. Check health: `curl -fsS https://<host>/login` and from inside the network `curl -fsS http://api:8000/health`.

## Updating

1. Take a backup ([backup-restore.md](backup-restore.md)).
2. `git pull` the approved release tag, then `docker compose ... up -d --build`. Migrations run first; if they fail, the API does not start and the previous containers keep serving until replaced.
3. Smoke test sign-in, a project page and the client portal. If anything fails, follow [rollback.md](rollback.md).
