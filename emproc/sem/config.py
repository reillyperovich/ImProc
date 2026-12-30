# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.config -- load and validate the YAML configuration of SEmProc.

Purpose
    All data-specific values (source folders, work folder) live in one YAML file outside the
    repository; the code holds none. This module refuses, with a message naming the key:
      * a file that is not a YAML mapping, unknown top-level keys, unknown keys in a section;
      * any value that is still a "<placeholder>" of the template (anywhere in the file);
      * a value of the wrong type or outside its allowed set;
      * a work_dir inside the code repository, inside a source folder, or holding a source;
      * a source folder that does not exist.
    The command line turns every refusal into exit code 2 before any step runs.

Structure (template with comments: config/emproc/sem/pipeline.example.yaml)
    sources        list of folders scanned recursively, opened read-only        (required)
    work_dir       folder receiving every output, one sub-folder per step       (required)
    exclude_globs  glob patterns matched against the source-relative path (/)   (optional, [])
    catalog        hash: sha256 ; sidecar_encodings: subset of [utf-16, utf-8, cp1252] ;
                   on_calibration_mismatch: refuse | field_width | pixel_size ;
                   on_calibration_mismatch_of: the same for single files, {pattern of the source-relative path: value} ;
                   calibration_tolerance: number, 0 < value <= 0.1 (relative; default 0.005 = 0.5 %)
    databar        method: auto | none
    convert        compression: zlib | none ; write_original_metadata: true | false
    render         max_px: int >= 64 ; scale_bar_fraction: [min, max] with 0 < min < max < 1 ;
                   series: list of mantissas in [1, 10), e.g. [1, 2, 5]
    analyse        noise: mad_highpass ; sharpness: laplacian_var ; stripe: row_fft
    report         (no keys; may be omitted)
    Absent sections or keys take the defaults in DEFAULTS (the values of the specification).
Inputs
    path of the YAML file
Outputs
    load_config(path) -> Config;  ConfigError on any problem
Parameters
    DEFAULTS below
Requires: pyyaml.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import copy
import fnmatch
import os
import re
from pathlib import Path

import yaml


class ConfigError(ValueError):
    """The configuration file is missing, malformed, or holds a refused value."""


DEFAULTS: dict[str, dict] = {
    "catalog": {"hash": "sha256", "sidecar_encodings": ["utf-16", "utf-8", "cp1252"],
                "on_calibration_mismatch": "refuse", "on_calibration_mismatch_of": {}, "calibration_tolerance": 0.005},
    "databar": {"method": "auto"},
    "convert": {"compression": "zlib", "write_original_metadata": True},
    "render": {"max_px": 2048, "scale_bar_fraction": [0.10, 0.25], "series": [1, 2, 5]},
    "analyse": {"noise": "mad_highpass", "sharpness": "laplacian_var", "stripe": "row_fft"},
    "report": {},
}
TOP_KEYS = {"sources", "work_dir", "exclude_globs", *DEFAULTS}
_PLACEHOLDER = re.compile(r"^<.*>$", re.S)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _choice(*allowed):
    return (lambda v: v in allowed, f"one of {list(allowed)}")


# section -> key -> (check, wording)
CHECKS = {
    "catalog": {
        "hash": _choice("sha256"),
        "sidecar_encodings": (lambda v: isinstance(v, list) and len(v) > 0
                              and all(x in ("utf-16", "utf-8", "cp1252") for x in v),
                              "a non-empty list drawn from [utf-16, utf-8, cp1252]"),
        "on_calibration_mismatch": _choice("refuse", "field_width", "pixel_size"),
        "on_calibration_mismatch_of": (lambda v: isinstance(v, dict) and all(isinstance(k, str) and k and x in (
                                           "refuse", "field_width", "pixel_size") for k, x in v.items()),
                                       "a mapping {path of a file or pattern: refuse | field_width | pixel_size}"),
        "calibration_tolerance": (lambda v: _is_num(v) and 0 < v <= 0.1,         # up to 1.4.0 below 1: 0.5 let a factor of 2 pass
                                  "a number between 0 and 0.1 (a fraction: 0.005 = 0.5 %)"),
    },
    "databar": {"method": _choice("auto", "none")},
    "convert": {"compression": _choice("zlib", "none"),
                "write_original_metadata": (lambda v: isinstance(v, bool), "true or false")},
    "render": {
        "max_px": (lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 64, "a whole number >= 64"),
        "scale_bar_fraction": (lambda v: isinstance(v, list) and len(v) == 2 and all(_is_num(x) for x in v)
                               and 0 < v[0] < v[1] < 1, "[min, max] with 0 < min < max < 1"),
        "series": (lambda v: isinstance(v, list) and len(v) > 0 and all(_is_num(x) and 1 <= x < 10 for x in v),
                   "a non-empty list of numbers in [1, 10)"),
    },
    "analyse": {"noise": _choice("mad_highpass"), "sharpness": _choice("laplacian_var"),
                "stripe": _choice("row_fft")},
    "report": {},
}


