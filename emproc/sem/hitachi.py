# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.hitachi -- reader for Hitachi SU-series "[SemImageFile]" sidecar files.

Purpose
    Hitachi SEM software saves each micrograph as an image file (TIFF, BMP or JPEG) plus a text
    sidecar of the same stem that starts with the section line "[SemImageFile]" and holds about
    85 "Key=Value" lines. The sidecar names its image in the key ImageName.

    Parsing rules (fixed; an earlier multi-line regular expression ran across line ends and
    corrupted values):
      * encoding: a byte-order mark decides (FF FE / FE FF = UTF-16, EF BB BF = UTF-8); without a
        BOM, bytes with NULs in every other position are UTF-16-LE; otherwise UTF-8 is tried and
        then cp1252. Only the encodings listed in the configuration (catalog.sidecar_encodings)
        are accepted.
      * the text is split into lines; each line is split at its FIRST '=' only, so a value may
        itself contain '=' (e.g. Condition=Vacc=10.0kV Mag=x500 ...);
      * "[...]" lines open a section; empty lines are skipped; other lines without '=' and
        repeated keys are reported as anomalies (the first occurrence is used). Their text is kept
        under a name of its own, "<key> (line <number>)", with the key before a line without '='.

    Documented units used by emproc.sem.fields (anything else -> unit_unknown):
      PixelSize nm (number only); MicronMarker nm (length of the on-screen scale bar);
      FOV "<number> <unit>"; AcceleratingVoltage "NNN Volt"; WorkingDistance "NNN um";
      EmissionCurrent "NNN nA"; Vacuum Pa (number only; blank = high vacuum);
      StagePositionX/Y/Z: TODO nm assumed for the number-only values (to be confirmed against
      Hitachi documentation); Date MM/DD/YYYY (TODO: confirm the order in Hitachi documentation).

Inputs
    path of a sidecar text file (opened read-only)
Outputs
    sniff_sidecar(path) -> True if the file starts with "[SemImageFile]"
    read_sidecar(path, encodings) -> dict with
        entries    list of {section, key, raw, order}
        encoding   encoding used
        anomalies  list of text notes
        image      path of the image named by ImageName (FileName in the files of the S-3600N) in the same folder (None if absent)
Parameters
    encodings   allowed encodings, e.g. ["utf-16", "utf-8", "cp1252"]
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
from pathlib import Path

SIGNATURE = "[SemImageFile]"
SUPPORTED_ENCODINGS = ("utf-16", "utf-8", "cp1252")
SNIFF_BYTES = 256


class SidecarError(ValueError):
    """The sidecar cannot be decoded with an allowed encoding or is not a [SemImageFile] file."""


def detect_encoding(data: bytes, encodings=SUPPORTED_ENCODINGS) -> tuple[str, str]:
    """(encoding name, decoded text) of sidecar bytes following the rules of the module header."""
    allowed = [e.lower() for e in encodings]
    tried = []
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        cands = ["utf-16"]
    elif data[:3] == b"\xef\xbb\xbf":
        cands = ["utf-8-sig"]
    elif len(data) >= 4 and data[1:64:2].count(0) >= len(data[1:64:2]) * 0.9:
        cands = ["utf-16-le"]
    else:
        cands = ["utf-8", "cp1252"]
    for enc in cands:
        family = "utf-16" if enc.startswith("utf-16") else "utf-8" if enc.startswith("utf-8") else enc
        if family not in allowed:
            tried.append(f"{enc} (not allowed by catalog.sidecar_encodings)")
            continue
        try:
            return enc, data.decode(enc)
        except UnicodeDecodeError:
            tried.append(enc)
    raise SidecarError(f"cannot decode the sidecar; tried {tried}")


