# Backup and restore

On the AWS server, backups run nightly by themselves: see [aws-lightsail.md](aws-lightsail.md). The commands below are for other hosts.

## What to back up

| Data | How | Frequency (suggested) |
|---|---|---|
| PostgreSQL (all business records, audit) | `pg_dump -Fc` | daily, plus before every release |
| Object storage bucket (photos, PDFs, bills, documents) | bucket versioning or `mc mirror` / provider replication | daily |
| Configuration | `.env` / secret store export (kept outside git) | on change |

Keep at least 30 daily and 12 monthly copies in a different location from the server. Encrypt backups at rest.

## Database backup

```bash
docker compose -f infra/docker-compose.yml --env-file .env exec -T postgres \
  pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" > hyd-$(date +%F).dump
```

## Restore

```bash
# 1. stop writers
docker compose -f infra/docker-compose.yml --env-file .env stop api worker web
# 2. restore into a fresh database
docker compose ... exec -T postgres dropdb -U "$POSTGRES_USER" --if-exists hyd_restore
docker compose ... exec -T postgres createdb -U "$POSTGRES_USER" hyd_restore
docker compose ... exec -T postgres pg_restore -U "$POSTGRES_USER" -d hyd_restore --no-owner < hyd-YYYY-MM-DD.dump
# 3. verify counts (projects, quotation_versions, audit_events, users) and alembic_version
# 4. switch POSTGRES_DB to hyd_restore (or rename databases), then run migrations and start
docker compose ... run --rm migrate && docker compose ... up -d
```

Restore the object storage bucket from the same point in time so file references match.

## Restore drill record

2026-12-17, development container: `pg_dump -Fc` of the e2e database (346 KB) restored with `pg_restore --no-owner` into a new database. Source and restored copies both had 1 project, 1 quotation version, 28 audit events, 7 users and Alembic head `0001`; `hyd migrate` on the restored copy was a no-op. Repeat this drill on staging before go-live and every quarter.
