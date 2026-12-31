# Security model

## Threats considered

Staff reaching projects they are not assigned to; staff approving their own money movements; clients seeing internal costs, unpublished media or other projects; guessed IDs; stolen or shared client links; CSRF; session theft; malicious uploads; location privacy; replayed or duplicated offline submissions; leaked secrets in the repository.

## Controls

| Area | Control | Where |
|---|---|---|
| Staff sign-in | Argon2id password hashes, minimum 12 characters with 3 character classes, generic error messages, lockout after repeated failures (HTTP 429; attempts sent at the same moment are all counted), at most two password checks at once per process, optional TOTP two-step sign-in (can be required for administrators; turning it off needs the password and a code, wrong attempts count towards the lockout, and a reset by an administrator ends the person's sessions; both are audited) | `core/security.py`, `routers/auth.py` |
| Staff sessions | Random token in an HttpOnly, Secure, SameSite=Lax cookie, stored hashed; absolute (12 h) and idle (2 h) expiry; sign out this device or everywhere; administrators can revoke a person's sessions | `routers/auth.py`, `routers/admin.py` |
| CSRF | Every unsafe request needs the `x-csrf-token` header bound to the session | `core/deps.py` |
| Authorization | Permission union across roles, grant/deny overrides (deny wins), project membership checks, 404 for out-of-scope records, cost fields stripped without `costing.view` | `core/deps.py`, `core/serialize.py` |
| Segregation of duties | `ensure_independent()` blocks self-approval of payments, reversals, bills, change orders, task work and more | [permissions.md](permissions.md) |
| Client access | Unguessable link token and a separate 8-character code, both hashed; 5 failed codes lock the grant for 15 minutes; rotate, extend, unlock and revoke; client cookie is HttpOnly, SameSite=Strict and scoped to `/api/v1/portal`; nothing project-specific is returned before verification; the token is removed from the address bar after verification | `routers/portal.py`, `routers/client_access.py` |
| Client data scope | Portal serializers expose only published, client-safe fields; quotations show only issued snapshots; no costing, GPS, internal notes or staff contact beyond the assigned manager | `routers/portal.py` |
| Uploads | Size and pixel limits, content sniffing (rejects disguised files), optional ClamAV scan (fails closed: if the configured scanner is unreachable, uploads are refused), EXIF/GPS metadata stripped from photos, private bucket, short-lived signed URLs, downloads only through authorized routes | `services/media.py` |
| Attendance privacy | Location is read once per tap; no background tracking; readings outside policy go to a reviewer rather than being rejected silently | `core/geo.py`, `lib/geo.ts` |
| Idempotency | `Idempotency-Key` on payments, invoice issue, client responses and offline drafts; attendance taps carry their own key | `core/common.py` |
| Audit | Append-only `audit_events` (database trigger blocks update/delete); every approval, money movement, access change and publication is recorded with actor and authority | migration `0001` |
| Headers | `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, restrictive `Permissions-Policy`; the portal sends `X-Robots-Tag: noindex` | `apps/web/next.config.ts`, `hyd/main.py` |
| Offline cache | Service worker caches only static assets and the app shell, never `/api/` or `/p/`; sign-out clears queued drafts for that user | `public/sw.js`, `lib/offline.ts` |
| Secrets | Configuration from environment only; `.env.example` has placeholders; `scripts/scan_sensitive.py` runs in CI | `.env.example`, CI |
| Reverse proxy | Uvicorn trusts `X-Forwarded-*` only from `FORWARDED_ALLOW_IPS` | `infra/docker/api.Dockerfile` |

## Before production (needs owner approval)

- TLS termination and HSTS at the reverse proxy; set `HYD_COOKIE_SECURE=true` (default).
- Generate `HYD_SECRET_KEY` and storage keys in the hosting secret store, never in files committed to git. See [runbooks/secrets.md](runbooks/secrets.md).
- Enable two-step sign-in for both management accounts.
- Decide retention periods for attendance locations, client sessions and audit records.
- Run ClamAV (`--profile clamav`) or an equivalent scanner and set `HYD_CLAMAV_HOST`.
- Penetration test and load test on the staging environment.
