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
      template (checked per step by Config.check_step before anything runs);
    * the tag of the session, a part of file names, does not stand for another session yet
      (Config.check_tag, since 1.4.1): the file session_tags.csv in the folder of a step names the
      session of each tag, so that two sessions never replace each other's tables.
    Paths are used as written; a relative path is relative to the current working directory.

Not a command-line script; import it:  from emproc.vem.config import load_config
Requires: pyyaml.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import csv
import hashlib
import io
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
    "roots": (lambda v: isinstance(v, list) and v != [] and all(isinstance(x, str) and x.strip() for x in v),
              "a list with at least one folder"),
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
    "inventory": {"required": {"roots": "roots"}, "optional": {}, "session": False},
    "mrc": {"required": {}, "optional": {"inventory_csv": "str", "crosscheck": "bool"}, "session": False},
    "truez": {"required": {"mrc": "str", "interpolation_xml": "str"},
              "optional": {"inventory_csv": "str", "margin_px": "int", "regime_step": "num"}, "session": False},
    "session_index": {"required": {}, "optional": {}, "session": True},
    "session_read": {"required": {},
                     "optional": {"label_controls": "int", "export_titles": "strlist", "macro_file": "str",
                                  "controls": "controls"},
                     "session": True},
    "export_compare": {"required": {"export_dir": "str"}, "optional": {"tag": "str"}, "session": True},
    "morpho": {"required": {"class_roi_titles": "strlist", "object_roi_prefixes": "strlist", "max_objects": "int"},
               "optional": {"multiroi_title": "str", "compare_session": "str", "compare_roi_to_label": "strmap"}, "session": True},
    "traced": {"required": {"object_roi_prefixes": "strlist", "rim_yes": "num", "rim_uncertain": "num",
                            "sparse_below": "num", "filled_from": "num", "round_multiple": "int"},
               "optional": {}, "session": True},
    "versions": {"required": {"roots": "roots", "name_contains": "str"},
                 "optional": {"backup_marker": "str", "damaged_marker": "str"}, "session": False},
    "mesh": {"required": {"multiroi_title": "str", "label_name": "str", "stl": "str"}, "optional": {},
             "session": True},
}

# <work_dir>/<step>/session_tags.csv: which session each tag stands for. No folder names: the path is kept as its SHA-256 only.
TAG_FILE = "session_tags.csv"
TAG_COLUMNS = ["tag", "source_session", "given_by", "bytes", "ends_sha256", "path_sha256"]
# A table of the configured session has such a word at the end of its name, where another session has its tag.
RESERVED_TAGS = ("summary", "comparison", "detector_validation")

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