def sniff_sidecar(path: str | os.PathLike, encodings=SUPPORTED_ENCODINGS) -> bool:
    """True if the first non-empty line of the file is [SemImageFile] (reads at most 256 bytes).

    A file that cannot be opened raises OSError: "unreadable" is not "not a sidecar", so the
    caller reports it (emproc.sem.steps.catalog writes a warning to errors.csv). The signature is plain ASCII, so
    text after it that cannot be decoded (256 bytes can end within a character) does not matter here, and neither does
    `encodings`: a sidecar in an encoding that is not allowed is a sidecar, and read_sidecar gives the reason."""
    with open(path, "rb") as fh:
        head = fh.read(SNIFF_BYTES)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    else:
        enc = "utf-16-le" if len(head) >= 4 and head[1:64:2].count(0) >= len(head[1:64:2]) * 0.9 else "utf-8-sig"
    for line in head.decode(enc, errors="replace").splitlines():
        if line.strip():
            return line.strip() == SIGNATURE
    return False


def parse_sidecar_text(text: str) -> tuple[list[dict], list[str]]:
    """Line-by-line parser (split at the first '='); returns (entries, anomalies)."""
    entries: list[dict] = []
    anomalies: list[str] = []
    section = key = ""
    seen: set[tuple[str, str]] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        s = line.strip().lstrip("\ufeff")
        if not s:
            continue
        if s.startswith("[") and s.endswith("]") and "=" not in s:
            section = s[1:-1]
            continue
        if "=" not in s:
            anomalies.append(f"line {lineno}: no '=' in {s[:60]!r}")
            entries.append({"section": section, "key": f"{key} (line {lineno})".strip(), "raw": s, "order": len(entries)})
            continue
        key, raw = s.split("=", 1)
        key, raw = key.strip(), raw.strip()
        if (section, key) in seen:
            anomalies.append(f"line {lineno}: key {key} repeated (the first occurrence is used)")
            entries.append({"section": section, "key": f"{key} (line {lineno})", "raw": raw, "order": len(entries)})
            continue
        seen.add((section, key))
        entries.append({"section": section, "key": key, "raw": raw, "order": len(entries)})
    if not entries or entries[0]["section"] != SIGNATURE.strip("[]"):
        anomalies.append("the first key is not in a [SemImageFile] section")
    return entries, anomalies


def read_sidecar(path: str | os.PathLike, encodings=SUPPORTED_ENCODINGS) -> dict:
    """Read a [SemImageFile] sidecar (see module header). Raises SidecarError if it is not one."""
    p = Path(path)
    with open(p, "rb") as fh:
        data = fh.read()
    enc, text = detect_encoding(data, encodings)
    first = next((ln.strip().lstrip("\ufeff") for ln in text.splitlines() if ln.strip()), "")
    if first != SIGNATURE:
        raise SidecarError(f"first line is not {SIGNATURE}")
    entries, anomalies = parse_sidecar_text(text)
    values = {e["key"]: e["raw"] for e in entries}
    image = None
    name = values.get("ImageName") or values.get("FileName", "")        # the S-3600N writes FileName
    if name:
        if Path(name).name != name:
            anomalies.append("ImageName (FileName) holds a folder part; only the file name is used")
        cand = p.parent / Path(name.replace("\\", "/")).name
        image = cand if cand.is_file() else None
        if image is None:
            anomalies.append("the image named by ImageName (FileName) is not in the sidecar's folder")
    else:
        anomalies.append("no ImageName key")
    return {"entries": entries, "encoding": enc, "anomalies": anomalies, "image": image}


def other_form(entries: list[dict]) -> str:
    """The reason why a [SemImageFile] text of another form is not read, else "" (known issue 423).

    The scanning transmission microscope HF5000 writes the same first line, but its keys have other names ("File name", "Data size",
    "Accelerating voltage" without a unit). Neither the units of its values nor the meaning of its PixelSize were compared with a
    second source, so it is not read as if it were a scanning electron microscope."""
    values = entry_map(entries)
    if values.get("ImageName") or values.get("FileName") or not values.get("File name"):
        return ""
    return (f"a [SemImageFile] text of another form (key 'File name' in the place of ImageName, instrument "
            f"{values.get('InstrumentName') or values.get('InstructName') or 'not named'}), as the transmission microscope HF5000 writes it: not read")


def entry_map(entries: list[dict]) -> dict[str, str]:
    """key -> raw value text (first occurrence)."""
    out: dict[str, str] = {}
    for e in entries:
        out.setdefault(e["key"], e["raw"])
    return out
