"""Evidence quotes must be substrings of the source, with offsets.

Relative dates resolve against the meeting date only. Otherwise the field is
left empty and flagged for review. Owners and deadlines that do not appear in
the quote are dropped.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

NONE_WORDS = {
    "",
    "not stated",
    "not set",
    "none",
    "n/a",
    "na",
    "tbd",
    "unknown",
    "unassigned",
    "no owner",
    "no deadline",
    "null",
}

_ABSOLUTE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_NEXT_DAY = re.compile(
    r"\bnext\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I,
)
_IN_N = re.compile(r"\bin\s+(\d+)\s+(day|days|week|weeks)\b", re.I)
_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def locate_quote(source: str, quote: str) -> tuple[int, int] | None:
    """Return [start, end) offsets of quote in source, if it is really there."""
    if not source or not quote or not quote.strip():
        return None
    idx = source.find(quote)
    if idx >= 0:
        return idx, idx + len(quote)
    # Allow a whitespace-normalized match and map it back to source offsets.
    collapsed = re.sub(r"\s+", " ", source)
    needle = re.sub(r"\s+", " ", quote).strip()
    cidx = collapsed.find(needle)
    if cidx < 0:
        return None
    # Walk the original string in parallel with the collapsed one.
    si = 0
    ci = 0
    start = None
    while si < len(source) and ci <= cidx:
        if source[si].isspace():
            if ci < len(collapsed) and collapsed[ci] == " ":
                if ci == cidx and start is None:
                    start = si
                ci += 1
                while si < len(source) and source[si].isspace():
                    si += 1
                continue
        if ci == cidx and start is None:
            start = si
        si += 1
        ci += 1
    if start is None:
        return None
    # Consume `needle` characters in collapsed space from start.
    si = start
    got = []
    while si < len(source) and len(re.sub(r"\s+", " ", "".join(got)).strip()) < len(needle):
        got.append(source[si])
        si += 1
    end = si
    window = source[start:end]
    if re.sub(r"\s+", " ", window).strip() != needle:
        return None
    return start, end


def paragraph_containing(source: str, needle: str) -> str | None:
    """Return the non-blank line block that already contains needle.

    The returned text is a slice of the source. It is not a paraphrase.
    """
    located = locate_quote(source, needle)
    if not located:
        return None
    lines = source.splitlines(keepends=True)
    offset = 0
    index = None
    for i, line in enumerate(lines):
        next_offset = offset + len(line)
        if offset <= located[0] < next_offset:
            index = i
            break
        offset = next_offset
    if index is None:
        return None
    start = index
    while start > 0 and lines[start - 1].strip():
        start -= 1
    end = index
    while end + 1 < len(lines) and lines[end + 1].strip():
        end += 1
    return "".join(lines[start : end + 1]).strip()


def _fragments(quote: str) -> list[str]:
    parts = re.split(r"\n+|(?<=[.!?])\s+", quote)
    return [part.strip(" \t-") for part in parts if len(part.strip(" \t-")) >= 12]


def ground_quote(source: str, explicit: str | None, *facts: str | None) -> str | None:
    """Bind a quote to a real source paragraph.

    A quote that already occurs in the source is widened to its paragraph so
    neighboring labeled lines (title, status, owner) remain attributable.
    A quote that stitches real sentences is widened the same way. A quote with
    no fragment in the source is rejected and is not replaced from other
    fields. A missing quote is recovered only from facts that are themselves
    in the source.
    """
    explicit = (explicit or "").strip()
    if explicit and locate_quote(source, explicit):
        return paragraph_containing(source, explicit) or explicit
    if explicit:
        found = [fragment for fragment in _fragments(explicit) if locate_quote(source, fragment)]
        if not found:
            return None
        return paragraph_containing(source, max(found, key=len))
    usable = []
    for fact in facts:
        fact = (fact or "").strip()
        if len(fact) < 12:
            continue
        if locate_quote(source, fact):
            usable.append(fact)
    if not usable:
        return None
    return paragraph_containing(source, max(usable, key=len))


def is_blank_owner(value: str | None) -> bool:
    return (value or "").strip().lower() in NONE_WORDS


def clean_owner(owner: str | None, quote: str) -> tuple[str | None, list[str]]:
    if is_blank_owner(owner):
        return None, []
    owner = owner.strip()
    if owner.lower() not in (quote or "").lower():
        return None, ["bad_owner_attribution"]
    return owner, []


def resolve_deadline(
    raw: str | None,
    quote: str,
    meeting_date: date | None,
) -> tuple[str | None, str, list[str]]:
    """Return (iso_or_none, support, flags).

    Absolute dates that appear in the quote are source-supported.
    Relative phrases resolve only when the meeting date is known, and the
    result stays inferred until a reviewer accepts it.
    """
    if is_blank_owner(raw):
        return None, "source_supported", []
    raw = (raw or "").strip()
    if raw.lower() not in (quote or "").lower() and not (
        _ABSOLUTE.search(raw) and _ABSOLUTE.search(raw).group(1) in (quote or "")
    ):
        return None, "source_supported", ["bad_deadline_attribution"]

    absolute = _ABSOLUTE.search(raw)
    if absolute and absolute.group(1) in (quote or ""):
        return absolute.group(1), "source_supported", []

    relative = _NEXT_DAY.search(raw) or _IN_N.search(raw)
    if not relative:
        return None, "source_supported", ["unsupported_deadline_phrase"]
    if meeting_date is None:
        return None, "inferred", ["relative_date_needs_review", "missing_meeting_date"]

    if _NEXT_DAY.search(raw):
        weekday = _WEEKDAYS[_NEXT_DAY.search(raw).group(1).lower()]
        delta = (weekday - meeting_date.weekday()) % 7
        if delta == 0:
            delta = 7
        resolved = meeting_date + timedelta(days=delta)
        return resolved.isoformat(), "inferred", ["relative_date_needs_review"]

    count = int(_IN_N.search(raw).group(1))
    unit = _IN_N.search(raw).group(2).lower()
    days = count * (7 if unit.startswith("week") else 1)
    resolved = meeting_date + timedelta(days=days)
    return resolved.isoformat(), "inferred", ["relative_date_needs_review"]


def parse_meeting_date(value: str | None, source: str) -> str | None:
    if not value:
        return None
    match = _ABSOLUTE.search(value)
    if not match:
        return None
    iso = match.group(1)
    if iso not in source:
        return None
    return iso
