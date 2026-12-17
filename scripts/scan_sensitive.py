#!/usr/bin/env python3
"""Fails if tracked files contain likely secrets, personal honorifics, real-looking contact data,
or a client "reject quotation" action in application code.

Run from anywhere inside the repository:  python3 scripts/scan_sensitive.py
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
SKIP = re.compile(r"(\.lock$|package-lock\.json$|^packages/contracts/openapi\.json$|^apps/api/hyd/assets/|"
                  r"\.(png|jpg|jpeg|webp|ico|ttf|woff2?|pdf)$|^scripts/scan_sensitive\.py$)")

CHECKS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), None),
    ("cloud access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), None),
    ("API token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bsk-[A-Za-z0-9]{32,}"), None),
    ("personal honorific", re.compile(r"\b(Mr|Mrs|Ms|Smt|Shri|Sri)\.? [A-Z][a-z]+"), None),
    ("email outside example domains",
     re.compile(r"[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b|users\.noreply\.github\.com\b|anthropic\.com\b)"
                r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[a-z]{2,}\b"), None),
    ("Indian mobile number", re.compile(r"\+91[ -]?[6-9]\d{4}[ -]?\d{5}"), None),
    # Clients can only APPROVE, REQUEST_CORRECTION or REQUEST_NEW_QUOTATION. Tests may assert REJECT is refused.
    ("client reject-quotation action", re.compile(r"REJECT_QUOTATION|reject_quotation|portal\.action_REJECT|\"REJECT\""),
     re.compile(r"^(apps/web/src|apps/api/hyd)/")),
]


def main() -> int:
    files = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, text=True).split("\n")
    problems = []
    for rel in filter(None, files):
        if SKIP.search(rel):
            continue
        path = ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for name, pattern, only in CHECKS:
            if only and not only.search(rel):
                continue
            for m in pattern.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                problems.append(f"{rel}:{line}: {name}: {m.group(0)[:60]}")
    for p in problems:
        print(p)
    print(f"{'FAILED' if problems else 'passed'}: sensitive-content scan of {len(files)} files")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
