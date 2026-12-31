"""Typed API errors. Responses carry a machine code, a translation key and an English fallback.

The web client renders the localized message from ``message_key``; raw exceptions never reach users.
"""

import logging
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from hyd.core.observe import correlation_id

log = logging.getLogger("hyd")


class AppError(Exception):
    status = 400

    def __init__(self, code: str, message: str, *, status: int | None = None, fields: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields or {}
        if status:
            self.status = status


class NotFound(AppError):
    status = 404

    def __init__(self, what: str = "resource"):
        super().__init__("not_found", f"{what} not found")


class Forbidden(AppError):
    status = 403

    def __init__(self, message: str = "You do not have permission for this action", code: str = "forbidden"):
        super().__init__(code, message)


class Unauthenticated(AppError):
    status = 401

    def __init__(self, message: str = "Sign in required", code: str = "unauthenticated"):
        super().__init__(code, message)


class Conflict(AppError):
    status = 409

    def __init__(self, code: str = "conflict", message: str = "The record changed; reload and try again"):
        super().__init__(code, message)


class InvalidState(AppError):
    status = 409

    def __init__(self, current: str, action: str):
        super().__init__("invalid_state", f"Cannot {action} while status is {current}")


class Validation(AppError):
    status = 422

    def __init__(self, message: str, fields: dict | None = None, *, code: str):
        super().__init__(code, message, fields=fields)


# What is wrong with one field, as a code the web client has words for (``field.<code>``). A limit follows after a colon.
_FIELD_CODES = {
    "missing": "required", "string_type": "required", "date_type": "required",
    "datetime_type": "required", "uuid_type": "required",
    "string_too_long": "too_long:{max_length}", "too_long": "too_many:{max_length}", "too_short": "too_few:{min_length}",
    "greater_than": "more_than:{gt}", "greater_than_equal": "at_least:{ge}", "less_than": "less_than:{lt}",
    "less_than_equal": "at_most:{le}", "decimal_parsing": "number", "decimal_type": "number", "float_parsing": "number",
    "float_type": "number", "int_parsing": "whole_number", "int_type": "whole_number", "int_from_float": "whole_number",
    "decimal_max_places": "decimals:{decimal_places}", "date_from_datetime_parsing": "date", "date_parsing": "date",
    "datetime_from_date_parsing": "date", "datetime_parsing": "date",
}


def field_code(err: dict) -> str:
    kind, ctx = err["type"], err.get("ctx") or {}
    if err.get("input", "") in (None, ""):
        return "required"
    if kind == "string_too_short":
        return "required" if ctx.get("min_length") == 1 else f"too_short:{ctx.get('min_length')}"
    if kind == "string_pattern_mismatch":
        return "invalid"
    if kind in _FIELD_CODES:
        return _FIELD_CODES[kind].format_map(ctx)
    # Our own validators raise ValueError with a code; anything else, such as an email address, is just not valid.
    text = str(ctx.get("error", ""))
    return text if re.fullmatch(r"[a-z]+(_[a-z]+)+", text) else "invalid"


def _body(code: str, message: str, fields: dict | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "message_key": f"errors.{code}",
            "fields": fields or {},
            "correlation_id": correlation_id.get(),
        }
    }


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(_body(exc.code, exc.message, exc.fields), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        fields: dict[str, str] = {}
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path"))
            fields[loc or "_"] = field_code(err)
        return JSONResponse(_body("validation_error", "Some fields are invalid", fields), status_code=422)

    @app.exception_handler(StaleDataError)
    async def _stale(_: Request, __: StaleDataError):
        return JSONResponse(_body("stale_revision", "This record was changed by someone else"), status_code=409)

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError):
        log.warning("integrity_error", extra={"constraint": getattr(exc.orig, "diag", None) and exc.orig.diag.constraint_name})
        return JSONResponse(_body("integrity_conflict", "This change conflicts with an existing record"), status_code=409)


def internal_error() -> JSONResponse:
    """What a person gets for an unexpected error. The details are in the log and in the list of errors."""
    return JSONResponse(_body("internal_error", "Something went wrong. Try again."), status_code=500)
