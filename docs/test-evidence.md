# Test evidence

Run on 2026-12-17 in the development container (Linux, Python 3.13 venv, Node 22, PostgreSQL 16, Redis 7, Google Chrome for Playwright). All results below are from that run.

| Check | Command | Result |
|---|---|---|
| Backend lint | `cd apps/api && ruff check . ../../packages/contracts` | passed |
| Backend tests | `cd apps/api && TEST_DATABASE_URL=… HYD_SECRET_KEY=… pytest` | **59 passed** |
| OpenAPI contract current | `apps/api/.venv/bin/python packages/contracts/export_openapi.py --check` | up to date (250 paths) |
| Python licences | `pip-licenses --fail-on="GPLv3;AGPL;…"` | passed |
| Web lint | `cd apps/web && npx eslint . --max-warnings 0` | passed, 0 warnings |
| Web typecheck | `npx tsc --noEmit` | passed |
| Translation completeness | `npm run i18n:check` | 1,371 keys in en, te and hi |
| Web unit tests | `npm test` | **22 passed** (format, links, i18n, API client, toasts) |
| Production build | `npm run build` | passed, 27 routes |
| Browser tests | `E2E_DATABASE_URL=… HYD_SECRET_KEY=… CHROME_PATH=/usr/bin/google-chrome npm run test:e2e` | **14 passed, 2 skipped** (desktop + Pixel 7; skips: language selector on mobile, one-way quote approval runs once) |
| Sensitive-content scan | `python3 scripts/scan_sensitive.py` | passed |
| API image | `docker build -f infra/docker/api.Dockerfile .` | built and smoke-tested (`/health`, migrations, branding endpoint). In this sandbox the Debian package step could not reach the Debian mirror, so the verification build skipped the `apt-get` layer; CI builds the full image |
| Web image | `docker build -f infra/docker/web.Dockerfile .` | built; served `/login` (200), proxied `/api/v1/public/branding`, sent `X-Robots-Tag: noindex` on `/p/*` |
| Compose file | `docker compose -f infra/docker-compose.yml --env-file <test env> config -q` | valid |
| Backup/restore drill | see [runbooks/backup-restore.md](runbooks/backup-restore.md) | restored database matched source row counts and migration head |

## What the browser tests cover

- Unauthenticated visitors are redirected to sign-in.
- Owner signs in, sees the dashboard and credit line, opens the sample project and switches workspace tabs (URL keeps the tab).
- Language switch to Telugu translates navigation.
- A worker sees no Finance link and Settings answers "no permission".
- Portal shows no project or client data before the code is verified; wrong code refused; right code opens the project; no reject button.
- A client asks for a 10% discount; the owner is led to the request from the notification, revises with a percentage, and the client sees the original price crossed out, the discount and the final price.
- Staff issue a package quotation; the client sees exactly three choices, approval needs the confirmation tick, and the response is recorded.

## Load, browser and Lighthouse tests

2026-12-31, on a test machine, not on the live server. Database, Redis, API (2 processes) and web server shared 2 x86 cores, with
about 3 years of made-up data (250 projects, 1,500 enquiries, 15,000 photos, 150,000 audit events). Each virtual person opens a
screen every 3 to 8 seconds without a pause.

| People at once | Requests/s | Half under | 95% under | Slowest | Failed | Processor |
|---|---|---|---|---|---|---|
| 25 | 19 | 16 ms | 68 ms | 129 ms | 0 | about 22% |
| 50 | 40 | 15 ms | 56 ms | 361 ms | 0 | about 37% |
| 100 | 76 | 16 ms | 64 ms | 432 ms | 0 | about 57% |
| 150 | 116 | 58 ms | 251 ms | 938 ms | 0 | about 88% |
| 200 | 98 | 658 ms | 1,310 ms | 2,407 ms | 0 | 100% |

Repeat it with [tests/load](../tests/load): `seed_volume.py`, then `locustfile.py`, and `ui_load.mjs` for real browsers.
Lighthouse on an emulated mid-range phone with slow 4G: sign-in 99, dashboard 88, projects 95, one project 88, photos 92, visits 92.

## Not yet evidenced

- Load and performance test on the chosen hosting (NOT STARTED, see above for the test machine). A local run on 2026-12-30 is recorded in [runbooks/aws.md](runbooks/aws.md#size-and-cost).
- Real-device review on owner phones and tablets, and 320 px layouts (needs owner devices).
- Fluent review of Telugu and Hindi.
- Owner UAT of the full enquiry → warranty journey.
