# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.config -- decision rules, seeds and report wording of the QC steps, read from one YAML file.

Purpose
    Every value that a study decides (the names of its reference classes, the random seeds of the blinded
    review, which published lifetime belongs to which treatment, notes printed into the reports) is a
    configuration value here, not a constant in the code. A step reads the file given with --config; keys
    that are not given keep the generic default of DEFAULTS below. Keys whose default is None are required
    by the steps that use them and are refused with a message that names the key.
Inputs
    A YAML file shaped like config/lmproc/qc/qc.example.yaml (copy it outside the repository and fill it in).
    Unknown sections or keys are an error (a typing mistake must not be ignored silently). So are, since 1.4.1, a
    '<placeholder>' of the template that is still there, and a rule of flim.reference_rules with an unknown key or mode
    or without a value that its mode needs.
Outputs
    A plain nested dict (load_config) and the helper require(cfg, "section.key").
Parameters (sections)
    vocabulary   reference_classes, positive_control_class: the values of column reference_class of table 04
                 that mark reference images and positive controls (see lmproc.qc.schema)
    intensity    families_without_exposure_normalisation: channel families (column ch_family) whose signal is
                 never exposure-normalised (photon counting); min_references_above_control: fewest reference images
                 for the flag 'above control' (3 or more)
    review       seeds and sample sizes of the blinded visual review
    flim         instrument constants of the lifetime step, its random seed, and the treatment -> published
                 reference-lifetime rules
    averages     seed of the group documents, display names, report notes
    summary      notes and open items printed in the cross-date summary
How to run
    Not run on its own; every step calls load_config(args.config).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import copy
import os


class ConfigError(Exception):
    """A configuration file is missing, malformed, has unknown keys, or lacks a required value."""


