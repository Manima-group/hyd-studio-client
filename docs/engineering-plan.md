# Engineering plan and architecture decisions

## Scope

The complete HYD Studio operations platform from the master build prompt: CRM and enquiries, site survey and room-wise measurement, owner estimation and budgets, quotation builder with client acceptance (approve / request correction / request new quotation, never reject), design versions, change orders, planning and verified progress, GPS-assisted attendance, procurement and stock, bills with local extraction, invoices and offline payments, private client portal, photos and publications, quality, handover, warranty and service, reports, audit, administration, a responsive PWA in English, Telugu and Hindi, and local infrastructure, CI and documentation.

## Repository layout

| Path | Contents |
|---|---|
| `apps/api` | FastAPI app (`hyd/`): `core/` (config, security, permissions, workflow state machines, money, geo, errors), `models/` (SQLAlchemy, 89 tables), `routers/` (one per domain), `services/` (PDF, media, extraction, jobs, storage), `cli.py`; pytest suite in `tests/` |
| `apps/web` | Next.js App Router: `(staff)` routes, `/p` client portal, `components/` (UI kit, project workspace tabs, portal), `lib/` (API client, i18n, offline queue, formatting), `public/sw.js`; vitest and Playwright tests |
| `packages/contracts` | Exported OpenAPI schema (`openapi.json`) with a CI freshness check |
| `migrations` | Alembic environment and versioned migrations |
| `infra` | Dockerfiles and `docker-compose.yml` (Postgres, Redis, MinIO, migrate, API, worker, web, optional ClamAV) |
| `docs` | This plan, traceability, requirements checklist, permissions, security, i18n, licences, runbooks, user guides, test evidence |
| `scripts` | `scan_sensitive.py` (secrets, personal data, no-reject rule) |

## Architecture decisions (ADRs)

1. **Modular monolith.** One FastAPI service with domain routers and one Postgres database. Simpler to operate for a small team; boundaries are kept by module and by permission checks, so a later split is possible.
2. **Server-authoritative workflow.** Every status change goes through `core/workflow.py` transition tables. The client cannot set a status directly. Invalid transitions return `invalid_state`.
3. **Optimistic locking.** Mutable business records carry `row_version`; stale writes return `409 stale_version`.
4. **Exact money.** All amounts are `Decimal` in Python and `NUMERIC` in Postgres, sent to the browser as strings and only formatted there. Rounding is half-up to paise at defined points (line, tax component, document).
5. **Immutable issued documents.** Issuing a quotation or invoice stores a snapshot and a generated PDF with a hash. Revisions create new versions; client acceptance binds to an exact version and row version.
6. **Authorization = permissions ∪ roles, scoped by project.** One staff identity holds any number of roles; per-person grant/deny overrides apply on top (deny wins). Project scope is checked on every request and out-of-scope resources answer 404. Costing fields are stripped from serializers unless `costing.view`.
7. **Segregation of duties in code.** `ensure_independent()` stops the same person approving what they recorded, whatever roles they hold. See [permissions.md](permissions.md).
8. **Cookie sessions + CSRF.** Staff and client sessions are separate HttpOnly cookies (client cookie is path-scoped to `/api/v1/portal`). Unsafe methods need the `x-csrf-token` header. The web app proxies `/api/v1/*` to the API so cookies stay first-party.
9. **Private client access.** A random link token plus a separate short code, both stored as hashes, with lockout and rotation. Nothing about the project is returned before the code is verified.
10. **Private object storage.** Uploads go to an S3-compatible private bucket (MinIO locally). Files are type-sniffed, size and pixel limited, optionally virus-scanned, and photos have location metadata stripped. Downloads go through authorized API routes.
11. **Background jobs on Redis (RQ)** for PDFs, image derivatives and bill extraction, enqueued only after the transaction commits. Tests and single-process dev can run jobs inline.
12. **No external AI.** Bill extraction is PDF text plus rules by default; optional local Tesseract only when the owner enables it. No network calls.
13. **Idempotency.** Payment recording, invoice issue, client responses and offline drafts accept an `Idempotency-Key`; retries return the original outcome.
14. **Append-only audit.** `audit_events` has a database trigger that blocks update and delete.
15. **Offline-capable PWA.** The service worker caches the app shell only (never `/api/` or the portal). Field actions (task updates, daily reports, attendance taps) queue in IndexedDB and sync with their idempotency keys.
16. **Translations as typed dictionaries.** `en.ts` defines the key type; `te.ts` and `hi.ts` must cover every key with the same placeholders, enforced by `npm run i18n:check` and a unit test. PDFs embed Noto fonts with HarfBuzz shaping for Telugu and Devanagari.

## Build sequence (dependencies, not deferrals)

1. Foundation: config, database, migrations, auth, permissions, audit, errors, idempotency.
2. CRM → projects → survey and measurements → estimates and budgets → quotations and acceptance → change orders.
3. Planning and verified progress → attendance → procurement and stock → bills and extraction → invoices and payments.
4. Media and publications → client portal → quality, handover, warranty and service → reports.
5. Web app: shell and auth → project workspace tabs → global staff pages → client portal → translations.
6. Tests (backend, unit, browser), infrastructure, CI, documentation.

All steps are complete in this branch; see [requirements-checklist.md](requirements-checklist.md) for status and evidence.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Tax and invoicing rules differ from the owner's accountant's practice | Tax rates are data, approved before use; formats and rounding documented; owner review is a release blocker |
| Telugu and Hindi wording is machine-assisted | Marked for fluent review in [i18n.md](i18n.md); keys are stable so corrections are text-only |
| GPS accuracy indoors | Policy routes inaccurate or denied readings to human review instead of rejecting; thresholds configurable |
| Bill photos too poor for extraction | Extraction only suggests; every value is editable and nothing is approved automatically |
| Small team cannot satisfy two-person rules | Items wait in Approvals for an eligible person; owner can grant a second person the needed permission |
| MinIO licence (AGPL) for production storage | Use a managed S3-compatible bucket in production; MinIO is for local/staging |
| No load test yet | Listed as NOT STARTED in the checklist; run before go-live on the chosen hosting |
