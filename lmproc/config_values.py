# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""The check of the values in a run configuration (since 1.4.1), for lmproc.cli.check_config: what is found here refuses the
configuration with exit code 2, before anything starts.

Up to 1.4.0 only the names of the keys were compared with the template. A value of the wrong type, or a word that no step
knows, was taken without a message and did something else than it said: `action: Hold` converted the undated images,
`sources: /data` was read letter by letter, a misspelt `start` in a dated window labelled the images of another period
(KNOWN_ISSUES 183).

    value_problems(cfg, allowed)   the problems, one sentence each, naming the key; [] when there is none
                                   allowed: the tree of lmproc.cli.allowed_keys, which holds the default of every key
    type_problems(cfg, allowed)    types, words and lists only, for the file that analysis_config names

    types   where the default is a mapping, a list, true/false, a number or a text, the value must be one too. An empty
            value (null) stays allowed where the steps take it as the default
    words   WORDS: the values that the steps know. A word in another case is refused and not guessed, as for
            convert.on_pixel_size_mismatch
    lists   the entries of constructs.windows, their rules and duplicates.rank_patterns: their keys (the template has
            empty lists there, so that it cannot name them), dates and regular expressions; the colours of render.merges

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import math
import os
import re

COLOURS = ("green", "red", "magenta", "blue", "cyan", "yellow", "grey")      # display colours of lmproc.channels
# The values that the steps know. Several keys have one: nothing else is made, whatever the word says.
WORDS = {
    "undated.action": ("hold", "convert"),
    "exclude_match": ("components", "prefix"),
    "duplicates.same_rel_path": ("flag", "legacy"),
    "tiff.compression": ("zlib",),
    "render.time_mode": ("first_and_max", "first"),
    "render.scale_bar.position": ("bottom-right", "bottom-left"),
    "analysis.intensity.projection": ("z_and_t", "z_t0"),
    **{f"analysis.intensity.background.{c}.method": ("mip_percentile", "constant")
       for c in ("camera", "photon_counting", "integrating", "unknown")},
    "analysis.flim.fit.source": ("auto", "ptu", "lasx_stored_decay"),
    "analysis.flim.fit.satellite": ("auto", "on", "off"),
    "analysis.flim.fit.estimator": ("poisson_mle",),
    "analysis.flim.fit.criterion": ("aic", "bic", "aicc"),
    "analysis.flim.fit.headline_default": ("tau_amp", "tau_int"),
    "analysis.flim.fit.z_mode": ("sum_all_z", "per_z"),
    "analysis.flim.phasor.calibration": ("fitted_gaussian_irf",),
    "analysis.flim.phasor.harmonic": (1,),
}
LIST_WORDS = {
    "include_classes": ("raw", "deconvolved", "cs_projection"),
    "analysis.flim.fit.irf_models": ("gaussian", "emg"),
}
# lists of texts for which the template has an empty list or no other example
TEXT_LISTS = ("sources", "exclude_paths", "exclude_dir_names", "exclude_files", "session_containers", "duplicates.prefer",
              "duplicates.deprioritize_name_patterns", "constructs.primary_label_prefixes", "analysis.flim.ptu.search_dirs")
EMPTY_ITEMS_COUNT = ("sources", "deconvolved_suffixes", "session_containers", "duplicates.backup_patterns",
                     "duplicates.deprioritize_name_patterns", "lasx_derived.name_patterns")     # '' would match every name
PATTERN_LISTS = ("session_containers", "duplicates.backup_patterns", "duplicates.deprioritize_name_patterns",
                 "lasx_derived.name_patterns")
MERGE_COLOURS = (*COLOURS, "*", "TL")
# render.scale_bar: (lowest, highest) number that has a meaning. target_fraction: 0 gave the shortest bar of all
SCALE_BAR_NUMBERS = {"target_fraction": (0.01, 1), "max_fraction": (0.01, 1), "min_px": (1, None), "thickness_fraction": (0, 1),
                     "min_thickness_px": (1, None), "margin_fraction": (0, 1), "min_margin_px": (0, None), "outline_fraction": (0, None),
                     "label_height_fraction": (0, 1), "min_label_px": (1, None), "anisotropy_tolerance": (0, None)}
RANGES = ("render.fl_percentiles", "render.tl_percentiles", "analysis.flim.display.tau_percentiles",
          "analysis.flim.fit.tau_bounds_ns", "analysis.flim.fit.sigma_bounds_ns", "analysis.flim.fit.tau_irf_bounds_ns",
          "analysis.flim.fit.chi2_red_range",
          "render.scale_bar.plausible_um_per_px", "analysis.spectral.axis_nm")                  # [low, high]
