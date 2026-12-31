# Dependency and licence record

Recorded on 2026-12-17 from the locked dependency sets (`apps/api/requirements*.lock`, `apps/web/package-lock.json`). CI fails if a Python dependency under GPLv3 or AGPL is introduced (`pip-licenses --fail-on`).

## Notes for the owner

- **LGPL-3.0** packages (`fpdf2`, `psycopg`, `psycopg-binary`) are used unmodified as separately installed libraries, which LGPL permits in proprietary software. Keep them as normal pip dependencies (do not vendor or statically merge their code).
- **MPL-2.0** (`certifi`, `pathspec`): file-level copyleft; used unmodified.
- **Noto fonts** (`apps/api/hyd/assets/fonts`) are under the SIL Open Font License 1.1 (`OFL.txt` alongside). They are embedded in generated PDFs, which the OFL allows.
- **Caveat** (`apps/api/hyd/assets/fonts/Caveat.ttf`), used for the signature line on PDFs, is under the SIL Open Font License 1.1 (`OFL-Caveat.txt` alongside).
- **Tesseract OCR** (system package in the API image, Apache-2.0) is only invoked when `HYD_OCR_MODE` is `legacy` or `lstm`. Default is `off`.
- Container base images: `python:3.12-slim-bookworm`, `node:22-bookworm-slim`, `postgres:16-alpine`, `redis:7-alpine` (Redis 7.x is BSD-3), `minio/minio` (AGPL-3.0, run unmodified as a separate network service for development/staging object storage; use a managed S3-compatible service in production if AGPL network-use terms are a concern), `clamav/clamav` (GPL-2.0, optional separate service).

## Web (direct dependencies)

| Package | Version | Licence | Use |
|---|---|---|---|
| @playwright/test | 1.66.0 | Apache-2.0 | dev |
| @tailwindcss/postcss | 4.3.5 | MIT | dev |
| @testing-library/jest-dom | 8.0.0 | MIT | dev |
| @testing-library/react | 16.3.3 | MIT | dev |
| @testing-library/user-event | 14.6.15 | MIT | dev |
| @types/node | 22.20.8 | MIT | dev |
| @types/react | 19.3.4 | MIT | dev |
| @types/react-dom | 19.3.0 | MIT | dev |
| @vitejs/plugin-react | 6.3.1 | MIT | dev |
| eslint | 10.17.0 | MIT | dev |
| eslint-config-next | 16.5.3 | MIT | dev |
| jsdom | 31.3.0 | MIT | dev |
| lucide-react | 1.94.0 | ISC | runtime |
| next | 16.5.3 | MIT | runtime |
| react | 19.3.1 | MIT | runtime |
| react-dom | 19.3.1 | MIT | runtime |
| tailwindcss | 4.3.5 | MIT | dev |
| typescript | 6.0.3 | Apache-2.0 | dev |
| vitest | 5.1.2 | MIT | dev |

## API (Python, full resolved set including dev tools)

