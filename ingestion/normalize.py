"""Normalization shared by every collector.

Public geography is hundred-block only. Precise street numbers seen in operational source
rows are reduced here, before anything is written to the database, so no later layer can leak
them. Vehicle identifiers never reach these outputs except inside opaque hashes.
"""

from __future__ import annotations

import hashlib
import re
from typing import Iterable, Optional, Sequence, Tuple

# Generous bounding box around the City of Chicago. Coordinates outside it are treated as
# invalid and the record stays unmapped rather than being placed somewhere plausible.
CHICAGO_BBOX = (41.60, 42.05, -87.95, -87.50)  # lat_min, lat_max, lon_min, lon_max

_WS = re.compile(r"\s+")
_LEADING_NUMBER = re.compile(r"^(\d{1,5})(?:-(\d{1,5}))?$")
# Published privacy masks. One trailing X is the official ten-block form ('0000X W 108TH PL'),
# two is the hundred block. Wider masks span several hundred blocks and are not reducible.
_MASKED_BLOCK = re.compile(r"^(\d{1,4})(X{1,2})$")

_DIRECTIONS = {
    "NORTH": "N",
    "SOUTH": "S",
    "EAST": "E",
    "WEST": "W",
    "NORTHEAST": "NE",
    "NORTHWEST": "NW",
    "SOUTHEAST": "SE",
    "SOUTHWEST": "SW",
}

_SUFFIXES = {
    "AVENUE": "AVE",
    "AV": "AVE",
    "AVE": "AVE",
    "STREET": "ST",
    "STR": "ST",
    "ST": "ST",
    "BOULEVARD": "BLVD",
    "BLV": "BLVD",
    "BLVD": "BLVD",
    "ROAD": "RD",
    "RD": "RD",
    "DRIVE": "DR",
    "DR": "DR",
    "PLACE": "PL",
    "PL": "PL",
    "COURT": "CT",
    "CT": "CT",
    "PARKWAY": "PKWY",
    "PKWY": "PKWY",
    "PKY": "PKWY",
    "TERRACE": "TER",
    "TER": "TER",
    "LANE": "LN",
    "LN": "LN",
    "SQUARE": "SQ",
    "SQ": "SQ",
    "HIGHWAY": "HWY",
    "HWY": "HWY",
    "EXPRESSWAY": "EXPY",
    "EXPY": "EXPY",
    "PLAZA": "PLZ",
    "PLZ": "PLZ",
    "CIRCLE": "CIR",
    "CIR": "CIR",
    "BROADWAY": "BROADWAY",
    "WAY": "WAY",
}

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class ParseError(ValueError):
    """Raised when source content does not match the verified structure.

    Parse failures must halt a run loudly; they are never recorded as an empty success.
    """


def squash(value: Optional[str]) -> str:
    """Collapses whitespace and strips. Returns '' for None."""
    if value is None:
        return ""
    return _WS.sub(" ", value).strip()


def normalize_case_key(value: Optional[str]) -> str:
    """Case-number normalization for cross-source matching.

    Deliberately conservative, exactly as docs/API.md specifies: case folding and *surrounding*
    whitespace only. Internal whitespace is meaningful and is preserved, so 'ZZ 1234567' and
    'ZZ1234567' stay distinct. No punctuation stripping, no prefix guessing, no fuzzy matching.
    """
    if value is None:
        return ""
    return value.strip().upper()


def is_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or year % 400 == 0


def valid_date(year: int, month: int, day: int) -> bool:
    if month < 1 or month > 12 or day < 1:
        return False
    length = _DAYS_IN_MONTH[month - 1]
    if month == 2 and is_leap(year):
        length = 29
    return day <= length


def masked_hundreds(token: str) -> Optional[int]:
    """Hundred-block number behind an already-masked official house number.

    The published masks replace the trailing digits with X, so the mask itself gives the
    lowest address in the redacted range: '0000X' -> 00000, '0123X' -> 01230, '001XX' -> 00100.
    Reducing that to hundreds is lossless for one- and two-X masks and never recovers a digit
    the source redacted.
    """
    match = _MASKED_BLOCK.match(token)
    if not match:
        return None
    lowest = int(match.group(1) + "0" * len(match.group(2)))
    return lowest // 100


def _plain_hundreds(token: str) -> Optional[int]:
    """Hundred block of an exact house number or house-number range.

    A range that crosses a hundred boundary ('2205-2399') identifies no single block, so it is
    rejected as ambiguous rather than silently attributed to the first block. Same-block ranges
    ('2205-09', '815-17') reduce normally.
    """
    match = _LEADING_NUMBER.match(token)
    if not match:
        return None
    start_text, end_text = match.group(1), match.group(2)
    start = int(start_text)
    if end_text is None:
        return start // 100
    if len(end_text) > len(start_text):
        return None
    # A short end part abbreviates the start ('2205-09' means 2205 through 2209).
    end = int(start_text[: len(start_text) - len(end_text)] + end_text)
    if end // 100 != start // 100:
        return None
    return start // 100


