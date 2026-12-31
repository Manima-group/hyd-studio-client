#!/usr/bin/env python3
"""Writes infra/aws/.env on the server from /etc/hyd/launch.env and AWS Parameter Store.

Secrets are generated on the first run and kept in Parameter Store (encrypted), so a replacement server gets the same
ones. Prints "changed" when the file changed, so update.sh knows to restart the app.
"""

import json
import os
import secrets
import shlex
import sys
from pathlib import Path

import boto3

LAUNCH = Path(os.environ.get("HYD_LAUNCH_FILE", "/etc/hyd/launch.env"))
TARGET = Path(os.environ.get("HYD_ENV_FILE", Path(__file__).resolve().parent / ".env"))


def launch_settings() -> dict[str, str]:
    pairs = (line.split("=", 1) for line in LAUNCH.read_text().splitlines() if "=" in line)
    return {k: "".join(shlex.split(v)) if v.startswith('"') else v for k, v in pairs}


def stored_secrets(ssm, name: str) -> dict[str, str]:
    try:
        return json.loads(ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"])
    except ssm.exceptions.ParameterNotFound:
        new = {"HYD_SECRET_KEY": secrets.token_urlsafe(48), "POSTGRES_PASSWORD": secrets.token_hex(24)}
        ssm.put_parameter(Name=name, Type="SecureString", Value=json.dumps(new), Overwrite=False)
        return new


def shared_buffers() -> str:
    gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
    return "256MB" if gb < 3 else "1GB" if gb < 6 else "2GB"


def main() -> None:
    launch = launch_settings()
    ssm = boto3.client("ssm", region_name=launch["AWS_DEFAULT_REGION"], endpoint_url=os.environ.get("HYD_SSM_ENDPOINT"))
    domain = ssm.get_parameter(Name=launch["HYD_SETTINGS"] + "/domain")["Parameter"]["Value"].strip().lower()
    if domain == "auto":
        # sslip.io answers <address>.sslip.io with that address, which is enough for a real HTTPS certificate.
        domain = launch["HYD_PUBLIC_IP"].replace(".", "-") + ".sslip.io"
    region = launch["AWS_DEFAULT_REGION"]
    values = {
        "HYD_DOMAIN": domain,
        "HYD_CONTACT_EMAIL": launch["HYD_OWNER_EMAIL"],
        "HYD_S3_REGION": region,
        "HYD_S3_ENDPOINT_URL": f"https://s3.{region}.amazonaws.com",
        "HYD_S3_BUCKET": launch["HYD_S3_BUCKET"],
        "HYD_BACKUP_BUCKET": launch["HYD_BACKUP_BUCKET"],
        "PG_SHARED_BUFFERS": shared_buffers(),
        **stored_secrets(ssm, launch["HYD_SETTINGS"] + "/secrets"),
    }
    # Optional extra settings, for example an error-tracking key: one NAME=value per line.
    extra = LAUNCH.with_name("extra.env")
    text = "".join(f"{k}={v}\n" for k, v in values.items()) + (extra.read_text() if extra.exists() else "")
    if TARGET.exists() and TARGET.read_text() == text:
        return
    fd = os.open(TARGET, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    print("changed")


if __name__ == "__main__":
    sys.exit(main())
