# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""What a Nikon .nd2 states about its recording and Bio-Formats (8.0.0 and 9.0.0) does not pass on: the date, and whether a colour camera made it (since 1.5).

DATE (known issue 203). The metadata of the first picture hold `dTimeAbsolute`, a Julian day in UTC: the time at which NIS-Elements began the recording.
`dTimeMSec` of each frame counts from it. NIS-Elements also writes this time as text in the clock of its computer, and that is what it shows as the date of
the file. In 12 of 12 public files the text and the Julian day differ by whole or half hours to the second, which fits the time zones of the places. The
Julian day is used, because the text has no time zone and its order of day and month depends on the computer (04/02/2025 is 4 February in one of these
files). The text is the check: LmProc says when the two do not fit.
An older .nd2 (JPEG 2000) and a TIFF file with this ending have no such number.

COLOUR CAMERA (known issue 456). Bio-Formats gives the three colours of a picture as three channels named Blue, Green and Red. The library nd2 says whether
they are the samples of one picture.

Usage:   facts = nd2_facts(path)     {"acquisition_utc": ISO 8601 or "", "acquisition_check": words, "colour_camera": True or False}; never raises
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import re

UNIX_EPOCH = 2440587.5                       # 1970-01-01 00:00 UTC as a Julian day
AGREES, DIFFERS, NO_TEXT = "the text date of the file agrees", "the text date of the file is another time", "the file has no text date to compare"


def utc_of_julian_day(day: float) -> dt.datetime:
    """A Julian day as a time in UTC, to the millisecond (a 64-bit number of this size holds no more than 0.04 ms)."""
    ms = round((float(day) - UNIX_EPOCH) * 86_400_000)
    return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=ms)


def text_dates(text) -> list:
    """Every time that the text of NIS-Elements can mean: 4/13/2026  6:49:36 PM, 27-12-2025  11:58:53, 2026-06-22  12:47:33. Day and month in both orders."""
    m = re.fullmatch(r"\s*(\d{1,4})[/.-](\d{1,2})[/.-](\d{1,4})[ ,]+(\d{1,2})[:.](\d{2})[:.](\d{2})\s*([AP])?\.?M?\.?\s*", str(text or ""), flags=re.I)
    if not m:
        return []
    a, b, c, h, mi, s = (int(x) for x in m.groups()[:6])
    if m[7]:
        h = h % 12 + (12 if m[7].upper() == "P" else 0)
    found = []
    for y, mo, d in ((a, b, c),) if a > 31 else ((c, b, a), (c, a, b)):
        try:
            found.append(dt.datetime(y, mo, d, h, mi, s))
        except ValueError:
            pass
    return found


def compared(utc: dt.datetime, text) -> str:
    """AGREES when the text is `utc` in some time zone: at most 14 hours apart, and by a multiple of 15 minutes, to 2 seconds."""
    for x in text_dates(text):
        apart = (x - utc.replace(tzinfo=None)).total_seconds()
        if abs(apart) <= 14 * 3600 + 2 and abs(apart - 900 * round(apart / 900)) <= 2:
            return AGREES
    return f"{DIFFERS}: {str(text).strip()}" if text_dates(text) else NO_TEXT


def nd2_facts(path: str) -> dict:
    """See the head of this file. "" and False for what the file does not state or cannot be read with nd2; `acquisition_check` then says why."""
    out = {"acquisition_utc": "", "acquisition_check": "the file states no time", "colour_camera": False}
    from .second_decode import is_tiff
    try:
        if is_tiff(path):
            return {**out, "acquisition_check": "a TIFF file with the ending .nd2"}
        import nd2
        with nd2.ND2File(path) as f:
            out["colour_camera"] = bool(f.is_rgb)
            if f.is_legacy:
                return {**out, "acquisition_check": "an older .nd2, whose date is a text without a time zone"}
            first = f.frame_metadata(0).channels[0].time
            day = first.absoluteJulianDayNumber - first.relativeTimeMs / 86_400_000          # nd2 adds the time of the frame; this is the beginning
            text = (f.text_info or {}).get("date")
        if not day > UNIX_EPOCH:                          # 0 in a file without a date; also not a number
            return out
        utc = utc_of_julian_day(day)
        out["acquisition_utc"], out["acquisition_check"] = utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}", compared(utc, text)
    except Exception as err:                              # no nd2, a damaged file, a file without metadata of its frames
        out["acquisition_check"] = f"the date could not be read with nd2: {type(err).__name__}: {err}".replace(str(path), "the file")[:200]
    return out