def hundred_block(address: Optional[str]) -> Optional[str]:
    """Reduces an occurrence address to public hundred-block text.

    '2205 N NATCHEZ AVE' -> '022XX N NATCHEZ AVE'; already-masked official blocks, including
    the ten-block form '0000X W EXAMPLE PL', are reduced to the same canonical hundred block.
    Returns None when the leading house number cannot be identified or is ambiguous, because
    publishing the remaining text could expose a precise address.
    """
    text = squash(address).upper()
    if not text:
        return None
    parts = text.split(" ")
    head, rest = parts[0], parts[1:]
    if not rest:
        return None

    hundreds = masked_hundreds(head)
    if hundreds is None:
        hundreds = _plain_hundreds(head)
    if hundreds is None or hundreds > 999:
        return None
    return "{:03d}XX {}".format(hundreds, " ".join(rest))


def block_key(block: Optional[str]) -> Optional[str]:
    """Canonical join key for block centroids.

    Input is the public hundred-block text produced by ``hundred_block``. Normalizes case,
    spacing, punctuation, directionals and street suffixes only. Anything that does not
    normalize to the same canonical string stays unmatched and therefore unmapped; no
    speculative fuzzy geocoding.
    """
    text = squash(block).upper()
    if not text:
        return None
    text = text.replace(".", " ").replace(",", " ")
    tokens = [token for token in _WS.sub(" ", text).strip().split(" ") if token]
    if len(tokens) < 2:
        return None
    # Same reduction as hundred_block, so a ten-block mask and its hundred block share a key.
    hundreds = masked_hundreds(tokens[0])
    if hundreds is None:
        return None
    canonical = ["{:03d}XX".format(hundreds)]
    for index, token in enumerate(tokens[1:]):
        if index == 0 and token in _DIRECTIONS:
            canonical.append(_DIRECTIONS[token])
        elif index == len(tokens) - 2 and token in _SUFFIXES:
            canonical.append(_SUFFIXES[token])
        else:
            canonical.append(token)
    return " ".join(canonical)


def parse_iso_datetime(value: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parses a Socrata floating timestamp into (occurred_at, occurred_date).

    Returns (None, None) for a missing value; raises ParseError for an unexpected shape so a
    changed upstream format halts the run instead of silently nulling event dates.
    """
    text = squash(value)
    if not text:
        return None, None
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?Z?$", text)
    if not match:
        match_date = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", text)
        if not match_date:
            raise ParseError("unrecognized timestamp format")
        year, month, day = (int(part) for part in match_date.groups())
        if not valid_date(year, month, day):
            raise ParseError("invalid calendar date")
        return match_date.group(0), match_date.group(0)
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    if not valid_date(year, month, day) or hour > 23 or minute > 59 or second > 59:
        raise ParseError("invalid calendar date or time")
    date = "{:04d}-{:02d}-{:02d}".format(year, month, day)
    return "{}T{:02d}:{:02d}:{:02d}".format(date, hour, minute, second), date


def parse_cpd_date(value: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parses a Find My Car tow date such as 'Sep 20, 2026'.

    Blank stays blank: stolen-vehicle rows frequently have no tow date and must remain
    undated rather than inheriting an import timestamp. A nonempty unparseable value raises.
    """
    text = squash(value)
    if not text:
        return None, None
    match = re.match(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2}),\s*(\d{4})$", text)
    if not match:
        raise ParseError("unrecognized tow date format")
    month = _MONTHS.get(match.group(1)[:3].upper())
    day = int(match.group(2))
    year = int(match.group(3))
    if month is None or not valid_date(year, month, day):
        raise ParseError("invalid tow date")
    date = "{:04d}-{:02d}-{:02d}".format(year, month, day)
    return date, date


def clean_coordinates(
    latitude: object, longitude: object
) -> Tuple[Optional[float], Optional[float]]:
    """Returns finite in-bounds coordinates, or (None, None).

    Both coordinates are nulled together; a record is never dropped merely because it cannot
    be mapped.
    """
    try:
        if latitude is None or longitude is None or latitude == "" or longitude == "":
            return None, None
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return None, None
    if lat != lat or lon != lon or lat in (float("inf"), float("-inf")) or lon in (float("inf"), float("-inf")):
        return None, None
    lat_min, lat_max, lon_min, lon_max = CHICAGO_BBOX
    if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
        return None, None
    return lat, lon


def parse_year(value: Optional[str]) -> Optional[int]:
    text = squash(value)
    if not text or not text.isdigit():
        return None
    year = int(text)
    if year < 1900 or year > 2100:
        return None
    return year


def row_key(parts: Sequence[Optional[str]]) -> str:
    """Deterministic within-source row identity.

    Hashed because the input may include sensitive fields (VIN, plate, RD number). The digest
    is private: it is stored in events.source_row_key and never serialized publicly.
    """
    joined = "\u001f".join(squash(part).upper() for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def public_id(salt: str, source_id: str, source_row_key: str) -> str:
    """Opaque, stable public identifier.

    Salted with a per-database random value so a published id cannot be brute-forced back to
    the underlying source identity, while staying stable across re-imports of that database.
    """
    digest = hashlib.sha256(
        "{}|{}|{}".format(salt, source_id, source_row_key).encode("utf-8")
    ).hexdigest()
    return digest[:24]


def join_nonempty(values: Iterable[Optional[str]], separator: str = " ") -> Optional[str]:
    parts = [squash(value) for value in values]
    parts = [part for part in parts if part]
    return separator.join(parts) if parts else None
