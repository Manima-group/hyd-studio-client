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

## Run on 2026-12-31, with the screens of the approved client demo

Local run in the development container, against the production web build. Backend tests: 139 passed. Web unit tests: 24 passed. Browser tests: 40 passed, 2 skipped (desktop + Pixel 7). Lint, types, translations (1,976 keys in en, te and hi) and the sensitive-content scan passed.

## Run on 2026-12-31, with automatic invoices and the document template

Local run in the development container, against the production web build. Every backend, web unit and browser test passed, with two browser tests skipped (language selector on mobile, one-way quote approval runs once). Migration 0006 was applied, undone and applied again. Lint, types, translations (2,087 keys in en, te and hi) and the sensitive-content scan passed. With the sample data on the same machine: saving a 60-line quotation with its invoices took 37 ms, its PDF 350 ms, a stamped invoice PDF 44 ms (medians of 12).

### With several owners and automatic invoices

Backend tests: 165 passed. Web unit tests: 24 passed. Browser tests: 50 passed, 2 skipped (desktop + Pixel 7). `tests/test_whole_workflow.py` takes one client from the first call to after-sales service. At each main step every role that should not be able to do it tries first and is refused, then the right role does it. At the end nothing is left waiting for anybody except the one open service request.

## What the browser tests cover

- A quotation asks for GST and the payment split; its invoices follow a change of price, split and GST; terms are ticked, cleared and added; after the client approves, an invoice is edited, sent and paid, and the rest is split again (`e2e/billing.spec.ts`).
- The owner changes the look and wording of documents, opens a preview, and adds and removes a saved term.

- For each of the seven roles: the menu holds exactly the pages that role should have, and each opens without an error, a refused request, untranslated text or sideways scrolling, on a desktop and a phone (`e2e/roles.spec.ts`).
- The owner invites a person; they choose a password, a wrong one is refused, they sign in and see only their role; the link cannot be used twice; switching them off ends their access at once.

- Unauthenticated visitors are redirected to sign-in.
- Owner signs in, sees the dashboard and credit line, opens the sample project and switches workspace tabs (URL keeps the tab).
- Language switch to Telugu translates navigation.
- A worker sees no Finance link and Settings answers "no permission".
- Portal shows no project or client data before the code is verified; wrong code refused; right code opens the project; no reject button.
- A client asks for a 10% discount; the owner is led to the request from the notification, revises with a percentage, and the client sees the original price crossed out, the discount and the final price.
- Staff issue a package quotation; the client sees exactly three choices, approval needs the confirmation tick, and the response is recorded.

## Not yet evidenced

- Load and performance test on the chosen hosting (NOT STARTED). A local run on 2026-12-30 is recorded in [runbooks/aws-lightsail.md](runbooks/aws-lightsail.md#size).
- Real-device review on owner phones and tablets, and 320 px layouts (needs owner devices).
- Fluent review of Telugu and Hindi.
- Owner UAT of the full enquiry → warranty journey.
