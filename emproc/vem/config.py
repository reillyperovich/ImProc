# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.config -- load and validate the YAML configuration of the vEmProc command line (python -m emproc.vem).

Purpose
    Every data-specific name (folders, session files, object titles, class names, thresholds)
    lives in ONE YAML file; the code holds none. This module reads that file, checks it and
    hands the steps a Config object with typed accessors and clear error messages.

Structure of the configuration (template with a comment for every key:
config/emproc/vem/pipeline.example.yaml)
    work_dir          folder that receives every output, one sub-folder per step. It must be
                      outside the repository so that no data or result can be committed.
    session           path (and optional tag) of the Dragonfly session used by the session steps
    <step section>    one mapping per step, named like the step module (inventory, mrc, truez,
                      session_index, session_read, export_compare, morpho, traced, versions,
                      mesh). A step whose section is absent is skipped by the command line.
                      A section may be empty (written as `mrc: {}`) when the step needs no key.

Checks made here
    * the file is a YAML mapping and holds only known top-level sections (a misspelt section
      would otherwise make its step skip silently);
    * work_dir is outside the repository and not inside (or equal to) a folder of
      inventory.roots or versions.roots (outputs are never written into a source folder);
    * every section holds only known keys;
    * required keys are present, have the right type and are not still a "<placeholder>" of the
      template (checked per step by Config.check_step before anything runs).
    Paths are used as written; a relative path is relative to the current working directory.

Not a command-line script; import it:  from emproc.vem.config import load_config
Requires: pyyaml.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml


class ConfigError(ValueError):
    """The configuration file is missing, malformed, or lacks a key a step needs."""


# Values of session_read.controls: `enforce` (default since 1.2.0) ends the step with exit code 1 when a
# layout control fails; `report` writes the control and keeps the exit code, as 1.1.0 did.
CONTROL_MODES = ("enforce", "report")

# Type names used in the key tables below -> (python check, wording for the error message).
_TYPES = {
    "str": (lambda v: isinstance(v, str) and v != "", "a non-empty text value"),
    "int": (lambda v: isinstance(v, int) and not isinstance(v, bool), "a whole number"),
    "num": (lambda v: isinstance(v, (int, float)) and not isinstance(v, bool), "a number"),
    "strlist": (lambda v: isinstance(v, list) and all(isinstance(x, str) and x != "" for x in v),
                "a list of text values"),
    "strmap": (lambda v: isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()),
               "a mapping of text to text"),
    "bool": (lambda v: isinstance(v, bool), "true or false"),
    "controls": (lambda v: v in CONTROL_MODES, "one of: " + ", ".join(CONTROL_MODES)),
}

# Keys of the shared `session` section.
SESSION_KEYS = {"required": {"path": "str"}, "optional": {"tag": "str"}}

# Keys of every step section: name -> type. `session` says whether the step also needs the
# shared `session` section. The meaning of each key is documented in the step module and in
# the configuration template.
STEP_KEYS: dict[str, dict] = {
    "inventory": {"required": {"roots": "strlist"}, "optional": {}, "session": False},
    "mrc": {"required": {}, "optional": {"inventory_csv": "str", "crosscheck": "bool"}, "session": False},
    "truez": {"required": {"mrc": "str", "interpolation_xml": "str"},
              "optional": {"inventory_csv": "str", "margin_px": "int", "regime_step": "num"}, "session": False},
    "session_index": {"required": {}, "optional": {}, "session": True},
    "session_read": {"required": {},
                     "optional": {"label_controls": "int", "export_titles": "strlist", "macro_file": "str",
                                  "controls": "controls"},
                     "session": True},
    "export_compare": {"required": {"export_dir": "str"}, "optional": {"tag": "str"}, "session": True},
    "morpho": {"required": {"multiroi_title": "str", "class_roi_titles": "strlist",
                            "object_roi_prefixes": "strlist", "max_objects": "int"},
               "optional": {"compare_session": "str", "compare_roi_to_label": "strmap"}, "session": True},
    "traced": {"required": {"object_roi_prefixes": "strlist", "rim_yes": "num", "rim_uncertain": "num",
                            "sparse_below": "num", "filled_from": "num", "round_multiple": "int"},
               "optional": {}, "session": True},
    "versions": {"required": {"roots": "strlist", "name_contains": "str"},
                 "optional": {"backup_marker": "str", "damaged_marker": "str"}, "session": False},
    "mesh": {"required": {"multiroi_title": "str", "label_name": "str", "stl": "str"}, "optional": {},
             "session": True},
}

