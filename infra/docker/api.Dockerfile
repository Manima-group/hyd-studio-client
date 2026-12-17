# HYD Studio API and background worker (same image, different command).
FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# tesseract-ocr is only used when HYD_OCR_MODE is set to legacy/lstm; libgl/libglib are OpenCV runtime libraries.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libglib2.0-0 libgl1 curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 hyd
WORKDIR /app
COPY apps/api/requirements.lock ./requirements.lock
RUN pip install -r requirements.lock
COPY apps/api/pyproject.toml ./
COPY apps/api/hyd ./hyd
COPY migrations /migrations
RUN pip install --no-deps . && mkdir -p /app/var && chown -R hyd:hyd /app/var
USER hyd
ENV HYD_MIGRATIONS_DIR=/migrations
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://localhost:8000/health || exit 1
# --proxy-headers trusts X-Forwarded-* only from the addresses in FORWARDED_ALLOW_IPS (the reverse proxy).
CMD ["sh", "-c", "uvicorn hyd.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