| Name                   | Version    | License                                            |
|------------------------|------------|----------------------------------------------------|
| opencv-python-headless | 5.1.0.95   | Apache 2.0; Apache Software License                |
| uharfbuzz              | 0.57.0     | Apache License 2.0                                 |
| pytesseract            | 0.3.13     | Apache License 2.0; Apache Software License        |
| s3transfer             | 0.19.4     | Apache License 2.0; Apache Software License        |
| uvloop                 | 0.24.0     | Apache Software License; MIT License               |
| boto3                  | 1.45.2     | Apache-2.0                                         |
| botocore               | 1.45.2     | Apache-2.0                                         |
| coverage               | 7.18.0     | Apache-2.0                                         |
| opentelemetry-api      | 1.46.2     | Apache-2.0                                         |
| python-multipart       | 0.0.36     | Apache-2.0                                         |
| tzdata                 | 2026.6     | Apache-2.0                                         |
| packaging              | 26.4       | Apache-2.0 OR BSD-2-Clause                         |
| cryptography           | 51.0.1     | Apache-2.0 OR BSD-3-Clause                         |
| Pygments               | 2.21.0     | BSD-2-Clause                                       |
| rq                     | 3.1.0      | BSD-2-Clause                                       |
| MarkupSafe             | 3.0.4      | BSD-3-Clause                                       |
| click                  | 8.5.1      | BSD-3-Clause                                       |
| httpcore               | 1.0.9      | BSD-3-Clause                                       |
| httpx                  | 0.29.0     | BSD-3-Clause                                       |
| idna                   | 3.22       | BSD-3-Clause                                       |
| pycparser              | 3.12       | BSD-3-Clause                                       |
| pypdf                  | 7.4.0      | BSD-3-Clause                                       |
| python-dateutil        | 4.0.0      | BSD-3-Clause                                       |
| python-dotenv          | 1.2.4      | BSD-3-Clause                                       |
| starlette              | 1.10.0     | BSD-3-Clause                                       |
| uvicorn                | 0.58.0     | BSD-3-Clause                                       |
| websockets             | 17.4       | BSD-3-Clause                                       |
| numpy                  | 2.5.5      | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pypdfium2              | 5.15.2     | BSD-3-Clause, Apache-2.0, dependency licenses      |
| dnspython              | 2.9.2      | ISC                                                |
| fpdf2                  | 2.9.0      | LGPL-3.0-only                                      |
| psycopg                | 3.3.10     | LGPL-3.0-only                                      |
| psycopg-binary         | 3.3.10     | LGPL-3.0-only                                      |
| Mako                   | 1.4.3      | MIT                                                |
| PyOTP                  | 2.12.5     | MIT                                                |
| SQLAlchemy             | 2.1.10     | MIT                                                |
| alembic                | 1.20.1     | MIT                                                |
| annotated-doc          | 0.0.7      | MIT                                                |
| annotated-types        | 0.8.0      | MIT                                                |
| anyio                  | 4.16.0     | MIT                                                |
| argon2-cffi            | 25.1.0     | MIT                                                |
| argon2-cffi-bindings   | 26.2.0     | MIT                                                |
| ast_serialize          | 0.13.1     | MIT                                                |
| charset-normalizer     | 3.5.3      | MIT                                                |
| croniter               | 8.0.0      | MIT                                                |
| fastapi                | 0.168.1    | MIT                                                |
| fonttools              | 4.69.1     | MIT                                                |
| httptools              | 0.9.0      | MIT                                                |
| iniconfig              | 2.3.1      | MIT                                                |
| librt                  | 0.17.0     | MIT                                                |
| mypy                   | 2.5.0      | MIT                                                |
| mypy_extensions        | 1.2.0      | MIT                                                |
| pdfminer.six           | 20260107   | MIT                                                |
| pydantic               | 2.14.4     | MIT                                                |
| pydantic-settings      | 2.16.4     | MIT                                                |
| pydantic_core          | 2.50.5     | MIT                                                |
| pytest                 | 9.2.0      | MIT                                                |
| pytest-cov             | 7.1.0      | MIT                                                |
| redis                  | 8.2.1      | MIT                                                |
| ruff                   | 0.17.7     | MIT                                                |
| typing-inspection      | 0.4.5      | MIT                                                |
| urllib3                | 2.8.1      | MIT                                                |
| pdfplumber             | 0.11.11    | MIT License                                        |
| cffi                   | 2.1.1      | MIT-0                                              |
| pillow                 | 13.0.0     | MIT-CMU                                            |
| PyYAML                 | 6.0.5      | MIT; MIT License                                   |
| h11                    | 0.16.0     | MIT; MIT License                                   |
| jmespath               | 1.1.0      | MIT; MIT License                                   |
| pluggy                 | 1.7.0      | MIT; MIT License                                   |
| watchfiles             | 1.3.0      | MIT; MIT License                                   |
| certifi                | 2026.11.20 | MPL-2.0; Mozilla Public License 2.0 (MPL 2.0)      |
| pathspec               | 1.1.1      | Mozilla Public License 2.0 (MPL 2.0)               |
| typing_extensions      | 4.16.0     | PSF-2.0                                            |
| email-validator        | 2.4.0      | The Unlicense (Unlicense); Unlicense               |