_PLACEHOLDER = re.compile(r"^<.*>$", re.S)


def is_placeholder(value) -> bool:
    """True for a template value such as "<path to a Dragonfly .ORSSession>"."""
    return isinstance(value, str) and bool(_PLACEHOLDER.match(value.strip()))


def tag_from_path(path: str | os.PathLike) -> str:
    """Short, file-system safe tag derived from a session file name (used in output names).

    Characters other than letters and digits become "_"; a stem longer than 48 characters is
    shortened to its first 22 and last 24 characters joined by "__".
    """
    stem = re.sub(r"[^A-Za-z0-9]+", "_", Path(path).stem).strip("_")
    return stem if len(stem) <= 48 else stem[:22] + "__" + stem[-24:]


class Config:
    """Validated configuration with accessors used by the steps.

    data        the parsed YAML mapping
    source      path of the YAML file (None when built from a dict, e.g. in tests)
    The session path and tag can be overridden from the command line (--session / --tag).
    """

    def __init__(self, data: dict, source: str | os.PathLike | None = None,
                 session: str | None = None, tag: str | None = None):
        self.source = Path(source) if source else None
        self._where = f"configuration {self.source}" if self.source else "configuration"
        if not isinstance(data, dict):
            raise ConfigError(f"{self._where}: the file must hold a YAML mapping (key: value pairs) at the top level")
        self.data = data
        self._session_override, self._tag_override = session, tag
        # --tag is a part of file names (since 1.4.1 of every table of a session): said before anything is computed.
        if tag is not None and (not tag.strip() or tag != tag.strip() or re.search(r'[\\/:*?"<>|\x00-\x1f]', tag)):
            raise ConfigError(f"--tag {tag!r} cannot be a part of a file name: use letters, digits, '-', '_', '.' and spaces "
                              "between them")
        self._validate_layout()

    # ------------------------------------------------------------------ validation
    def _validate_layout(self) -> None:
        """Checks made at load time: known sections and keys, work_dir present and outside the repository."""
        known = {"work_dir", "session", *STEP_KEYS}
        unknown = sorted(set(self.data) - known)
        if unknown:
            raise ConfigError(f"{self._where}: unknown top-level key(s) {unknown}; allowed: {sorted(known)}")
        if "work_dir" not in self.data:
            raise ConfigError(f"{self._where}: missing key 'work_dir' (the folder that receives every output)")
        work = self.data["work_dir"]
        if not _TYPES["str"][0](work) or is_placeholder(work):
            raise ConfigError(f"{self._where}: 'work_dir' must be a folder path, got {work!r}")
        # Outputs must not land inside the repository that holds this package.
        repo = Path(__file__).resolve().parents[2]
        resolved = Path(work).resolve()
        if resolved == repo or repo in resolved.parents:
            raise ConfigError(f"{self._where}: 'work_dir' ({work}) is inside the code repository; "
                              "choose a folder outside it so that no data or result can be committed")
        # Outputs must not land inside a folder that a step reads as a source (inventory.roots, versions.roots).
        for name in ("inventory", "versions"):
            sec = self.data.get(name)
            roots = sec.get("roots") if isinstance(sec, dict) else None
            for root in roots if isinstance(roots, list) else []:
                if not (isinstance(root, str) and root.strip()) or is_placeholder(root):
                    continue
                rr = Path(root).resolve()
                if resolved == rr or rr in resolved.parents:
                    raise ConfigError(f"{self._where}: 'work_dir' ({work}) is inside the source folder {root} "
                                      f"('{name}.roots'); outputs must not be written into a source folder")
                for step in STEP_KEYS:                    # a source folder <work_dir>/mrc is the folder of the step mrc too
                    if step in self.data and ((resolved / step).resolve() == rr or rr in (resolved / step).resolve().parents):
                        raise ConfigError(f"{self._where}: the step '{step}' would write into the source folder {root} "
                                          f"('{name}.roots'), because 'work_dir' ({work}) receives one folder per step; "
                                          "choose another work_dir")
        for name, keys in [("session", SESSION_KEYS), *STEP_KEYS.items()]:
            if name not in self.data:
                continue
            section = self.data[name]
            if section is None:                      # `name:` with nothing after it
                section = self.data[name] = {}
            if not isinstance(section, dict):
                raise ConfigError(f"{self._where}: section '{name}' must be a mapping, got {type(section).__name__}")
            allowed = {**keys["required"], **keys["optional"]}
            extra = sorted(set(section) - set(allowed))
            if extra:
                raise ConfigError(f"{self._where}: section '{name}' has unknown key(s) {extra}; "
                                  f"allowed: {sorted(allowed)}")

    def _check_keys(self, name: str, keys: dict) -> None:
        """Required keys present; every given key of the right type and not a template placeholder."""
        section = self.data[name]
        for key, kind in keys["required"].items():
            if key not in section:
                raise ConfigError(f"{self._where}: section '{name}' is missing the required key '{key}' "
                                  f"({_TYPES[kind][1]})")
        for key, kind in {**keys["required"], **keys["optional"]}.items():
            if key not in section:
                continue
            value = section[key]
            values = value if isinstance(value, list) else list(value.values()) if isinstance(value, dict) else [value]
            if any(is_placeholder(v) for v in values):
                raise ConfigError(f"{self._where}: '{name}.{key}' still holds a template placeholder ({value!r}); "
                                  "replace it with a real value or delete the key / section")
            if not _TYPES[kind][0](value):
                raise ConfigError(f"{self._where}: '{name}.{key}' must be {_TYPES[kind][1]}, got {value!r}")

    def check_step(self, step: str) -> None:
        """Raise ConfigError if the section of `step` (or the shared session section it needs) is incomplete."""
        keys = STEP_KEYS[step]
        self._check_keys(step, keys)
        if keys["session"]:
            if self._session_override is None:
                if "session" not in self.data:
                    raise ConfigError(f"{self._where}: step '{step}' needs the section 'session' with the key "
                                      "'path' (or pass --session on the command line)")
                self._check_keys("session", SESSION_KEYS)
            elif "session" in self.data:
                self._check_keys("session", {"required": {}, "optional": {**SESSION_KEYS["required"],
                                                                         **SESSION_KEYS["optional"]}})

    # ------------------------------------------------------------------ accessors
    def has(self, section: str) -> bool:
        """True if the configuration holds the section (even an empty one)."""
        return section in self.data

    def section(self, name: str) -> dict:
        """The mapping of one section; ConfigError if it is absent."""
        if name not in self.data:
            raise ConfigError(f"{self._where}: missing section '{name}'")
        return self.data[name]

    def get(self, section: str, key: str, default=None):
        """Value of an optional key, or `default`."""
        return self.section(section).get(key, default)

    def require(self, section: str, key: str):
        """Value of a required key; ConfigError with the section and key name if it is absent."""
        sec = self.section(section)
        if key not in sec:
            raise ConfigError(f"{self._where}: section '{section}' is missing the required key '{key}'")
        return sec[key]

    @property
    def work_dir(self) -> Path:
        """The folder that receives every output."""
        return Path(self.data["work_dir"])

    def out_dir(self, step: str) -> Path:
        """Create and return <work_dir>/<step>, the only folder a step writes into."""
        out = self.work_dir / step
        out.mkdir(parents=True, exist_ok=True)
        return out

    @property
    def session_path(self) -> str:
        """Session file: the --session override if given, otherwise session.path."""
        if self._session_override is not None:
            return self._session_override
        return self.require("session", "path")

    @property
    def session_tag(self) -> str:
        """Tag used in output file names: --tag, else session.tag (only when the session comes
        from the configuration), else a tag derived from the session file name."""
        if self._tag_override is not None:
            return self._tag_override
        if self._session_override is None and self.data.get("session", {}).get("tag"):
            return self.data["session"]["tag"]
        return tag_from_path(self.session_path)

    @property
    def table_suffix(self) -> str:
        """What the tables of session-index, export-compare, morpho, traced and mesh have at the end of their names: "_<tag>" when the session or the tag
        comes from the command line, so that one configuration used on several sessions keeps the tables of each (since 1.4.1;
        before, the second session replaced those of the first); "" for the session of the configuration."""
        return "" if self._session_override is None and self._tag_override is None else f"_{self.session_tag}"

    @property
    def session_columns(self) -> dict:
        """The columns that say which session a table describes (since 1.4.1): tag and source_session (the file name)."""
        return {"tag": self.session_tag, "source_session": Path(self.session_path).name}


def load_config(path: str | os.PathLike, session: str | None = None, tag: str | None = None) -> Config:
    """Read a YAML configuration file and return a validated Config.

    `session` / `tag` are the optional command-line overrides of session.path / session.tag.
    Raises ConfigError with the file name and the offending key for every problem found.
    """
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
    return Config(data, source=p, session=session, tag=tag)
