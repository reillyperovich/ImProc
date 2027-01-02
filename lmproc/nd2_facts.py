# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""What a Nikon .nd2 states about its recording and Bio-Formats (8.0.0 and 9.0.0) does not pass on: the date, and whether a colour camera made it (since 1.5).

DATE (known issue 203). The metadata of the first picture hold `dTimeAbsolute`, a Julian day in UTC: the time at which NIS-Elements began the recording.
`dTimeMSec` of each frame counts from it. NIS-Elements also writes this time as text in the clock of its computer, and that is what it shows as the date of
the file. In 12 of 12 public files the text and the Julian day differ by whole or half hours to the second, which fits the time zones of the places. The
Julian day is used, because the text has no time zone and its order of day and month depends on the computer (04/02/2025 is 4 February in one of these
files). The text is the check: LmProc says when the two do not fit.
In some files of version 2 (NIS-Elements 3 and 4) the milliseconds of the first picture were added to the Julian day as if they were days (known issue 589).
When the text agrees with the Julian day less these days, that is the time. When the two are further apart than time zones are (UTC-12 to UTC+14), the Julian
day is not used. The day of the text is then the local date of the recording, if its order of day and month leaves one day only; else there is no date.
NIS-Elements writes the text in the date format of Windows, so a year can have two digits or be that of the Buddhist calendar (2569 is 2026). Such a year is
translated, and only compared: it never sets the Julian day aside. A year that cannot be that of a microscope (before 1990, after next year) is no date.
The same holds for a file without such a number: an older .nd2 (JPEG 2000), or one that has lost the times of its frames. A TIFF file with this ending states
no date here.

COLOUR CAMERA (known issue 456). Bio-Formats gives the three colours of a picture as three channels named Blue, Green and Red. The library nd2 says whether
they are the samples of one picture.

Usage:   facts = nd2_facts(path)     {"acquisition_utc": ISO 8601 or "", "acquisition_local": ISO 8601 or "", "acquisition_check": words, "colour_camera": True or False,
         "modality": for each channel the words of NIS-Elements on how it was recorded, such as "camera" or "laserScanConfocal"; [] when unknown};
         at most one of the two times is given; never raises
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


def year_of(written: int) -> int:
    """The year that a date format of Windows writes as 2026, 26 or 2569 (Buddhist calendar); 0 for one in which no such file was made."""
    y = written + 2000 if written < 100 else written - 543 if 2400 < written < 2700 else written
    return y if 1990 <= y <= dt.date.today().year + 1 else 0


def year_as_written(text) -> bool:
    """Whether the text holds its year in four digits of the common calendar: only such a text can set a Julian day aside."""
    return any(len(n) == 4 and year_of(int(n)) == int(n) for n in re.findall(r"\d+", str(text or ""))[:3])


def text_dates(text) -> list:
    """Every time that the text of NIS-Elements can mean: 4/13/2026  6:49:36 PM, 27-12-2025  11:58:53, 2026-06-22  12:47:33. Day and month in both orders,
    and a year of two digits at either end."""
    m = re.fullmatch(r"\s*(\d{1,4})[/.-](\d{1,2})[/.-](\d{1,4})[ ,]+(\d{1,2})[:.](\d{2})[:.](\d{2})\s*([AP])?\.?M?\.?\s*", str(text or ""), flags=re.I)
    if not m:
        return []
    a, b, c, h, mi, s = (int(x) for x in m.groups()[:6])
    if m[7]:
        h = h % 12 + (12 if m[7].upper() == "P" else 0)
    found = []
    for y, mo, d in ((a, b, c),) if a > 31 else ((c, b, a), (c, a, b)) + (((a, b, c),) if c < 32 else ()):
        try:
            if year_of(y):
                found.append(dt.datetime(year_of(y), mo, d, h, mi, s))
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


def time_zone_apart(utc: dt.datetime, text) -> bool:
    """False when no reading of the text lies within 14 hours of `utc`: no time zone explains such a difference. True without a text."""
    found = text_dates(text)
    return not found or any(abs((x - utc.replace(tzinfo=None)).total_seconds()) <= 14 * 3600 + 2 for x in found)


def local_of_text(text) -> str:
    """The time of the text, when all its readings lie on one day; else ""."""
    found = text_dates(text)
    return found[0].isoformat() if found and len({x.date() for x in found}) == 1 else ""


def date_facts(day: float, first_ms: float, text) -> dict:
    """The entries of a date: `day` the Julian day of the beginning, `first_ms` the time of the first picture after it in ms, and the text of the file."""
    if not day > UNIX_EPOCH:                              # 0 in a file without a date; also not a number
        return {"acquisition_local": local_of_text(text), "acquisition_check": "the file states its time as a text only, without a time zone" if text_dates(text) else "the file states no time"}
    utc = utc_of_julian_day(day)
    check = compared(utc, text)
    if check.startswith(DIFFERS) and first_ms and day - first_ms > UNIX_EPOCH and compared(utc_of_julian_day(day - first_ms), text) == AGREES:
        utc, check = utc_of_julian_day(day - first_ms), AGREES             # the milliseconds had been added as days
    elif not time_zone_apart(utc, text) and year_as_written(text):
        return {"acquisition_local": local_of_text(text), "acquisition_check": f"the Julian day of the file ({utc:%Y-%m-%d}) is not used: {check}"}
    return {"acquisition_utc": utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}", "acquisition_check": check}


def modality(f) -> list:
    """The flags of each channel; [] when nd2 cannot read them."""
    try:
        return [[str(x) for x in c.microscope.modalityFlags] for c in f.metadata.channels]
    except Exception:                                     # the date does not depend on them
        return []


def nd2_facts(path: str) -> dict:
    """See the head of this file. "" and False for what the file does not state or cannot be read with nd2; `acquisition_check` then says why."""
    out = {"acquisition_utc": "", "acquisition_local": "", "acquisition_check": "the file states no time", "colour_camera": False, "modality": []}
    from .second_decode import is_tiff
    text = None
    try:
        if is_tiff(path):
            return {**out, "acquisition_check": "a TIFF file with the ending .nd2"}
        import nd2
        with nd2.ND2File(path) as f:
            out["colour_camera"] = bool(f.is_rgb)
            text = (f.text_info or {}).get("date")
            if f.is_legacy:
                return {**out, **date_facts(0, 0, text)}
            out["modality"] = modality(f)
            first = f.frame_metadata(0).channels[0].time
            # nd2 adds the time of the frame to the Julian day of the file; this is the beginning
            out.update(date_facts(first.absoluteJulianDayNumber - first.relativeTimeMs / 86_400_000, first.relativeTimeMs, text))
    except Exception as err:                              # no nd2, a damaged file, a file without metadata or without the times of its frames
        out["acquisition_check"] = f"the date could not be read with nd2: {type(err).__name__}: {err}".replace(str(path), "the file")[:200]
        out["acquisition_local"] = local_of_text(text)
    return out
