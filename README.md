# HYD Studio

Interior project operations platform: enquiries, assigned site visits, site measurement, estimates, quotations with client acceptance, change orders, planning and verified progress, GPS-assisted attendance, procurement, bills, invoices and offline payments, a private client portal, quality, handover and warranty. Responsive PWA in English, Telugu and Hindi.

- **Web**: Next.js 16 (App Router, TypeScript, Tailwind CSS 4) in `apps/web`
- **API**: Python 3.12+, FastAPI, SQLAlchemy 2, Alembic in `apps/api`
- **Data**: PostgreSQL 16, Redis 7 (background jobs), private file storage (Amazon S3 in production, a local volume in development)

Documentation: [engineering plan](docs/engineering-plan.md) · [requirements checklist](docs/requirements-checklist.md) · [traceability](docs/traceability.md) · [permissions](docs/permissions.md) · [security](docs/security.md) · [languages](docs/i18n.md) · [test evidence](docs/test-evidence.md) · [licences](docs/licenses.md) · runbooks ([AWS go-live](docs/runbooks/aws.md), [development copy](docs/runbooks/development.md), [deploy](docs/runbooks/deploy.md), [backup/restore](docs/runbooks/backup-restore.md), [rollback](docs/runbooks/rollback.md), [incident](docs/runbooks/incident.md), [debugging](docs/runbooks/debugging.md), [secrets](docs/runbooks/secrets.md)) · user guides ([admin](docs/user-guide/admin.md), [staff](docs/user-guide/staff.md), [client](docs/user-guide/client.md))

## Quick start with Docker

```bash
scripts/dev_start.sh
```

This makes a private `.env`, starts everything, and adds sample projects and one sample login per role. It prints the address and the password at the end. Nothing in it touches the live app. The same copy can run in the cloud for free: see [the development guide](docs/runbooks/development.md).

To start empty instead: `cp .env.example .env`, replace every placeholder, start with `docker compose -f infra/docker-compose.yml --env-file .env up --build -d`, then run `hyd seed-config` and `hyd create-admin --email you@example.com --name "Owner"` with `docker compose ... run --rm api`. There is no default account or password.

Optional malware scanning: `docker compose -f infra/docker-compose.yml --profile clamav up -d` and set `HYD_CLAMAV_HOST=clamav`.

## Local development (without Docker)

Prerequisites: Python 3.12+, Node 22, PostgreSQL 16, Redis 7.

```bash
# API
cd apps/api
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.lock && pip install --no-deps -e .
export HYD_SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
export HYD_DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/hyd
export HYD_COOKIE_SECURE=false HYD_STORAGE_BACKEND=local
hyd migrate && hyd seed-config
HYD_DEV_PASSWORD='<a synthetic password>' hyd dev-fixtures   # optional sample data, development/test only
uvicorn hyd.main:create_app --factory --reload --port 8000
hyd worker                                                   # in another terminal (or HYD_JOBS_INLINE=true)

# Web
cd apps/web
npm ci
HYD_API_ORIGIN=http://localhost:8000 npm run dev
```

`hyd dev-fixtures` creates one sample account per role (`<role>@example.com`, all with the password you supplied) and a sample project. It refuses to run unless `HYD_ENVIRONMENT` is `development` or `test`. For three full sample projects like those in the client demo, start the app and then run `python scripts/sample_data.py` with the same `HYD_DEV_PASSWORD`; it enters them through the API, and only on localhost.

## Tests and checks

```bash
# API (needs a disposable PostgreSQL database)
cd apps/api && TEST_DATABASE_URL=postgresql+psycopg://<user>:<pw>@localhost:5432/hyd_test HYD_SECRET_KEY=<32+ chars> pytest
ruff check .

# Web
cd apps/web
npm run lint && npm run typecheck && npm run i18n:check && npm test && npm run build

# Browser tests (starts the API and the built web app; wipes the e2e database)
E2E_DATABASE_URL=postgresql+psycopg://<user>:<pw>@localhost:5432/hyd_e2e HYD_SECRET_KEY=<32+ chars> npm run test:e2e

# Repository checks
python3 scripts/scan_sensitive.py
apps/api/.venv/bin/python packages/contracts/export_openapi.py --check
```

CI runs all of these on every pull request (`.github/workflows/ci.yml`).

## Supported browsers

Current Chrome, Edge, Safari and Firefox on desktop; Chrome on Android and Safari on iOS 16+. Location for attendance needs HTTPS (or localhost) and the browser's location permission.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `HYD_SECRET_KEY must be set` | Set a random value of at least 32 characters |
| Signed in but immediately signed out on http://localhost | Set `HYD_COOKIE_SECURE=false` for local HTTP only |
| Uploads refused with "security scanner is unavailable" | `HYD_CLAMAV_HOST` is set but ClamAV is not running; start the `clamav` profile or unset the variable |
| Bill values not suggested | Default extraction reads PDF text only; photos need `HYD_OCR_MODE=legacy` (owner decision, see docs/security.md) |
| Web shows "Service unavailable" | The API is not reachable at `HYD_API_ORIGIN` |

## Limitations and release blockers

Not production-ready until the owner approves: tax and invoicing rules (accounts review), Telugu and Hindi wording (fluent review), privacy and retention periods, branded document formats, device compatibility on real phones, a load test, and UAT of the full enquiry-to-warranty journey. See the open items in [docs/requirements-checklist.md](docs/requirements-checklist.md). Nothing here deploys to production on its own.

Technology by Manima AI-Tech Solutions.
