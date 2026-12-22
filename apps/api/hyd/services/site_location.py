"""Where a site is: a pasted map link or coordinates, and the link that starts navigation to it.

No map service is called. A shortened share link (maps.app.goo.gl) cannot be turned into coordinates without
fetching it, so it is kept as it is and opened as it is.
"""

import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

from pydantic import BaseModel, Field

from hyd.core.errors import Validation
from hyd.models._types import SiteLocated

_NUM = r"(-?\d{1,3}(?:\.\d+)?)"
_PAIR = re.compile(rf"^\s*(?:loc:)?\s*{_NUM}\s*,\s*{_NUM}\s*$")
_PLACE_PIN = re.compile(rf"!3d{_NUM}!4d{_NUM}")
_GOOGLE = re.compile(r"^(?:www\.|maps\.)?google\.(?:com|co\.in)$")
# Query keys that name the destination. The map centre ("@lat,lng" in the path) is only what was on screen, so it is not used.
_PLACE_KEYS = ("destination", "daddr", "query", "q", "coordinate", "ll")


class SiteLocationIn(BaseModel):
    address: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=2000)  # a map link, or "latitude, longitude"


def _bad() -> Validation:
    return Validation("Paste a link to the exact place from a maps app, or its latitude and longitude",
                      {"location": "invalid"}, code="site_location_invalid")


def _coordinates(text: str) -> tuple[float, float] | None:
    m = _PAIR.match(text)
    if not m:
        return None
    lat, lng = float(m[1]), float(m[2])
    if abs(lat) > 90 or abs(lng) > 180:
        raise _bad()
    return lat, lng


def parse_location(text: str | None) -> tuple[float | None, float | None, str | None]:
    """Returns (latitude, longitude, None), or (None, None, link) when the link does not contain the coordinates."""
    text = (text or "").strip()
    if not text:
        return None, None, None
    if found := _coordinates(text):
        return *found, None
    try:
        url = urlsplit(text)
        host = (url.hostname or "").lower()
        plain = url.port is None and url.username is None
    except ValueError:
        raise _bad() from None
    google = bool(_GOOGLE.match(host)) and (host.startswith("maps.") or url.path.startswith("/maps"))
    short = host == "maps.app.goo.gl" or (host == "goo.gl" and url.path.startswith("/maps/"))
    known = google or short or host == "maps.apple.com"
    if url.scheme not in ("http", "https") or not plain or not known or re.search(r"\s", text):
        raise _bad()
    path, query = unquote(url.path), parse_qs(url.query)
    if m := _PLACE_PIN.search(path):
        return *_coordinates(f"{m[1]},{m[2]}"), None
    values = [query[k][0] for k in _PLACE_KEYS if k in query]
    for value in values:
        if found := _coordinates(value):
            return *found, None
    names_a_place = short or values or re.match(r"^/maps/(place|dir|search)/[^@/]", path) or "address" in query or "cid" in query
    if not names_a_place:
        raise _bad()
    return None, None, "https" + text[len(url.scheme):]


def set_location(row: SiteLocated, location: str | None) -> None:
    row.site_latitude, row.site_longitude, row.site_map_url = parse_location(location)


def directions_url(row: SiteLocated | None, address: str | None = None) -> str | None:
    """Opens the phone's maps app with the route: to the saved point if there is one, otherwise to the address."""
    if row is not None and row.site_latitude is not None:
        return f"https://www.google.com/maps/dir/?api=1&destination={row.site_latitude},{row.site_longitude}"
    if row is not None and row.site_map_url:
        return row.site_map_url
    address = address or (row.site_address if row is not None else None)
    return f"https://www.google.com/maps/dir/?api=1&destination={quote(address, safe='')}" if address else None