# Generic defaults. None = required (no generic value exists; the study sets it).
DEFAULTS = {
    "vocabulary": {
        # values of reference_class in table 04 that mark reference images (never treated, used as background)
        "reference_classes": ["negative control", "untreated tissue", "unstained, same session"],
        # value of reference_class that marks a positive control (evaluated like a treated image, never a reference)
        "positive_control_class": "positive control (never used as background)",
    },
    "intensity": {
        # photon-counting families: no exposure normalisation of the absolute signal (tiers A-, B-, C- give ratio only)
        "families_without_exposure_normalisation": ["LASX"],
        # fewest reference images for the flag 'above control'; with fewer the flag is at most 'candidate'. 3 is the smallest value
        "min_references_above_control": 3,
    },
    "review": {
        "seed_round1": None,                 # integer; random sample and code order of round 1
        "seed_round2": None,                 # integer; random sample and code order of round 2
        "round1_max_not_above": 40,          # cap of the stratified sample of stable 'not above control' images
        "round1_n_references": 30,           # blinded reference images in round 1
        "round2_n_references": 20,           # further blinded reference images in round 2
        "round2_n_repeats_per_score": 5,     # blind repeats of round-1 images scored S and scored A (each)
        "round2_repeat_random_state": 1,     # pandas random_state of the repeat draw
    },
    "flim": {
        "rng_seed": None,                    # integer; Monte Carlo permutation test (only when exact enumeration is too large)
        "rep_rate_mhz": 80.0,                # laser repetition rate
        "tcspc_bin_ns": 0.09696969697,       # TCSPC bin width of the stored decays
        "delta_seed_ns": {920: 7.96, 1100: 7.85},   # delay fixed-line pulse -> tunable-line pulse, by tunable wavelength
        "delta_half_range_ns": 0.25,
        "tau_max_ns": None,                  # None = half the pulse period
        "minor_pulse_fraction": 0.10,
        "min_photons": 10000,
        "chi2_ok": [0.8, 1.5],
        "alpha": 0.05,
        "min_n_baseline": 3,
        "n_workers": 8,
        # treatment (value of column treatment of table 04) -> rule; see lmproc.qc.lifetime, step 3b
        #   {mode: direct, exact: <fluorophore row>, label: <text>}
        #   {mode: substitute, prefix: <start of fluorophore rows>, label: <text>}
        #   {mode: none, context_prefix: <start of rows shown as context only>, context_name: <text>}
        "reference_rules": {},
        "class_substitute": "consistent with substitute reference range (parent dye in solution; low confidence)",
        "class_substitute_away": "lifetime shifted, not toward substitute reference range (parent dye in solution; low confidence)",
        "cross_date_note": "",               # appended in brackets to the cross-date comparison_strength text
    },
    "averages": {
        "seed": None,                        # integer; group seed = [seed, CRC-32 of the group title]
        "organism_names": {},                # organism code -> name printed on the cover page
        "family_names": {"LASX": "LAS X (Leica)", "SpinSR_SD": "spinning disk",
                         "SpinSR_SR": "super-resolution mode", "widefield_filterset": "widefield, filter sets",
                         "RGB": "colour camera"},
        "family_short_names": {"LASX": "LAS X", "SpinSR_SD": "spinning disk", "SpinSR_SR": "super-resolution", "widefield_filterset": "widefield"},
        "visual_score_note": "Visual scores are blinded scores on down-sampled renders (S = clear structured signal), not an expert annotation.",
        "flim_page_note": "",                # extra line under the lifetime page (for example missing published lifetimes)
        "footer_note": "unpublished data",
    },
    "summary": {
        "organism_short_names": {},          # organism code -> short label on the bar charts
        "visual_score_note": "Visual scores are blinded scores on down-sampled renders; they are not an expert annotation and should be confirmed on the flagged images.",
        "lifetime_note": "",                 # paragraph under the table of published lifetimes
        "highlight_treatments": [],          # treatments whose intensity-only flags get a paragraph of their own
        "open_items": [
            "Lifetime references: a measurement of each fluorophore expressed alone (or the purified protein) on the same instrument would replace missing published values.",
            "Visual scores: the images with evidence, and a sample of those without, should be confirmed by a second observer; the review sheets are stored with the analysis.",
            "Replication: identifiers of the biological replicates and of the fields are needed for an analysis per replicate; statements are per image.",
            "Intensity rule: the pre-specified rule requires the expected channel to exceed the references relative to every other channel; bright expression that also raises a neighbouring channel fails this criterion. The rule is kept as the primary column and the two absolute criteria are reported beside it.",
        ],
    },
}


# mappings whose keys are chosen by the user (merged by update, keys not checked)
FREE_MAPPINGS = {"delta_seed_ns", "reference_rules", "organism_names", "family_names", "family_short_names",
                 "organism_short_names"}


# mode of a rule of flim.reference_rules -> the keys that it needs; and every key that a rule can have
RULE_NEEDS = {"direct": ("exact",), "substitute": ("prefix",), "none": ()}
RULE_KEYS = ("mode", "exact", "prefix", "label", "context_prefix", "context_name")


def _placeholder_keys(obj, where="") -> list:
    """Dotted keys of the mappings whose own name is still a '<placeholder>' (lmproc.cli.placeholders looks at the values)."""
    from lmproc.cli import placeholders
    if isinstance(obj, list):
        return [x for v in obj for x in _placeholder_keys(v, where)]
    if not isinstance(obj, dict):
        return []
    return [f"{where}{k}" for k in obj if placeholders(str(k), "x")] + [x for k, v in obj.items() for x in _placeholder_keys(v, f"{where}{k}.")]