REQUIRED = ("sources", "timezone", "deconvolved_suffixes", "tiff", "render")          # no step has a default for them
NOT_EMPTY = ("tiff", "render")                                      # sections that the steps read without a default
WINDOW_KEYS = ("name", "start", "end", "label", "fp_channel", "rules", "no_match_label", "no_match_fp_channel")
RULE_KEYS = ("match", "label", "fp_channel")
RANK_KEYS = ("name", "regex")


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _words(words) -> str:
    return ", ".join(str(w) for w in words)


def _bad_regex(v) -> str:
    try:
        re.compile(v)
    except (re.error, TypeError) as e:
        return str(e)
    return ""


def _is_word(v, words, key: str) -> bool:
    if key == "analysis.flim.fit.satellite" and isinstance(v, bool):         # YAML reads on and off as true and false
        return True
    if key == "analysis.flim.fit.criterion" and isinstance(v, str):          # lmproc.flim takes it in any case
        v = v.lower()
    return not isinstance(v, bool) and v in words


def _list_problems(key: str, v: list, default: list) -> list:
    out = []
    if key in LIST_WORDS:
        bad = [x for x in v if x not in LIST_WORDS[key]]
        return [f"'{key}' holds {bad[0]!r}; valid values: {_words(LIST_WORDS[key])}"] if bad else []
    if key in TEXT_LISTS or (default and all(isinstance(x, str) for x in default)):
        for i, x in enumerate(v):
            if x is None or x == "":
                if key in EMPTY_ITEMS_COUNT:
                    out.append(f"'{key}[{i}]' is empty")
            elif not isinstance(x, str):
                out.append(f"'{key}[{i}]' is {x!r}; it must be a text (write it in quotes)")
            elif key in PATTERN_LISTS and _bad_regex(x):
                out.append(f"'{key}[{i}]' ({x!r}) is not a valid regular expression: {_bad_regex(x)}")
    elif default and all(_number(x) for x in default):
        bad = [x for x in v if not _number(x)]
        if bad:
            out.append(f"'{key}' holds {bad[0]!r}, which is not a number")
        elif key == "render.scale_bar.allowed_mantissas" and not (v and all(x > 0 for x in v)):
            out.append(f"'{key}' is {v!r}; it must hold at least one number, all above 0 (for no scale bar at all: render.scale_bar.enabled: false)")
        elif key in RANGES and not (len(v) == 2 and v[0] < v[1]):
            out.append(f"'{key}' is {v!r}; it must be two numbers, the lower one first")
        elif key in ("render.fl_percentiles", "render.tl_percentiles") and not (0 <= v[0] and v[1] <= 100):
            out.append(f"'{key}' is {v!r}; percentiles lie between 0 and 100")
    return out


def type_problems(cfg: dict, allowed: dict, where: str = "") -> list:
    """Types, words and lists of every key that the template (or the analysis and FLIM blocks) has."""
    out = []
    for k, v in cfg.items():
        key = f"{where}.{k}" if where else str(k)
        if k not in allowed:                      # refused by unknown_keys
            continue
        default = allowed[k]
        if v is None and key == "render.time_mode":                      # empty: the default
            continue
        if key in WORDS and not isinstance(v, (dict, list)):
            if not _is_word(v, WORDS[key], key):
                only = "the only value that has an effect is" if len(WORDS[key]) == 1 else "valid values:"
                out.append(f"'{key}' is {v!r}; {only} {_words(WORDS[key])}")
        elif isinstance(default, dict):
            if isinstance(v, dict):
                out += type_problems(v, default, key)
            elif v is not None:
                out.append(f"'{key}' is {v!r}; it must be a section with keys of its own (key: value)")
            elif key in NOT_EMPTY or key.startswith("analysis.") and key != "analysis.flim":
                out.append(f"'{key}' is empty; " + ("give its keys, as in the example configuration" if key in NOT_EMPTY else "leave the key out, or give its keys"))
        elif isinstance(default, list):
            if isinstance(v, list):
                out += _list_problems(key, v, default)
            elif v is not None or key in ("sources", "deconvolved_suffixes", "lasx_derived.name_patterns", "render.fl_percentiles", "render.tl_percentiles"):
                out.append(f"'{key}' is {v!r}; it must be a list, also for one entry: [{v!r}]" if v is not None else
                           f"'{key}' is empty; it must be two numbers, the lower one first" if key in RANGES else
                           f"'{key}' is empty; it must be a list ([] for none)")
        elif isinstance(default, bool):
            if not isinstance(v, bool):
                out.append(f"'{key}' is {v!r}; it must be true or false (without quotes)")
        elif _number(default):
            if v is not None and not _number(v):
                hint = " (write 1.0e-9 and not 1e-9, which YAML reads as a text)" if isinstance(v, str) and "e" in v.lower() else ""
                out.append(f"'{key}' is {v!r}; it must be a number, without quotes{hint}")
        elif isinstance(default, str) or key in ("analysis_config", "analysis.output_root"):
            if v is not None and not isinstance(v, str):
                out.append(f"'{key}' is {v!r}; it must be a text (write it in quotes)")
    return out


