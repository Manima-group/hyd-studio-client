# Tests

Tests live next to the code they exercise:

| Suite | Location | Runner |
|---|---|---|
| API unit, integration and security tests | `apps/api/tests/` | pytest |
| Web unit tests | `apps/web/tests/unit/` | vitest |
| Browser end-to-end (desktop and mobile) | `apps/web/e2e/` | Playwright |
| Repository scans | `scripts/scan_sensitive.py`, `packages/contracts/export_openapi.py --check` | Python |

All fixtures are synthetic (`@example.com` addresses, "Sample"/"Test" names). Never add real client data, photos or bills here. Commands are in the top-level README; latest results are in `docs/test-evidence.md`.
