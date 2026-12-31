import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, Time
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

JSONType = JSON().with_variant(JSONB(), "postgresql")
MONEY = Numeric(14, 2)
QTY = Numeric(14, 4)
RATE = Numeric(7, 4)


def fk(target: str, *, nullable: bool = True, index: bool = True, ondelete: str | None = "RESTRICT"):
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=index)


def project_fk(nullable: bool = False):
    return fk("projects.id", nullable=nullable)


def user_fk(nullable: bool = True, index: bool = False):
    return fk("users.id", nullable=nullable, index=index)


def money(nullable: bool = False, default: Decimal | None = Decimal("0")):
    return mapped_column(MONEY, nullable=nullable, default=default)


def status_col(default: str):
    return mapped_column(String(40), nullable=False, default=default, index=True)


def text(nullable: bool = True):
    return mapped_column(Text, nullable=nullable)


def string(n: int = 200, nullable: bool = True, **kw):
    return mapped_column(String(n), nullable=nullable, **kw)


def trgm(name: str, column: str) -> Index:
    """Lets a search for any part of the text (ILIKE '%…%') use an index instead of reading the whole table."""
    return Index(name, column, postgresql_using="gin", postgresql_ops={column: "gin_trgm_ops"})


def ts(nullable: bool = True):
    return mapped_column(DateTime(timezone=True), nullable=nullable)


__all__ = [
    "JSONType", "MONEY", "QTY", "RATE", "fk", "project_fk", "user_fk", "money", "status_col", "text", "string", "ts",
    "trgm",
    "Mapped", "mapped_column", "uuid", "date", "datetime", "time", "Decimal", "Boolean", "Date", "Integer", "Numeric",
    "String", "Text", "Time", "UUID",
]


def req_text():
    return mapped_column(Text, nullable=False)


__all__.append("req_text")


class SiteLocated:
    """The address of a site and, when known, its exact place: coordinates, or a map link that does not reveal them."""

    site_address: Mapped[str | None] = mapped_column(Text)
    site_latitude: Mapped[float | None] = mapped_column(Float)
    site_longitude: Mapped[float | None] = mapped_column(Float)
    site_map_url: Mapped[str | None] = mapped_column(Text)
