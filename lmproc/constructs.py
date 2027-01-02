# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.constructs -- sample annotation from DATED ANNOTATION WINDOWS of path rules
(for example which fusion construct, stain or treatment an image shows). Text
annotation only: it never changes pixels, channel roles or display colours.

Purpose
    Give every catalogued series a label (catalogue column `construct`, with
    `construct_source`, `construct_window` and `construct_fp_channel`) from the
    acquisition (local) date and the source path, using rules that a person writes
    in the configuration. The labels annotate reports, channel tables, PNG text and
    the OME provenance comment.

CONFIG (config section `constructs`; the section name is kept from earlier versions)
    windows:                       # searched in order; the first window whose
      - name:  'window_A'          # [start, end) contains the acquisition
        start: null                # local date wins. Dates are ISO
        end:   '2030-01-01'        # 'YYYY-MM-DD'; start inclusive, end
        rules: [...]               # EXCLUSIVE; null = open.
      - name:  'window_B'
        start: '2030-01-01'
        end:   '2030-02-01'
        label: 'TODO: ...'         # a window may label every image instead
      - ...                        # of using rules
    undated_label: 'TODO: ...'     # images without an acquisition date
    outside_label: '...'           # date matches no window
    primary_label_prefixes: []     # labels starting with one of these prefixes are
                                   # PRIMARY labels (see SEARCH ORDER); default none

    Each rule: {match: <regex on a path component>, label: <text>,
                fp_channel: <display colour carrying the labelled fluorescent
                protein, or ''>}.
    A window may also carry `no_match_label` / `no_match_fp_channel`: applied by
    lmproc.catalog to a dated series inside that window whose rules match nothing.

    LEGACY (still accepted): {before: 'YYYY-MM-DD', rules: [...]} is read as one
    window [open, before) plus 'not set - see construct register' for later dates.

SEARCH ORDER inside a window
    image name inside a multi-image container (.lif series name; LAS X files
    hold many samples) -> file name -> sub-folders (deepest first) -> session
    folder; the most specific level that matches wins and is recorded as
    `source`. At one level:
      * two different PRIMARY labels -> 'AMBIGUOUS: <a> / <b>' (never resolved
        silently);
      * at the image or file level a matching NON-primary label wins (a file
        name naming its own control inside a folder named for a primary label
        is labelled from its own name);
      * otherwise the first matching primary label, else the first matching rule.
    With no primary prefixes configured, every label is non-primary and the
    first matching rule of the most specific level wins.

Example with invented names (see config/lmproc/pipeline.example.yaml):
    constructs:
      primary_label_prefixes: ['GeneX']
      windows:
        - name: 'vector_1'
          start: null
          end: '2030-01-01'
          rules:
            - {match: '(?i)genex[-_ ]?1(?!\\d)', label: 'GeneX1-FP1 (vector 1)', fp_channel: 'green'}
            - {match: '(?i)(ctrl|control)', label: 'control (no fusion)', fp_channel: ''}

Not a command-line script; used by lmproc.catalog and lmproc.report.
Requires: Python standard library; lmproc.dedupe (pandas).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import re

from .dedupe import one_form

LEGACY_AFTER_LABEL = "not set - see construct register"


def _d(x):
    if x in (None, "", "null"):
        return None
    if isinstance(x, dt.date):
        return x
    return dt.date.fromisoformat(str(x)[:10])


def windows(cc: dict) -> list:
    """Normalised list of windows (legacy single-cutoff configs converted)."""
    if not cc:
        return []
    if "windows" in cc:
        return [dict(w, start=_d(w.get("start")), end=_d(w.get("end"))) for w in cc["windows"] or []]      # windows: with nothing below it
    # legacy: {before, rules}
    b = _d(cc.get("before"))
    return [dict(name="before-cutoff", start=None, end=b, rules=cc.get("rules", [])),
            dict(name="after-cutoff", start=b, end=None, label=LEGACY_AFTER_LABEL)]


def window_for(date, wins: list):
    for w in wins:
        if (w["start"] is None or date >= w["start"]) and (w["end"] is None or date < w["end"]):
            return w
    return None


def _as_date(v):
    """Catalogue dates arrive as date objects, ISO strings, None or NaN."""
    if v is None or (isinstance(v, float) and v != v):
        return None
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", "nodate", "nat"):
        return None
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _is_primary(label: str, prefixes) -> bool:
    return any(label.startswith(p) for p in (prefixes or ()))


def match_rules(rel: str, rules: list, image_name: str | None = None, primary_prefixes=()) -> tuple:
    """(label, fp_channel, level) from path rules; ('', '', '') if none match.
    `image_name` (the series name inside a multi-image container such as a
    LAS X .lif) is the most specific level when given. `primary_prefixes`:
    labels starting with one of these are primary labels (module header)."""
    parts = re.split(r"[\\/]", rel)
    levels = [("file", parts[-1])] + [("subfolder", p) for p in reversed(parts[1:-1])] + [("session", parts[0])]
    if image_name:
        levels = [("image", str(image_name))] + levels
    for lvl, text in levels:
        hits = [ru for ru in rules if re.search(one_form(ru["match"]), one_form(text))]
        pt = sorted({h["label"] for h in hits if _is_primary(h["label"], primary_prefixes)})
        if len(pt) > 1:
            return "AMBIGUOUS: " + " / ".join(pt), "", lvl
        other = [h for h in hits if not _is_primary(h["label"], primary_prefixes)]
        if lvl in ("image", "file") and other:  # image/file names its own label (e.g. a control)
            return other[0]["label"], other[0].get("fp_channel", ""), lvl
        if hits:
            h = [x for x in hits if _is_primary(x["label"], primary_prefixes)] or hits
            return h[0]["label"], h[0].get("fp_channel", ""), lvl
    return "", "", ""


def construct_label(rel: str, acq_local_date, cc: dict, image_name: str | None = None) -> dict:
    """
    -> {construct, construct_source, construct_window, construct_fp_channel}
    `construct_source` is the path level that matched, or the reason no rule
    was applied ('no-date', 'window-label', 'no-window').
    """
    out = dict(construct="", construct_source="", construct_window="", construct_fp_channel="")
    wins = windows(cc or {})
    if not wins:
        return out
    d = _as_date(acq_local_date)
    if d is None:
        out.update(construct=cc.get("undated_label", "TODO: no acquisition date - construct not assigned"),
                   construct_source="no-date")
        return out
    w = window_for(d, wins)
    if w is None:
        out.update(construct=cc.get("outside_label", "TODO: date outside every construct window"),
                   construct_source="no-window")
        return out
    out["construct_window"] = w.get("name", "")
    if w.get("label") is not None and not w.get("rules"):
        out.update(construct=w["label"], construct_source="window-label",
                   construct_fp_channel=w.get("fp_channel", ""))
        return out
    lab, fp, lvl = match_rules(rel, w.get("rules", []), image_name, cc.get("primary_label_prefixes") or ())
    out.update(construct=lab, construct_source=lvl, construct_fp_channel=fp)
    return out