def _entry(key: str, x, keys) -> list:
    if not isinstance(x, dict):
        return [f"'{key}' is {x!r}; it must have the keys {_words(keys)}"]
    return [f"'{key}.{k}' is not a known key (misspelt? valid keys: {_words(keys)})" for k in x if k not in keys]


def _colour(key: str, x: dict, name: str) -> list:
    v = x.get(name)
    return [] if v in (None, "") or v in COLOURS else [f"'{key}.{name}' is {v!r}; valid values: {_words(COLOURS)}, or '' for none"]


def window_problems(windows) -> list:
    """constructs.windows (lmproc/constructs.py): every entry, its dates and its rules."""
    out = []
    for i, w in enumerate(windows if isinstance(windows, list) else []):
        key = f"constructs.windows[{i}]"
        out += _entry(key, w, WINDOW_KEYS)
        if not isinstance(w, dict):
            continue
        ends = {}
        for name in ("start", "end"):
            v = w.get(name)
            if v in (None, "", "null"):
                continue
            try:                                  # read as lmproc.constructs reads it, which cannot use a date with a time
                if isinstance(v, dt.datetime):
                    raise ValueError(v)
                ends[name] = v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])
            except ValueError:
                out.append(f"'{key}.{name}' is {str(v)!r}; it must be a date of the form '2030-01-05', or null")
        if len(ends) == 2 and not ends["start"] < ends["end"]:
            out.append(f"'{key}' ends ({ends['end']}) before it starts ({ends['start']}); the end is the first day after the window")
        out += _colour(key, w, "fp_channel") + _colour(key, w, "no_match_fp_channel")
        rules = w.get("rules")
        if rules is not None and not isinstance(rules, list):
            out.append(f"'{key}.rules' must be a list of rules")
            continue
        for j, r in enumerate(rules or []):
            rkey = f"{key}.rules[{j}]"
            out += _entry(rkey, r, RULE_KEYS)
            if not isinstance(r, dict):
                continue
            if not isinstance(r.get("match"), str) or _bad_regex(r["match"]):
                out.append(f"'{rkey}.match' is {r.get('match')!r}; it must be a regular expression")
            if not isinstance(r.get("label"), str):
                out.append(f"'{rkey}.label' is {r.get('label')!r}; it must be a text")
            out += _colour(rkey, r, "fp_channel")
    names = [str(w.get("name") or "") for w in windows if isinstance(w, dict)] if isinstance(windows, list) else []
    same = sorted({n for n in names if names.count(n) > 1})           # catalog finds the no_match_label by the name of the window
    if same and any(isinstance(w, dict) and w.get("no_match_label") and str(w.get("name") or "") in same for w in windows):
        out.append(f"'constructs.windows' holds {names.count(same[0])} windows with the name {same[0]!r}; with a no_match_label each window "
                   "needs a name of its own")
    return out


def merge_problems(merges) -> list:
    """render.merges: with a colour that no channel can have, the merge would be missing for every image."""
    out = []
    for name, spec in merges.items() if isinstance(merges, dict) else ():
        key = f"render.merges.{name}"
        colours = spec.get("colours") if isinstance(spec, dict) else None
        if not isinstance(colours, list) or not colours:
            if spec is None or isinstance(spec, dict) and not colours:          # another type: type_problems
                out.append(f"'{key}' needs a list of colours; leave the whole line out for no such merge")
            continue
        bad = [x for x in colours if x not in MERGE_COLOURS]
        if bad:
            out.append(f"'{key}.colours' holds {bad[0]!r}; valid values: {_words(MERGE_COLOURS)}")
    return out


def rank_problems(patterns) -> list:
    """duplicates.rank_patterns: {name, regex}, or the regular expression alone."""
    out = []
    for i, x in enumerate(patterns if isinstance(patterns, list) else []):
        key = f"duplicates.rank_patterns[{i}]"
        if isinstance(x, str):
            x = {"regex": x}
        out += _entry(key, x, RANK_KEYS)
        if isinstance(x, dict) and (not isinstance(x.get("regex"), str) or _bad_regex(x["regex"])):
            out.append(f"'{key}.regex' is {x.get('regex')!r}; it must be a regular expression")
    return out


