"""Writes the API's OpenAPI schema to packages/contracts/openapi.json.

Run from the repository root:  apps/api/.venv/bin/python packages/contracts/export_openapi.py
CI runs it with --check and fails if the committed schema is out of date.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HYD_SECRET_KEY", "openapi-export-only-not-a-real-secret-000")

from hyd.main import create_app  # noqa: E402

OUT = Path(__file__).resolve().parent / "openapi.json"


def render() -> str:
    app = create_app()
    schema = app.openapi()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            sys.exit("packages/contracts/openapi.json is out of date; run packages/contracts/export_openapi.py")
        print("openapi.json is up to date")
    else:
        OUT.write_text(text, encoding="utf-8")
        print(f"wrote {OUT} ({len(text)} bytes)")