def session_identity(path: str | os.PathLike) -> dict | None:
    """What tells one session file from another without reading it whole: its size, the SHA-256 of its first and last
    1 MiB, and the SHA-256 of its full path. None when the file cannot be read (the step then says so)."""
    try:
        size, ends = os.path.getsize(path), hashlib.sha256()
        with open(path, "rb") as fh:
            ends.update(fh.read(1 << 20))
            fh.seek(max(size - (1 << 20), 0))
            ends.update(fh.read(1 << 20))
        full = os.path.normcase(str(Path(path).resolve()))
    except OSError:
        return None
    return dict(bytes=str(size), ends_sha256=ends.hexdigest(), path_sha256=hashlib.sha256(full.encode("utf-8", "replace")).hexdigest())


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
        if tag is not None:
            self._check_file_name(tag, "--tag")
        self._validate_layout()

    def _check_file_name(self, tag: str, given_as: str) -> None:
        """A tag is a part of file names (since 1.4.1 of every table of a session): said before anything is computed."""
        if not tag.strip() or tag != tag.strip() or re.search(r'[\\/:*?"<>|\x00-\x1f]', tag):
            raise ConfigError(f"{given_as} {tag!r} cannot be a part of a file name: use letters, digits, '-', '_', '.' and spaces "
                              "between them")
        if len(tag.encode("utf-8")) > 100:                  # a file name holds 255 bytes, and the tables have names of their own
            raise ConfigError(f"{given_as} is longer than 100 characters: choose a shorter one, because it is a part of file names")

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
            values = value if isinstance(value, list) else [*value, *value.values()] if isinstance(value, dict) else [value]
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
        for name in (step, "session") if keys["session"] and self._session_override is None else (step,):
            if "tag" in self.data[name]:                     # the steps wrote their tables only after all the work up to 1.4.0
                self._check_file_name(self.data[name]["tag"], f"{self._where}: '{name}.tag'")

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
        """Create and return <work_dir>/<step>, the only folder a step writes into. For a step that reads the session, the
        folder then says which session the tag in the names of its tables stands for (session_tags.csv, since 1.4.1)."""
        out = self.work_dir / step
        out.mkdir(parents=True, exist_ok=True)
        if STEP_KEYS.get(step, {}).get("session"):
            self._note_tag(out)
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

    def _tag_rows(self, step: str) -> list[dict]:
        """The rows of <work_dir>/<step>/session_tags.csv ([] when there is none)."""
        path = self.work_dir / step / TAG_FILE
        if not path.is_file():
            return []
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            return [r for r in csv.DictReader(fh) if r.get("tag")]

    def check_tag(self, steps) -> None:
        """ConfigError, before anything is computed, when the tag of the session stands for another session in the folder of one
        of the steps, whose tables this run would replace, or gives a table the name of another one (since 1.4.1).

        A session is the same one when its path, or its size with its first and last 1 MiB, is the same: it can be saved
        again, or moved. Only a new session.path in the configuration replaces the tables of the session named there before."""
        tag, low = self.session_tag, re.sub(r"[^a-z0-9]+", "_", self.session_tag.casefold())
        if self.table_suffix and any(low == w or low.startswith(w + "_") for w in RESERVED_TAGS):
            raise ConfigError(f"the tag {tag!r} would give a table the name of another table: choose another one with --tag "
                              f"(not beginning with {', '.join(RESERVED_TAGS)})")
        me = session_identity(self.session_path)
        for step in steps if me else ():
            for r in self._tag_rows(step):
                same_tag = r["tag"].casefold() == tag.casefold()    # Windows and macOS: "Monday" and "monday" are one file name
                if r.get("path_sha256") == me["path_sha256"] or (r.get("bytes"), r.get("ends_sha256")) == (me["bytes"], me["ends_sha256"]):
                    continue
                # the tables of session-read alone have the tag in their names also without --session and --tag
                if not self.table_suffix and r.get("given_by") == "configuration" and (same_tag or step != "session_read"):
                    print(f"NOTE: session.path names another session than in the last run ({r.get('source_session')}): in {step}/ the "
                          "tables of this one replace those of that one")
                    continue
                if not same_tag:
                    continue
                raise ConfigError(f"the tag {tag!r} stands for another session in {self.work_dir / step} ({r.get('source_session')}, see "
                                  f"{TAG_FILE} there), whose tables would be replaced: give the session {Path(self.session_path).name} a tag "
                                  "of its own with --tag. If both are the same session (moved and saved again), delete the row of "
                                  "the tag in that file")

    def tables_of_earlier_saves(self) -> list[str]:
        """The steps whose tables, under the tag of this session, were made from the same file before it was saved again (since 1.5). Their rows and
        those of a step that ran now describe two states of the segmentation."""
        me, by, found = session_identity(self.session_path), "command line" if self.table_suffix else "configuration", []
        for step in [s for s, k in STEP_KEYS.items() if k["session"]] if me else ():
            for r in self._tag_rows(step):
                if (r["tag"].casefold(), r.get("given_by"), r.get("path_sha256")) == (self.session_tag.casefold(), by, me["path_sha256"]) and (
                        r.get("bytes"), r.get("ends_sha256")) != (me["bytes"], me["ends_sha256"]):
                    found.append(step)
        return found

    def _note_tag(self, folder: Path) -> None:
        """Write in <folder>/session_tags.csv which session the tag stands for."""
        me = session_identity(self.session_path)
        if me is None:                                      # the step says why the session cannot be read
            return
        replaced = not self.table_suffix and folder.name != "session_read"          # the tables have no tag in their names
        by = "command line" if self.table_suffix else "configuration"       # a tag can have a row of each: they stand for other tables
        rows = [r for r in self._tag_rows(folder.name) if (r["tag"].casefold(), r.get("given_by")) != (self.session_tag.casefold(), by)
                and not (replaced and r.get("given_by") == "configuration")]
        rows.append(dict(tag=self.session_tag, source_session=Path(self.session_path).name, given_by=by, **me))
        text = io.StringIO()
        out = csv.DictWriter(text, TAG_COLUMNS, extrasaction="ignore", lineterminator="\n")
        out.writeheader()
        out.writerows(sorted(rows, key=lambda r: r["tag"]))
        (folder / TAG_FILE).write_text(text.getvalue(), encoding="utf-8", newline="")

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