def _check_rules(rules: dict) -> None:
    """Refuse a rule that the lifetime step would take for another one, or for none."""
    for treatment, rule in (rules or {}).items():
        at = f"flim.reference_rules.{treatment}"
        if not isinstance(rule, dict):
            raise ConfigError(f"'{at}' must be a mapping with the key mode ({', '.join(RULE_NEEDS)})")
        unknown = [str(k) for k in rule if k not in RULE_KEYS]
        if unknown:
            raise ConfigError(f"unknown key '{at}.{unknown[0]}' (known: {', '.join(RULE_KEYS)})")
        if str(rule.get("mode")) not in RULE_NEEDS:
            raise ConfigError(f"'{at}.mode' is '{rule.get('mode')}' (known: {', '.join(RULE_NEEDS)})")
        number = [k for k in ("exact", "prefix", "context_prefix") if rule.get(k) is not None and not isinstance(rule[k], str)]
        if number:                               # compared with a column of texts: 488 is not '488' there
            raise ConfigError(f"'{at}.{number[0]}' must be a text: write it in quotes")
        needs = RULE_NEEDS[rule["mode"]] + (("context_name",) if rule.get("context_prefix") else ())
        missing = [k for k in needs if rule.get(k) in (None, "")]
        if missing:
            raise ConfigError(f"'{at}.{missing[0]}' is not given (needed by " + (f"mode {rule['mode']}" if missing[0] != "context_name" else "context_prefix") + ")")


def _merge(base: dict, new: dict, where: str) -> dict:
    out = copy.deepcopy(base)
    for k, v in (new or {}).items():
        if k not in base:
            raise ConfigError(f"unknown key '{where}{k}' (known: {', '.join(sorted(base))})")
        if k in FREE_MAPPINGS:
            if v is not None and not isinstance(v, dict):
                raise ConfigError(f"'{where}{k}' must be a mapping")
            out[k] = {**(base[k] or {}), **(v or {})}
        elif isinstance(base[k], dict) and isinstance(v, dict):
            out[k] = _merge(base[k], v, f"{where}{k}.")
        elif isinstance(base[k], dict):
            raise ConfigError(f"'{where}{k}' must be a mapping of keys (known: {', '.join(sorted(base[k]))})")
        else:
            out[k] = v
    return out


def load_config(path: str | None) -> dict:
    """DEFAULTS merged with the YAML file at `path` (None: DEFAULTS only)."""
    if not path:
        return copy.deepcopy(DEFAULTS)
    if not os.path.isfile(path):
        raise ConfigError(f"configuration file not found: {path}")
    import yaml
    with open(path, encoding="utf-8") as fh:
        try:
            data = yaml.safe_load(fh) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"configuration file is not valid YAML: {path}: {e}") from e
        except UnicodeDecodeError as e:
            raise ConfigError(f"configuration file is not a text in UTF-8: {path}: {e}; save it with the encoding UTF-8") from e
    if not isinstance(data, dict):
        raise ConfigError(f"configuration file must hold a mapping of sections: {path}")
    from lmproc.cli import placeholders
    unfilled = placeholders(data) + _placeholder_keys(data)
    if unfilled:
        raise ConfigError(f"'<placeholder>' of the template not filled in: {', '.join(unfilled)} ({path})")
    cfg = _merge(DEFAULTS, data, "")
    _check_rules(cfg["flim"]["reference_rules"])
    n = cfg["intensity"]["min_references_above_control"]
    if isinstance(n, bool) or not isinstance(n, int) or n < 3:             # below 3 there is no useful limit (known issue 391)
        raise ConfigError(f"'intensity.min_references_above_control' must be a whole number of 3 or more, not {n!r}")
    return cfg


def require(cfg: dict, dotted: str):
    """Value of 'section.key'; raises ConfigError naming the key when it is None (required, not set)."""
    sec, key = dotted.split(".", 1)
    v = cfg.get(sec, {}).get(key)
    if v is None:
        raise ConfigError(f"configuration value '{dotted}' is required by this step and is not set: give it in the "
                          f"file passed with --config (see config/lmproc/qc/qc.example.yaml)")
    return v


def ref_classes(cfg: dict) -> tuple:
    """Reference classes as a tuple (the form the steps compare with)."""
    return tuple(cfg["vocabulary"]["reference_classes"])
