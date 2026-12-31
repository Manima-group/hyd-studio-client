"""Every error a person can meet has words of its own in the web client, in all three languages."""

import ast
import re
from pathlib import Path

import pytest
from pydantic import BaseModel, Field, ValidationError, field_validator

from hyd.core.errors import field_code

API = Path(__file__).resolve().parents[1] / "hyd"
WORDS = API.parents[1] / "web/src/lib/i18n"
KINDS = {"AppError", "Validation", "Forbidden", "Conflict", "Unauthenticated"}
ALWAYS = {"validation_error", "stale_revision", "integrity_conflict", "internal_error", "invalid_state", "not_found", "forbidden",
          "unauthenticated", "conflict", "network_error", "service_unavailable", "http_error", "rate_limited", "upload_too_large"}


def keys(locale: str) -> set[str]:
    return set(re.findall(r'^\s+"([^"]+)":', (WORDS / f"{locale}.ts").read_text(encoding="utf-8"), re.M))


def raised_codes() -> set[str]:
    out = set()
    for f in API.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in KINDS):
                continue
            code = next((k.value for k in n.keywords if k.arg == "code"), None)
            if n.func.id in ("AppError", "Conflict") and n.args:
                code = n.args[0]
            if isinstance(code, ast.Constant):
                out.add(code.value)
    return out


@pytest.mark.parametrize("locale", ["en", "te", "hi"])
def test_every_error_has_words(locale):
    codes = raised_codes()
    assert len(codes) > 120
    assert sorted(c for c in codes | ALWAYS if f"errors.{c}" not in keys(locale)) == []


class Sample(BaseModel):
    name: str = Field(default="ok", min_length=1, max_length=5)
    password: str = Field(default="long enough", min_length=8)
    amount: int = Field(default=1, gt=0, le=10)
    tags: list[str] = Field(default=[], max_length=1)
    end: str = "fine"

    @field_validator("end")
    @classmethod
    def _end(cls, v):
        if v == "early":
            raise ValueError("end_before_start")
        if v == "odd":
            raise ValueError("Something in English")
        return v


@pytest.mark.parametrize(("body", "expected"), [
    ({"name": ""}, "required"), ({"name": None}, "required"), ({"name": "far too long"}, "too_long:5"), ({"password": "short"}, "too_short:8"),
    ({"amount": 0}, "more_than:0"), ({"amount": 11}, "at_most:10"), ({"amount": "x"}, "whole_number"), ({"tags": ["a", "b"]}, "too_many:1"),
    ({"end": "early"}, "end_before_start"), ({"end": "odd"}, "invalid"),
])
def test_field_codes_have_words(body, expected):
    with pytest.raises(ValidationError) as e:
        Sample(**body)
    code = field_code(e.value.errors()[0])
    assert code == expected
    assert f"field.{code.split(':')[0]}" in keys("en")
