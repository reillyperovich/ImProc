# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.zeiss -- reader for Zeiss SmartSEM metadata (private TIFF tag 34118, "CZ_SEM").

Purpose
    SmartSEM / SmartFIB write the acquisition parameters of a micrograph as text in TIFF tag
    34118 of the first page. Layout of the tag bytes (learned from instrument files; only
    synthetic values are used in the tests):

        <number>\\r\\n <number>\\r\\n ...          unnamed leading values (about 35)
        AP_WD\\r\\n                            key line: upper case letters, digits, '_'
        WD = 5.700 mm\\r\\n                     "label = value[ unit]" (a few use "label :value")
        ...                                   (about 800 key / label-value pairs)
        \\x00                                  terminating NUL

    The text is cp1252 (micro sign 0xB5, degree 0xB0, superscript-two 0xB2); UTF-8 is tried first.

    Two parsers read the same bytes:
      * tifffile's own CZ_SEM parser (TiffFile.sem_metadata), the reference for keys and labels;
      * parse_cz_sem_bytes() below, which keeps every value exactly as written (tifffile drops the
        unit of values written with two unit tokens, e.g. "1.00 K X", and turns On/Off into
        booleans), and which is used alone if tifffile cannot parse the tag.
    Disagreements between the two (a key or label present in one only) are reported, not hidden.

Inputs
    path of a TIFF file (opened read-only)
Outputs
    read_zeiss(path) -> dict with
        entries     list of {key, label, raw, number, unit, order}; key is lower case as in tifffile;
                    `raw` is the value text as written (number and unit), number/unit split from it
        unnamed     list of the unnamed leading values (text)
        parser      "tifffile+raw" (both ran, keys compared) or "raw" (tifffile failed)
        anomalies   list of text notes (unexpected lines, duplicate keys, parser disagreements)
        shape, dtype, n_pages of the image
Parameters
    none
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import re

CZ_SEM_TAG = 34118

_KEY_RE = re.compile(r"[A-Z][A-Z0-9_]*")
# number, optionally followed by a unit. Numbers may be written "342354." or "2.000000e+03".
_NUM_UNIT_RE = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(?:\s+(.*))?")
# A unit is text without digits or '=' (so "1024 * 768" is not "number 1024, unit '* 768'").
_UNIT_RE = re.compile(r"[^\d=*]{1,12}")


def decode_tag_counted(data: bytes) -> tuple[str, int]:
    """(text, n_replaced): text of the tag bytes, UTF-8 if valid, else cp1252 (as tifffile does);
    trailing NULs removed. n_replaced = number of bytes that neither encoding defines (cp1252 leaves
    0x81, 0x8D, 0x8F, 0x90 and 0x9D undefined); each became U+FFFD in the text, so the caller can
    report the loss instead of passing altered text on silently."""
    try:
        return data.decode("utf-8").rstrip("\x00"), 0
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
        return text.rstrip("\x00"), text.count("\ufffd")


def decode_tag(data: bytes) -> str:
    """Text of the tag bytes (see decode_tag_counted); undecodable bytes become U+FFFD."""
    return decode_tag_counted(data)[0]


def split_value(raw: str) -> tuple[str | None, str]:
    """('2.233', 'um') for '2.233 um'; (None, '') for text values. Unit text is kept as written."""
    m = _NUM_UNIT_RE.fullmatch(raw.strip())
    if not m:
        return None, ""
    unit = (m.group(2) or "").strip()
    if unit and not _UNIT_RE.fullmatch(unit):
        return None, ""
    return m.group(1), unit