def find_placeholders(obj, path: str = "") -> list[str]:
    """Dotted paths of every string value, or name in a mapping, that is a template placeholder such as "<data-root>"."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and _PLACEHOLDER.match(k.strip()):      # the name of a file in a mapping (since 1.5)
                out.append(f"{path}.{k}" if path else k)
            out += find_placeholders(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += find_placeholders(v, f"{path}[{i}]")
    elif isinstance(obj, str) and _PLACEHOLDER.match(obj.strip()):
        out.append(path)
    return out


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


class Config:
    """Validated SEmProc configuration (see module header)."""

    def __init__(self, data, source: str | os.PathLike | None = None):
        self.source = Path(source) if source else None
        where = f"configuration {self.source}" if self.source else "configuration"
        if not isinstance(data, dict):
            raise ConfigError(f"{where}: the file must hold a YAML mapping at the top level")
        unknown = sorted(set(map(str, data)) - TOP_KEYS)
        if unknown:
            raise ConfigError(f"{where}: unknown top-level key(s) {unknown}; allowed: {sorted(TOP_KEYS)}")
        ph = find_placeholders(data)
        if ph:
            raise ConfigError(f"{where}: template placeholder(s) still present at {ph}; replace them with real values")
        for key in ("sources", "work_dir"):
            if key not in data:
                raise ConfigError(f"{where}: missing required key '{key}'")
        src = data["sources"]
        if not (isinstance(src, list) and src and all(isinstance(s, str) and s for s in src)):
            raise ConfigError(f"{where}: 'sources' must be a non-empty list of folder paths")
        if not (isinstance(data["work_dir"], str) and data["work_dir"]):
            raise ConfigError(f"{where}: 'work_dir' must be a folder path")
        excl = data.get("exclude_globs", []) or []
        if not (isinstance(excl, list) and all(isinstance(s, str) and s for s in excl)):
            raise ConfigError(f"{where}: 'exclude_globs' must be a list of glob patterns")
        self.sections: dict[str, dict] = copy.deepcopy(DEFAULTS)
        for name in DEFAULTS:
            if name not in data or data[name] is None:
                continue
            sec = data[name]
            if not isinstance(sec, dict):
                raise ConfigError(f"{where}: section '{name}' must be a mapping")
            extra = sorted(set(map(str, sec)) - set(CHECKS[name]))
            if extra:
                raise ConfigError(f"{where}: section '{name}' has unknown key(s) {extra}; "
                                  f"allowed: {sorted(CHECKS[name])}")
            for key, value in sec.items():
                check, wording = CHECKS[name][key]
                if not check(value):
                    raise ConfigError(f"{where}: '{name}.{key}' must be {wording}, got {value!r}")
                self.sections[name][key] = value
        self.sources = [Path(s) for s in src]
        self.work_dir = Path(data["work_dir"])
        self.exclude_globs = list(excl)
        work = self.work_dir.resolve()
        if _inside(work, REPO_ROOT):
            raise ConfigError(f"{where}: 'work_dir' ({self.work_dir}) is inside the code repository "
                              f"({REPO_ROOT}); choose a folder outside it")
        for s in self.sources:
            if not s.is_dir():
                raise ConfigError(f"{where}: source folder not found: {s}")
            rs = s.resolve()
            if _inside(work, rs) or _inside(rs, work):
                raise ConfigError(f"{where}: 'work_dir' ({self.work_dir}) and source {s} overlap; "
                                  "outputs must not be written into a source folder")
        self.data = data

    def get(self, section: str, key: str):
        """Value of a key of a section (configuration value, or the default)."""
        return self.sections[section][key]

    def mismatch_policy(self, relpath: str) -> tuple[str, str | None]:
        """(what to do with a contradicted pixel size of this file, the pattern that says so). The first pattern of
        catalog.on_calibration_mismatch_of that fits the source-relative path counts, else catalog.on_calibration_mismatch."""
        for pattern, value in self.get("catalog", "on_calibration_mismatch_of").items():
            if relpath == pattern or fnmatch.fnmatchcase(relpath, pattern):       # a name with [ ] is no pattern of itself
                return value, pattern
        return self.get("catalog", "on_calibration_mismatch"), None

    def out_dir(self, step: str) -> Path:
        """Create and return <work_dir>/<step>, the only folder a step writes into."""
        out = self.work_dir / step
        out.mkdir(parents=True, exist_ok=True)
        return out

    def step_dir(self, step: str) -> Path:
        """<work_dir>/<step> without creating it (to read another step's tables)."""
        return self.work_dir / step


def load_config(path: str | os.PathLike) -> Config:
    """Read and validate a YAML configuration file; ConfigError names the problem."""
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"configuration file not found: {p}")
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as err:
        raise ConfigError(f"configuration {p} is not valid YAML: {err}") from err
    if data is None:
        raise ConfigError(f"configuration {p} is empty")
    return Config(data, source=p)
