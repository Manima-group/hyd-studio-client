# Secrets setup

| Secret | Purpose | How to create |
|---|---|---|
| `HYD_SECRET_KEY` | Signs and hashes session and access tokens | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `POSTGRES_PASSWORD` | Database password | password manager generator, 24+ characters |
| `HYD_S3_ACCESS_KEY` / `HYD_S3_SECRET_KEY` | Private bucket access (least privilege: one bucket, no public ACLs) | from the storage provider console |
| First administrator password | Typed by the operator at `hyd create-admin` | never stored in files |

Rules:

- Keep secrets in the hosting platform's secret store or a root-only `.env` on the server. Never commit them; `.gitignore` excludes `.env*` and CI runs `scripts/scan_sensitive.py`.
- Rotate `HYD_SECRET_KEY` and storage keys at least yearly and after any suspected leak. Rotating `HYD_SECRET_KEY` signs everyone out and invalidates client links, so issue new client access afterwards.
- Development and test values (for example in CI) must never be reused in staging or production.