def background_problems(cfg: dict) -> list:
    """analysis.intensity.background: a method without the number that it needs, and a number that is none of its kind."""
    at = cfg
    for key in ("analysis", "intensity", "background"):
        at = at.get(key) if isinstance(at, dict) else None
    out = []
    for name, d in (at if isinstance(at, dict) else {}).items():
        if not isinstance(d, dict):
            continue
        where = f"'analysis.intensity.background.{name}'"
        given = "photon_counting" if name == "photon_counting" else "the others"           # the number of its own method has a default
        for method, key, has, what in (("constant", "value", "photon_counting", "the offset of the camera, for example the mean of a picture taken with the shutter closed"),
                                       ("mip_percentile", "percentile", "the others", "for example 1.0")):
            if d.get("method") == method and (d.get(key) is None if key in d else given != has) and not (cfg.get("analysis_config") and key not in d):
                out.append(f"{where} has the method {method} and no {key}; give it ({what})")
        value, percentile = d.get("value"), d.get("percentile")
        if _number(value) and not math.isfinite(value):
            out.append(f"{where}: value is {value!r}; it must be a finite number")
        if _number(percentile) and not 0 <= percentile <= 100:
            out.append(f"{where}: percentile is {percentile!r}; percentiles lie between 0 and 100")
        if value is not None and d.get("method") != "constant" and not cfg.get("analysis_config") and name != "photon_counting":
            out.append(f"{where} has a value, which only the method constant uses; write method: constant beside it")
    return out


def value_problems(cfg: dict, allowed: dict) -> list:
    def sub(section, key):
        return cfg[section].get(key) if isinstance(cfg.get(section), dict) else None
    out = type_problems(cfg, allowed)
    out += [f"'{k}' is missing" for k in REQUIRED if k not in cfg]
    if cfg.get("sources") == []:
        out.append("'sources' is an empty list; name at least one source folder")
    tz = cfg.get("timezone")
    if "timezone" in cfg and not (isinstance(tz, str) and tz.strip().startswith("<")):       # a placeholder: named already
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(tz)
        except Exception:                         # TypeError, ValueError, ZoneInfoNotFoundError, IsADirectoryError
            out.append(f"'timezone' is {tz!r}, which is not a name of the tz database (for example 'Etc/UTC' or 'Etc/GMT+8')")
    rx = sub("cs_projection", "suffix_regex")
    if isinstance(rx, str) and _bad_regex(rx):
        out.append(f"'cs_projection.suffix_regex' ({rx!r}) is not a valid regular expression: {_bad_regex(rx)}")
    elif rx is None and isinstance(cfg.get("cs_projection"), dict) and "suffix_regex" in cfg["cs_projection"]:
        out.append("'cs_projection.suffix_regex' is empty; leave the key out for the default, or set cs_projection.enabled: false")
    organisms = sub("naming", "organisms")
    if isinstance(organisms, dict):
        out += [f"'naming.organisms.{k}' is {v!r}; it must be a list, also for one word: [{v!r}]" for k, v in organisms.items()
                if v is not None and not isinstance(v, list)]
    out += window_problems(sub("constructs", "windows")) + rank_problems(sub("duplicates", "rank_patterns"))
    out += merge_problems(sub("render", "merges"))
    if isinstance(cfg.get("render"), dict) and "merges" in cfg["render"] and cfg["render"]["merges"] is None:
        out.append("'render.merges' is empty; write {} for no merges")
    render = cfg["render"] if isinstance(cfg.get("render"), dict) else {}

    def whole(x, low, high=math.inf):
        return _number(x) and low <= x <= high and x == int(x)
    if "max_png_px" in render and not whole(render["max_png_px"], 1):
        out.append(f"'render.max_png_px' is {render['max_png_px']!r}; it must be a whole number above 0 (a very large one for no limit)")
    bar = render["scale_bar"] if isinstance(render.get("scale_bar"), dict) else {}
    for k, (low, high) in SCALE_BAR_NUMBERS.items():
        if _number(bar.get(k)) and not low <= bar[k] <= (math.inf if high is None else high):
            out.append(f"'render.scale_bar.{k}' is {bar[k]!r}; it must be " + (f"{low} or more" if high is None else f"from {low} to {high}"))
    out += [f"'render.scale_bar.{k}' is empty; write true or false, or leave the key out for the default (true)"
            for k in ("enabled", "label") if k in bar and bar[k] is None]
    for k in ("bar_rgb", "outline_rgb"):
        if isinstance(bar.get(k), list) and not (len(bar[k]) == 3 and all(whole(x, 0, 255) for x in bar[k])):
            out.append(f"'render.scale_bar.{k}' is {bar[k]!r}; it must be three whole numbers from 0 to 255 (red, green, blue)")
    if isinstance(bar.get("font_path"), str) and bar["font_path"] and not os.path.isfile(bar["font_path"]):
        out.append(f"'render.scale_bar.font_path' is {bar['font_path']!r}, and no such file is there")
    out += background_problems(cfg)
    if cfg.get("flim"):                           # read by no step: `analyse` takes the FLIM settings under analysis.flim
        out.append("'flim' has no effect at this place; put it under 'analysis' (analysis: {flim: {...}})")
    return out