def parse_cz_sem_bytes(data: bytes) -> tuple[list[dict], list[str], list[str]]:
    """Independent parser of the CZ_SEM tag bytes.

    Returns (entries, unnamed, anomalies). A key line is a line made only of upper-case letters,
    digits and '_'; the next line is its "label = value" line (split at the first '='; if the
    line has no '=', at the first ':'). Lines before the first key line are unnamed values. A later line that is neither
    (the second line of a user text, for example) is an entry "<key before it> (line <number>)".
    """
    text, n_replaced = decode_tag_counted(data)
    entries: list[dict] = []
    unnamed: list[str] = []
    anomalies: list[str] = []
    if n_replaced:
        anomalies.append(f"{n_replaced} byte(s) of the tag are neither UTF-8 nor cp1252 text and were replaced "
                         "by U+FFFD: the values that hold them are not the bytes written by the instrument")
    pending: str | None = None
    for lineno, line in enumerate(text.splitlines(), start=1):
        s = line.strip().strip("\x00")
        if pending is None:
            if _KEY_RE.fullmatch(s):
                pending = s
            elif not s:
                continue
            elif not entries:
                unnamed.append(s)
            else:
                anomalies.append(f"line {lineno}: text outside a key/value pair: {s[:60]!r}")
                entries.append({"key": f"{last} (line {lineno})", "label": "", "raw": s, "number": None, "unit": "",
                                "order": len(entries)})
            continue
        if _KEY_RE.fullmatch(s) and "=" not in s and ":" not in s:
            anomalies.append(f"line {lineno}: key {pending} has no value line")
            entries.append({"key": pending.lower(), "label": "", "raw": "", "number": None, "unit": "",
                            "order": len(entries)})
            pending = s
            continue
        if "=" in s:
            label, raw = s.split("=", 1)
        elif ":" in s:
            label, raw = s.split(":", 1)
        else:
            label, raw = s, ""
            anomalies.append(f"line {lineno}: value line of {pending} has no '=' or ':'")
        raw = raw.strip()
        number, unit = split_value(raw)
        last = pending.lower()
        entries.append({"key": last, "label": label.strip(), "raw": raw, "number": number,
                        "unit": unit, "order": len(entries)})
        pending = None
    if pending is not None:
        anomalies.append(f"key {pending} at the end of the tag has no value line")
    seen: set[str] = set()
    for e in entries:
        if e["key"] in seen:
            anomalies.append(f"key {e['key']} occurs more than once (the last occurrence is used)")
        seen.add(e["key"])
    return entries, unnamed, anomalies


def read_tag_bytes(tif) -> bytes | None:
    """Raw bytes of tag 34118 of the first page of an open tifffile.TiffFile, or None."""
    tag = tif.pages.first.tags.get(CZ_SEM_TAG)
    if tag is None:
        return None
    fh = tif.filehandle
    fh.seek(tag.valueoffset)
    return fh.read(tag.count)


def has_cz_sem(path: str | os.PathLike) -> bool:
    """True if the file is a TIFF whose first page carries tag 34118 (signature used by catalog)."""
    import tifffile

    try:
        with tifffile.TiffFile(path) as tif:
            return CZ_SEM_TAG in tif.pages.first.tags
    except Exception:
        return False


def read_zeiss(path: str | os.PathLike) -> dict:
    """Read the CZ_SEM metadata and the image geometry of a SmartSEM TIFF (see module header)."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        data = read_tag_bytes(tif)
        if data is None:
            raise ValueError("no CZ_SEM tag (34118) on the first page")
        page = tif.pages.first
        shape, dtype, n_pages = tuple(page.shape), str(page.dtype), len(tif.pages)
        try:
            ref = tif.sem_metadata
            ref_error = None if isinstance(ref, dict) else "tifffile returned no CZ_SEM dictionary"
        except Exception as err:                       # keep going with the raw parser
            ref, ref_error = None, f"tifffile CZ_SEM parser failed: {type(err).__name__}: {err}"
    entries, unnamed, anomalies = parse_cz_sem_bytes(data)
    if ref_error:
        anomalies.append(ref_error)
        parser = "raw"
    else:
        parser = "tifffile+raw"
        raw_labels = {e["key"]: e["label"] for e in entries if " (line " not in e["key"]}      # not a lone line
        ref_labels = {k: (v[0] if isinstance(v, tuple) and v else "") for k, v in ref.items() if k}
        for k in sorted(set(ref_labels) - set(raw_labels)):
            anomalies.append(f"key {k} found by tifffile only")
        for k in sorted(set(raw_labels) - set(ref_labels)):
            anomalies.append(f"key {k} found by the raw parser only")
        for k in sorted(set(raw_labels) & set(ref_labels)):
            if str(ref_labels[k]).strip() != raw_labels[k]:
                anomalies.append(f"key {k}: label differs between parsers")
    return {"entries": entries, "unnamed": unnamed, "parser": parser, "anomalies": anomalies,
            "shape": shape, "dtype": dtype, "n_pages": n_pages}


def entry_map(entries: list[dict]) -> dict[str, dict]:
    """key -> entry (the last occurrence wins, as in tifffile)."""
    return {e["key"]: e for e in entries}
