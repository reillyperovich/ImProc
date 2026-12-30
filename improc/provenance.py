# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.provenance -- the disclosed provenance record of ImProc outputs.

What this module does
    Every ImProc run writes two things, both documented in docs/PROVENANCE.md:

    1. improc_manifest.json (PRIMARY): written once per command-line run in each output folder. It
       lists every file the run created or changed there (relative path, size, SHA-256, class) together
       with the provenance RECORD and the RUN block. It covers every format, CSV and JSON included.
         record  (schema "improc-provenance/2") tool, version, arm, step, author, ORCID, citation,
                 repository, licence, then conversion_id (conversions) and, by default, the four run
                 keys below: the record embedded in the files of this run.
         run     run_id (random per run), install_id (random per installation), created_utc (start
                 time of the run), config_sha256 (SHA-256 of the configuration file): what differs
                 between runs; and identical_bytes (whether the run was made with --identical-bytes).
         class   "data" (must match the manifest; the same bytes in two runs of one version on the
                 same source with the same settings when both runs ask for identical bytes) or
                 "run-record" (expected to differ between runs; see RUN_RECORD_PATTERNS).
    2. The record inside image and document files (SECONDARY, "embedding"), in METADATA only:
           PNG      one iTXt chunk, keyword "improc-provenance", inserted before IEND; every other
                    chunk (IHDR, IDAT, ...) is copied byte for byte, nothing is re-encoded;
           OME-TIFF one OME MapAnnotation (Namespace "improc-provenance/2") added to the OME-XML in
                    ImageDescription, linked from the Image by an AnnotationRef;
           PDF      document information key /ImProcProvenance and an XMP packet, appended as a PDF
                    incremental update (the original bytes stay unchanged at the start of the file).
       By default the embedded record carries the run keys (run_id, install_id, created_utc,
       config_sha256), as in 1.1.0, so every file names the run that wrote it. With the switch
       IDENTICAL BYTES (option --identical-bytes, which every command line of the toolkit takes, or
       IMPROC_IDENTICAL_BYTES=1) the run keys are left out of the embedded record and kept in the
       manifest only, and two runs of one version on the same source with the same settings write the
       same bytes (docs/PROVENANCE.md, "Two runs, the same bytes"). A conversion adds `conversion_id`,
       derived from the SHA-256 of the source, the series and the version, in both modes. The manifest
       links a file to its run through the file's SHA-256 in both modes.

Guarantees (tested in tests/improc/)
    * Pixel data and table values are never altered: not one byte of an image array, not one number
      of a table. Embedding touches metadata containers only; a format that cannot carry the record
      safely is skipped and the skip is logged (logger "improc.provenance") and listed in the manifest.
    * install_id is a random UUID4 created on first use and stored in the per-user configuration
      folder. It is NEVER derived from host name, user name, MAC address, machine id, file paths or
      any hardware identifier. `python -m improc provenance --reset` replaces it.
    * No network access of any kind. This module imports nothing that opens a connection.
    * The manifest holds paths RELATIVE to its own folder only; no absolute path (which could carry
      a user name) is written.
    * A manifest that cannot be written is reported to the caller (write_run_manifests(...).failed);
      the command lines end such a run with exit code 1 (since 1.2.0).
    * A run that is stopped (Ctrl+C, a power cut) has noted each file that it had finished, with its SHA-256
      (note_finished); the next run writes the manifest of the stopped one from these notes (list_stopped_runs).

Checking a delivered folder
    `python -m improc verify <manifest or folder>` (improc.cli) re-hashes every listed file:
    exit code 0 every data file matches, 1 a file differs or is missing, 2 wrong command line or no
    readable manifest. check_manifest() and verify_manifest() are the functions behind it.

Switches (environment variables)
    IMPROC_IDENTICAL_BYTES
                        "1": identical bytes (the embedded record holds no run keys); "0" or unset: the
                        record carries the run keys (default). Any other value is refused (ValueError; the
                        command lines end with exit code 2). The option --identical-bytes sets it to "1"
                        for the run, so worker processes started during the run inherit it.
    IMPROC_CONFIG_DIR   folder holding the install_id file (overrides the per-user default; tests).
    IMPROC_EMBED        "0", "false", "no" or "off" disables embedding (default on). The manifest
                        is not affected by this switch. Also: set_embedding(False) or `with embedding_disabled():`.
    IMPROC_RUN_ID, IMPROC_RUN_CREATED_UTC, IMPROC_RUN_CONFIG_SHA256, IMPROC_RUN_NOTES
                        set by start_run() and snapshot_roots() so that worker processes started during a run
                        carry the same run_id and note what they finish in the same folders; a new command-line
                        run always issues a new run_id.
    SOURCE_DATE_EPOCH   honoured by the PDF writers (pdf_metadata()); unset, no creation date is written.

Documentation: docs/PROVENANCE.md
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import fnmatch
import hashlib
import json
import logging
import os
import re
import struct
import sys
import threading
import time
import uuid
import zlib
from collections import Counter
from pathlib import Path

from improc import __version__

log = logging.getLogger("improc.provenance")

# ---------------------------------------------------------------------------------------------
# constants of the published format (keep stable)
# ---------------------------------------------------------------------------------------------
SCHEMA = "improc-provenance/2"
SCHEMAS_READ = ("improc-provenance/1", SCHEMA)   # read_*() also find the record of files written before 1.2.0
MANIFEST_SCHEMA = "improc-manifest/2"
MANIFEST_NAME = "improc_manifest.json"
TOOL = "ImProc"
AUTHOR = "Reilly J. Perovich"
ORCID = "0009-0002-2767-9060"
REPOSITORY = "https://github.com/reillyperovich/ImProc"
LICENSE = "Apache-2.0"
DOI = "10.5281/zenodo.24947971"               # of all versions; the citation of CITATION.cff, README.md and NOTICE
CITATION = (f"Perovich, R. J. (2026). ImProc: checked, repeatable processing of light- and "
            f"electron-microscopy image data (Version {__version__}) [Computer software]. Zenodo. "
            f"https://doi.org/{DOI}")
# The embedded record (schema improc-provenance/2, the schema of 1.2.0): RECORD_KEYS, the same in every run of
# one version; then conversion_id for a conversion; then, unless the run asked for identical bytes, RUN_KEYS, which
# differ between runs (always in the manifest's run block). Readers read improc-provenance/1 (1.0 and 1.1, run
# keys in another order) and /2 with or without the run keys.
RECORD_KEYS = ("tool", "version", "arm", "step", "author", "orcid", "citation", "repository", "license", "schema")
OPTIONAL_RECORD_KEYS = ("conversion_id",)        # added after RECORD_KEYS when given (conversions)
RUN_KEYS = ("run_id", "install_id", "created_utc", "config_sha256")
# namespace of the name-based (version 5) UUIDs of conversions: fixed, derived from the repository address
CONVERSION_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, REPOSITORY + "/conversion")

# Output classes (docs/PROVENANCE.md, "Two classes of output"). A file is "data" unless its path relative to
# the manifest's folder matches one of these patterns (fnmatch, "/" separators, matched against the whole
# relative path and against the file name). Each pattern says why the file differs between runs.
DATA, RUN_RECORD = "data", "run-record"
RUN_RECORD_PATTERNS = {
    "run.log": "the run log: clock times; appended by every later command in the same folder",
    "*.log": "a log: clock times and durations",
    # these by their whole names: an image or a session can be called "phase_log_2", and its tables are data (known issue 140)
    "conversion_log.csv": "lmproc report: run times per item, and paths of the run",
    "render_log.csv": "lmproc.qc review-sheets: run times per item",
    "render_log_round2.csv": "lmproc.qc review-sheets: run times per item",
    "avg_build_log.csv": "lmproc.qc avg-build: run times per item",
    "_log.csv": "lmproc.qc avg-thumbnails: run times per item",
    "intensity_metrics_log.csv": "lmproc.qc intensity-metrics: run times per item",
    "retrieval_log.csv": "lmproc.qc references: how each document was obtained",
    "*.conversion.json": "lmproc convert: conversion time, run times and the paths of source and output",
    "*.verify.json": "lmproc verify: the start time of the step, run times and the paths of the files checked",
    "run_config.used.yaml": "lmproc: the configuration and the command line of the run; differs when a setting "
                            "differs (for example the thread count)",
    "source_hashes.csv": "lmproc: one row is appended per source file and run",
    "run_info.json": "SEmProc report: the time the report was written and the command line",
    "_cache/*.json": "lmproc.qc intensity-metrics: the resumable per-item cache; holds the run time of the item",
    "*/_cache/*.json": "lmproc.qc intensity-metrics (cache below the QC folder): as _cache/*.json",
}
# The run records that a later command changes without a new entry in a manifest: only these are "expected to differ" from their
# own manifest. Every other run record is listed again by the run that writes it again, so one that is not as listed was damaged
# or edited (up to 1.4.0 an emptied <base>.conversion.json, the only record of the checks of an image, was "expected": known
# issue 189).
RUN_RECORDS_REWRITTEN = ("*.log", "source_hashes.csv", "run_config.used.yaml")

PNG_KEYWORD = "improc-provenance"          # PNG iTXt keyword (1-79 Latin-1 characters)
PDF_INFO_KEY = "/ImProcProvenance"         # PDF document information key
OME_ANNOTATION_ID = "Annotation:ImProcProvenance"
XMP_NS = "https://github.com/reillyperovich/ImProc/ns/provenance/1/"

INSTALL_FILE = "install_id"
ENV_CONFIG_DIR = "IMPROC_CONFIG_DIR"
ENV_EMBED = "IMPROC_EMBED"
ENV_IDENTICAL_BYTES = "IMPROC_IDENTICAL_BYTES"   # "1": identical bytes; "0" / unset: run keys in the record
IDENTICAL_BYTES_OPTION = "--identical-bytes"
IDENTICAL_BYTES_HELP = ("leave the run id, install id, start time and configuration hash out of the record embedded "
                        "in PNG, OME-TIFF and PDF outputs (they stay in improc_manifest.json), so that two runs on the "
                        "same source with the same settings write the same bytes; same as IMPROC_IDENTICAL_BYTES=1")
IDENTICAL_BYTES_NO_EFFECT_HELP = ("accepted as on every ImProc command line (same as IMPROC_IDENTICAL_BYTES=1); this "
                                  "command embeds no record in any file, so the switch changes nothing here")
ENV_RUN_ID, ENV_RUN_CREATED, ENV_RUN_CONFIG = "IMPROC_RUN_ID", "IMPROC_RUN_CREATED_UTC", "IMPROC_RUN_CONFIG_SHA256"
ENV_RUN_NOTES = "IMPROC_RUN_NOTES"           # where the processes of a run note what is finished (snapshot_roots)
MAX_SETTING = 16000                        # characters of ENV_RUN_NOTES: Windows allows 32767
NOTES_DIR = "_unfinished"                  # in an output folder: what a run that has not ended has finished (note_finished)
SKIP_DIRS = ("_superseded", "_staging", NOTES_DIR)   # previous versions moved aside, staging areas, notes: not outputs
SYSTEM_FILES = (".ds_store", "desktop.ini", "thumbs.db")      # what macOS and Windows put into a folder to show it

_lock = threading.RLock()
_install_cache: dict[str, str] = {}
_run: dict | None = None
_embed_override: bool | None = None
EMBED_LOG: list[dict] = []                 # path, format, status, detail of every embed call in this process
_hashed: dict[str, tuple] = {}             # file -> (state of the file, SHA-256), see file_sha256_remembered
_moved: list[tuple] = []                   # (path, new path) of the files that this run moved aside, see note_moved
_absent: list[tuple] = []                  # the same of files that a run which was stopped can have moved, see note_absent
_kept: list[tuple] = []                    # outputs of an earlier run that this run takes as done, see note_kept
_notes: dict[tuple, dict] = {}             # (run id, output folder) -> the file with the notes of this process, and what waits
_long_setting: list[str] = []              # what is in ENV_RUN_NOTES, when it is too long for that (snapshot_roots)
_synced = [0.0]                            # when these notes were last forced to the disk


# ---------------------------------------------------------------------------------------------
# install id: random UUID4, per user, persistent, resettable
# ---------------------------------------------------------------------------------------------
def config_dir() -> Path:
    """Per-user configuration folder of ImProc (not created here).

    IMPROC_CONFIG_DIR if set; else Windows %LOCALAPPDATA%\\ImProc, macOS
    ~/Library/Application Support/ImProc, Linux and other POSIX $XDG_CONFIG_HOME/improc
    (default ~/.config/improc)."""
    env = os.environ.get(ENV_CONFIG_DIR)
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return Path(base) / "ImProc" if base else Path.home() / "AppData" / "Local" / "ImProc"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ImProc"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "improc"


def install_id_path(directory: str | os.PathLike | None = None) -> Path:
    """Path of the file holding the install id (in `directory`, default config_dir())."""
    return (Path(directory) if directory is not None else config_dir()) / INSTALL_FILE


def _parse_uuid4(text: str) -> str | None:
    """The canonical text of a valid random (version 4) UUID, else None."""
    try:
        u = uuid.UUID(text.strip())
    except (ValueError, AttributeError):
        return None
    return str(u) if u.version == 4 and u.variant == uuid.RFC_4122 else None


def _new_uuid4() -> str:
    """A fresh random UUID4 (uuid.uuid4 draws 122 bits from os.urandom; no machine input)."""
    return str(uuid.uuid4())


WINDOWS = os.name == "nt"


def long_path(path) -> str:
    """The path as Windows opens it whatever its length. Windows refuses a file name of 260 or more characters, and a
    folder of 248 or more to create, unless long paths are switched on in the system or the path has the prefix \\\\?\\
    (\\\\?\\UNC\\ for a network path). A path of 240 or more characters gets the prefix; every other one, and every path on
    another system, is returned as it is. Take it on the name that is opened: a temporary name, or one in
    `_superseded/`, is longer than the output that it belongs to."""
    path = os.fspath(path)
    if not WINDOWS or path.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    whole = os.path.abspath(path)
    if len(whole) < 240:
        return path
    return "\\\\?\\UNC" + whole[1:] if whole.startswith("\\\\") else "\\\\?\\" + whole


def temporary_name(path) -> str:
    """A name beside `path` for a file that is written there first and then takes its name in one step (os.replace):
    .<random>.tmp, which run manifests do not list. It does not hold the name of the output: up to 1.3.1 it did, was 38
    characters longer, and Windows refused it for an output whose path has 222 or more (KNOWN_ISSUES 72). For short names
    in a deep folder it can still be the longer one, so it goes through long_path() too."""
    return long_path(os.path.join(os.path.dirname(os.fspath(path)), f".{uuid.uuid4().hex}.tmp"))


@contextlib.contextmanager
def written_whole(path, finished=None):
    """`with written_whole(path) as tmp:` the file is written under the name tmp and takes its own at the end. A run that is
    stopped leaves none that is cut short, which the next run would take for the whole one.

    finished: the other files that are complete with this one ([]: none). They and this one are noted (note_finished) BEFORE
    it takes its name. So whatever the next run takes as done is noted, also when the run is stopped at this very moment. This
    one is noted once more when it has its name, so that a run that was stopped in between is known (_not_named_yet)."""
    tmp = temporary_name(path)
    try:
        yield tmp
        with open(tmp, "rb+") as fh:                # on the disk before it gets its name: a power cut
            os.fsync(fh.fileno())
        noted = note_finished([*finished, path], {path: tmp}) if finished is not None else []
        again(lambda: os.replace(tmp, long_path(path)))
        note_named(noted)
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def _write_tmp(folder: Path, text: str) -> Path:
    tmp = folder / f".{INSTALL_FILE}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="ascii", newline="\n") as fh:
        fh.write(text + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return tmp


def _read_valid(path: Path, wait_s: float = 2.0) -> str | None:
    """Read the id; tolerate a file another process is still writing (O_EXCL fallback only)."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            got = _parse_uuid4(path.read_text(encoding="ascii", errors="replace"))
        except FileNotFoundError:
            return None
        except PermissionError:             # Windows: the file is being replaced right now
            got = None
        if got or time.monotonic() > deadline:
            return got
        time.sleep(0.02)


def _create_once(path: Path) -> str:
    """Create the id file if absent, atomically; return the id that is on disk afterwards.

    A complete temporary file is hard-linked to the final name: the link fails if the name exists,
    so of several concurrent creators exactly one wins and all read the winner's id. Where hard
    links are not supported, an exclusive create (O_EXCL) is used and readers wait for content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _write_tmp(path.parent, _new_uuid4())
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        except (OSError, NotImplementedError, AttributeError):
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "w", encoding="ascii", newline="\n") as fh:
                    fh.write(tmp.read_text(encoding="ascii"))
                    fh.flush()
                    os.fsync(fh.fileno())
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
    got = _read_valid(path)
    if got is None:
        raise ValueError(f"{path} does not hold a random (version 4) UUID")
    return got


def install_id(directory: str | os.PathLike | None = None) -> str | None:
    """The persistent install id (random UUID4), created on first use.

    directory: folder of the id file (default config_dir()). Returns None, with a logged warning,
    if the folder cannot be written; a run is never stopped for this. A file that does not hold a
    version-4 UUID is moved aside (never deleted) and a new id is issued."""
    path = install_id_path(directory)
    key = str(path)
    with _lock:
        if key in _install_cache:
            return _install_cache[key]
        try:
            got = None
            if path.exists():
                got = _read_valid(path)          # waits briefly if another process is writing it
                if got is None:
                    bad = path.with_name(f"{INSTALL_FILE}.invalid-"
                                         f"{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%SZ}")
                    os.replace(path, bad)
                    log.warning("install id file %s was not a version-4 UUID; kept as %s", path, bad.name)
            if got is None:
                got = _create_once(path)
        except (OSError, ValueError) as err:
            log.warning("install id unavailable (%s); the record carries install_id null", err)
            return None
        _install_cache[key] = got
        return got


def reset_install_id(directory: str | os.PathLike | None = None) -> str:
    """Replace the install id by a new random UUID4 (atomic replace); return the new id."""
    path = install_id_path(directory)
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _write_tmp(path.parent, _new_uuid4())
        os.replace(tmp, path)
        _install_cache.pop(str(path), None)
        return install_id(directory)


# ---------------------------------------------------------------------------------------------
# run context and record
# ---------------------------------------------------------------------------------------------
def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def config_sha256(config) -> str | None:
    """SHA-256 of a configuration: file path -> its bytes; bytes -> as is; mapping -> canonical
    JSON (sorted keys); anything else -> None."""
    if config is None:
        return None
    if isinstance(config, (bytes, bytearray)):
        return hashlib.sha256(bytes(config)).hexdigest()
    if isinstance(config, (str, os.PathLike)) and os.path.isfile(config):
        return file_sha256(config)
    if isinstance(config, dict):
        return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return None


def start_run(config=None) -> dict:
    """Begin a new run: new random run_id, start time, configuration hash. Called once per
    command-line run; exported to the environment so worker processes share the run."""
    global _run
    with _lock:
        _run = {"run_id": str(uuid.uuid4()), "created_utc": _utc_now(), "config_sha256": config_sha256(config)}
        _hashed.clear()                    # a digest is used only in the run that computed it
        _moved.clear()
        _absent.clear()
        _kept.clear()
        os.environ[ENV_RUN_ID] = _run["run_id"]
        os.environ[ENV_RUN_CREATED] = _run["created_utc"]
        os.environ[ENV_RUN_CONFIG] = _run["config_sha256"] or ""
        os.environ.pop(ENV_RUN_NOTES, None)
        _long_setting.clear()
        return dict(_run)


def note_settings(*settings) -> None:
    """Keep the SHA-256 of all settings of this run for the run block of its manifests (settings_sha256, since 1.4.1): the
    configuration as the run uses it, with its default values and the files that it names, and the options of the command line.
    config_sha256 is that of the one file given with --config, so it did not change when a file named in it did. A function
    among the settings is called; when one cannot be read, no hash is kept: the step itself says what is wrong."""
    current_run()
    try:
        found = {str(i): s() if callable(s) else s for i, s in enumerate(settings)}
        digest = config_sha256(found)
    except Exception as err:
        log.info("no hash of the settings of this run: %s: %s", type(err).__name__, err)
        return
    with _lock:
        _run["settings_sha256"] = digest


def run_block() -> dict:
    """The run block of the manifests of the current run: run_record(), settings_sha256 when the command line gave its settings
    (note_settings), and identical_bytes."""
    more = {k: v for k, v in current_run().items() if k == "settings_sha256"}
    return {**run_record(), **more, "identical_bytes": identical_bytes()}


def current_run() -> dict:
    """The run of this process: the one started by start_run(), else one inherited from the
    parent process (environment), else a new one created now and kept for the process."""
    global _run
    with _lock:
        if _run is None:
            rid = os.environ.get(ENV_RUN_ID)
            if rid and _parse_uuid4(rid):
                _run = {"run_id": rid, "created_utc": os.environ.get(ENV_RUN_CREATED) or _utc_now(),
                        "config_sha256": os.environ.get(ENV_RUN_CONFIG) or None}
            else:
                _run = {"run_id": str(uuid.uuid4()), "created_utc": _utc_now(), "config_sha256": None}
        return dict(_run)


def identical_bytes() -> bool:
    """True when the run asked for identical bytes (IMPROC_IDENTICAL_BYTES=1, set by --identical-bytes).

    "0" or unset (also empty): False, the default. Any other value raises ValueError: a misspelt value must not
    silently give the other mode. Read at every call, so worker processes follow the variable they inherit."""
    v = os.environ.get(ENV_IDENTICAL_BYTES, "").strip()
    if v in ("", "0"):
        return False
    if v == "1":
        return True
    raise ValueError(f"{ENV_IDENTICAL_BYTES}={v!r} is not understood: use 1 (identical bytes: no run keys in the "
                     "embedded record) or 0 / unset (the record carries the run keys, the default)")


def set_identical_bytes(on: bool) -> None:
    """Set IMPROC_IDENTICAL_BYTES ("1" or "0") for this process and the worker processes it starts."""
    os.environ[ENV_IDENTICAL_BYTES] = "1" if on else "0"


def identical_bytes_switch(option_given: bool) -> bool:
    """For the command lines: the option --identical-bytes given -> IMPROC_IDENTICAL_BYTES=1 for this run (worker
    processes inherit it); then the mode of the run. Raises ValueError for an unknown value of the variable (the
    command lines refuse the run with exit code 2 before anything starts)."""
    if option_given:
        set_identical_bytes(True)
    return identical_bytes()


def show_every_name() -> None:
    """Called first by every command line: a letter that the output cannot hold is shown as an escape (\\u03b1), and the run
    goes on. When the output goes to a file or to another program, Python on Windows writes it in the code page of the
    computer, which can lack Greek letters, for example: a path with one ended the whole run (KNOWN_ISSUES 76)."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):        # none, closed, or no stream of Python's own
            stream.reconfigure(errors="backslashreplace")


def add_identical_bytes_argument(parser, help: str = IDENTICAL_BYTES_HELP) -> None:
    """Add --identical-bytes to an argparse parser (dest identical_bytes, default False). Every command line of the
    toolkit takes it, so that one script can pass it to all of them; a command that embeds no record passes
    help=IDENTICAL_BYTES_NO_EFFECT_HELP. The caller applies it with identical_bytes_switch(args.identical_bytes)."""
    parser.add_argument(IDENTICAL_BYTES_OPTION, action="store_true", dest="identical_bytes", help=help)


def record(arm: str, step: str, conversion_id: str | None = None) -> dict:
    """The provenance record embedded in outputs: keys in RECORD_KEYS order, then conversion_id if given, then,
    unless the run asked for identical bytes (identical_bytes()), the run keys of run_record() (RUN_KEYS order).

    By default (as in 1.1.0) every file therefore names its run: run id, install id, start time and configuration
    hash. With identical bytes every value is the same in two runs of one version, so a file that carries the
    record keeps identical bytes between runs; the run keys are then in the manifest only. conversion_id: see
    conversion_id(). Raises ValueError for an unknown value of IMPROC_IDENTICAL_BYTES."""
    rec = {"tool": TOOL, "version": __version__, "arm": str(arm), "step": str(step), "author": AUTHOR,
           "orcid": ORCID, "citation": CITATION, "repository": REPOSITORY, "license": LICENSE, "schema": SCHEMA}
    out = {k: rec[k] for k in RECORD_KEYS}
    if conversion_id is not None:
        out["conversion_id"] = str(conversion_id)
    if not identical_bytes():
        out.update(run_record())
    return out


def run_record(config=None) -> dict:
    """What differs between runs (keys in RUN_KEYS order): run_id, install_id, created_utc and
    config_sha256 of the current run (config given: its SHA-256 instead). Written to the manifest's run block,
    and added to the embedded record unless the run asked for identical bytes."""
    run = current_run()
    cfg_hash = config_sha256(config) if config is not None else run["config_sha256"]
    rec = {"run_id": run["run_id"], "install_id": install_id(), "created_utc": run["created_utc"],
           "config_sha256": cfg_hash}
    return {k: rec[k] for k in RUN_KEYS}


def source_names(paths) -> dict:
    """{path: name} under which the files of one source are listed: the file name, and for a file name that occurs more
    than once (the frame_t_0.ets of each stack folder of a .vsi) the path from the folder that all the files share, with
    "/". No two files get the same name, and the names do not depend on where the source is kept. The names are again
    their own names."""
    parts = {p: str(p).replace("\\", "/").split("/") for p in paths}
    times = Counter(v[-1] for v in parts.values())
    shared = len(os.path.commonprefix([v[:-1] for v in parts.values()])) if parts else 0      # element by element
    return {p: v[-1] if times[v[-1]] == 1 else "/".join(v[shared:]) for p, v in parts.items()}


def conversion_id(source_sha256, series, version: str = __version__) -> str:
    """Identifier of one conversion: SHA-256 (hex) of the canonical JSON of the source's SHA-256, the series
    and the tool version. source_sha256: one hex digest, or a mapping file -> digest for a source made of several
    files (sorted; the digests enter, and the names of source_names(): never the folder that holds the source). The
    same source, series and version always give the same identifier, on any machine and in any folder."""
    if isinstance(source_sha256, dict):
        names = source_names(source_sha256)
        src = sorted((names[k], str(v)) for k, v in source_sha256.items())
    else:
        src = str(source_sha256)
    text = json.dumps({"source_sha256": src, "series": int(series), "version": str(version)},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def conversion_uuid(conv_id: str) -> str:
    """The name-based (version 5) UUID of a conversion identifier, as "urn:uuid:..." (the OME UUID of the file)."""
    return "urn:uuid:" + str(uuid.uuid5(CONVERSION_NAMESPACE, str(conv_id)))


def pdf_metadata(md: dict | None = None) -> dict:
    """Metadata for a matplotlib PDF (savefig / PdfPages) that keeps the bytes identical between runs.

    matplotlib writes the current time as CreationDate unless SOURCE_DATE_EPOCH is set. Unset, the date is
    left out (CreationDate None); set, it is honoured (matplotlib writes that time). md is not changed."""
    out = dict(md or {})
    if not os.environ.get("SOURCE_DATE_EPOCH"):
        out.setdefault("CreationDate", None)
    return out


def savez(path, compressed: bool = True, finished=None, **arrays) -> None:
    """numpy.savez(_compressed) with the same bytes on every platform.

    numpy stores each array as a member of a ZIP archive. With Python 3.11 the member date is already fixed
    (1980-01-01), but the header records the operating system that wrote it (0 on Windows, 3 elsewhere), so the
    same arrays give different files on Windows and Linux. Here every member gets the fixed date, the creator
    code 3 and mode 0644, in the order given. numpy.load reads the file as any other .npz. Whether the
    compressed bytes are the same also depends on the zlib library of the environment.

    The file is there whole or not at all (a temporary name first): the QC steps take one that is there as done.
    finished: as for written_whole()."""
    import zipfile

    import numpy as np
    method = zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED
    with written_whole(path, finished) as tmp:
        with zipfile.ZipFile(tmp, "w", compression=method, allowZip64=True) as zf:
            for name, val in arrays.items():
                zi = zipfile.ZipInfo(name + ".npy", date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = method
                zi.create_system = 3
                zi.external_attr = 0o644 << 16
                with zf.open(zi, "w", force_zip64=True) as fh:
                    np.lib.format.write_array(fh, np.asanyarray(val), allow_pickle=False)


def record_json(rec: dict) -> str:
    """Compact, key-ordered JSON text of a record (the form embedded in PNG and PDF)."""
    return json.dumps(rec, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------------------------
# embedding switch
# ---------------------------------------------------------------------------------------------
def embedding_enabled() -> bool:
    """True unless switched off by set_embedding(False) or IMPROC_EMBED=0/false/no/off."""
    if _embed_override is not None:
        return _embed_override
    return os.environ.get(ENV_EMBED, "1").strip().lower() not in ("0", "false", "no", "off")


def set_embedding(on: bool | None) -> None:
    """Switch embedding on/off for this process (None: follow IMPROC_EMBED again)."""
    global _embed_override
    _embed_override = on


@contextlib.contextmanager
def embedding_disabled():
    """Context manager: no embedding inside the block (byte-identity checks)."""
    global _embed_override
    before = _embed_override
    _embed_override = False
    try:
        yield
    finally:
        _embed_override = before


def _note(path, fmt: str, status: str, detail: str = "") -> str:
    where = str(path) if str(path).startswith("<") else _plain(path)[0]          # as a manifest looks it up
    EMBED_LOG.append({"path": where, "format": fmt, "status": status, "detail": detail})
    (log.info if status in ("embedded", "disabled") else log.warning)(
        "provenance %s %s: %s %s", fmt, status, os.path.basename(str(path)), detail)
    return status


def _reason(err) -> str:
    """What went wrong, for the manifest: an error on a file without its names, which hold the folders of the user."""
    if isinstance(err, OSError) and err.filename is not None:
        return f"{type(err).__name__}: [Errno {err.errno}] {err.strerror}"
    return f"{type(err).__name__}: {err}"


def _resolve(rec, arm, step) -> dict:
    return rec if rec is not None else record(arm or "unknown", step or "unknown")


# ---------------------------------------------------------------------------------------------
# PNG: one iTXt chunk before IEND, every other chunk copied byte for byte
# ---------------------------------------------------------------------------------------------
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_chunks(data: bytes):
    """(type, payload, start, end) of every chunk up to and including IEND; ValueError if malformed."""
    if not data.startswith(_PNG_SIG):
        raise ValueError("not a PNG file")
    pos = len(_PNG_SIG)
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError("truncated PNG chunk header")
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 12 + n
        if end > len(data):
            raise ValueError("truncated PNG chunk")
        yield typ, data[pos + 8:pos + 8 + n], pos, end
        pos = end
        if typ == b"IEND":
            return
    raise ValueError("PNG without IEND")


def _itxt_keyword(payload: bytes) -> bytes:
    return payload.split(b"\0", 1)[0]


def embed_png(path, arm: str | None = None, step: str | None = None, rec: dict | None = None, name=None) -> str:
    """Add the record to a PNG as an uncompressed iTXt chunk (keyword "improc-provenance") placed
    before IEND. IHDR, PLTE, IDAT and every other chunk are copied unchanged, so the decoded image
    is identical by construction. Atomic replace. Returns the status that was logged
    ("embedded", "disabled" or "skipped"). name: the name that the file takes afterwards, for the manifest."""
    name = name or path
    if not embedding_enabled():
        return _note(name, "png", "disabled")
    try:
        data = Path(path).read_bytes()
        chunks = list(_png_chunks(data))
        if any(t == b"iTXt" and _itxt_keyword(p) == PNG_KEYWORD.encode("latin-1") for t, p, _a, _b in chunks):
            return _note(name, "png", "skipped", "record already present")
        text = record_json(_resolve(rec, arm, step)).encode("utf-8")
        # keyword NUL, compression flag 0, method 0, empty language tag NUL, empty translation NUL, text
        payload = PNG_KEYWORD.encode("latin-1") + b"\0" + b"\0\0" + b"\0" + b"\0" + text
        chunk = (struct.pack(">I", len(payload)) + b"iTXt" + payload
                 + struct.pack(">I", zlib.crc32(b"iTXt" + payload) & 0xFFFFFFFF))
        iend_start = chunks[-1][2]
        _atomic_write(path, data[:iend_start] + chunk + data[iend_start:])
        return _note(name, "png", "embedded", "iTXt")
    except Exception as err:                         # never stop a run; the manifest still covers the file
        return _note(name, "png", "skipped", _reason(err))


def read_png(path) -> dict | None:
    """The record embedded in a PNG, or None."""
    for typ, payload, _a, _b in _png_chunks(Path(path).read_bytes()):
        if typ == b"iTXt" and _itxt_keyword(payload) == PNG_KEYWORD.encode("latin-1"):
            rest = payload.split(b"\0", 1)[1]
            comp = rest[0]
            lang_end = rest.index(b"\0", 2)
            trans_end = rest.index(b"\0", lang_end + 1)
            text = rest[trans_end + 1:]
            return json.loads(zlib.decompress(text) if comp else text)
    return None


# ---------------------------------------------------------------------------------------------
# OME-XML: one MapAnnotation in StructuredAnnotations + AnnotationRef in the first Image
# ---------------------------------------------------------------------------------------------
def _xml_attr(s: str) -> str:
    return '"' + (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                  .replace('"', "&quot;")) + '"'


def _xml_text(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _keys(rec: dict) -> list:
    """The keys of a record in their published order: RECORD_KEYS, then the optional keys it holds, then the run
    keys it holds (absent with identical bytes)."""
    return [k for k in RECORD_KEYS + OPTIONAL_RECORD_KEYS + RUN_KEYS if k in rec]


def ome_annotation_xml(rec: dict) -> str:
    """The MapAnnotation element (unprefixed: it takes the OME default namespace). null values are
    written as empty strings."""
    pairs = "".join(f"<M K={_xml_attr(k)}>{_xml_text('' if rec[k] is None else rec[k])}</M>" for k in _keys(rec))
    return (f'<MapAnnotation ID="{OME_ANNOTATION_ID}" Namespace="{SCHEMA}">'
            f"<Description>ImProc provenance record; see docs/PROVENANCE.md</Description>"
            f"<Value>{pairs}</Value></MapAnnotation>")


def _insert_ome_annotation(text: str, rec: dict) -> str:
    if OME_ANNOTATION_ID in text:
        raise ValueError("record already present")
    if re.search(r"<\w+:OME[\s>]", text):
        raise ValueError("prefixed OME namespace; not handled")
    m = re.search(r"</Image>", text)
    if m is None:
        raise ValueError("no Image element with content")
    # AnnotationRef is the last child type of Image in the OME 2016-06 schema
    text = text[:m.start()] + f'<AnnotationRef ID="{OME_ANNOTATION_ID}"/>' + text[m.start():]
    ann = ome_annotation_xml(rec)
    if "<StructuredAnnotations/>" in text:
        return text.replace("<StructuredAnnotations/>", f"<StructuredAnnotations>{ann}</StructuredAnnotations>", 1)
    m = re.search(r"</StructuredAnnotations>", text)
    if m is not None:                    # annotation types form an unordered choice: append at the end
        return text[:m.start()] + ann + text[m.start():]
    # OME root order: ... Image*, StructuredAnnotations?, ROI*, BinaryOnly?
    m = re.search(r"<ROI[\s>]|<BinaryOnly[\s/>]|</OME>", text)
    if m is None:
        raise ValueError("no </OME>")
    return text[:m.start()] + f"<StructuredAnnotations>{ann}</StructuredAnnotations>" + text[m.start():]


def embed_ome_xml(xml, rec: dict, validate=None):
    """Return the OME-XML (str or UTF-8 bytes, same type as given) with the record added as a
    MapAnnotation referenced from the first Image.

    The result must parse, have the OME root element and, if `validate` is given (a callable taking
    the new XML, same type as given, and returning True/False, e.g. Bio-Formats' validateOMEXML),
    validate. Otherwise the input is returned UNCHANGED and the skip is logged."""
    as_bytes = isinstance(xml, (bytes, bytearray))
    if not embedding_enabled():
        _note("<ome-xml>", "ome-xml", "disabled")
        return xml
    try:
        text = bytes(xml).decode("utf-8") if as_bytes else str(xml)
        new = _insert_ome_annotation(text, rec)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(new.encode("utf-8"))
        if not root.tag.endswith("}OME"):
            raise ValueError("root element is not OME")
        out = new.encode("utf-8") if as_bytes else new
        if validate is not None and not validate(out):
            raise ValueError("validator refused the XML with the record")
    except Exception as err:
        _note("<ome-xml>", "ome-xml", "skipped", _reason(err))
        return xml
    _note("<ome-xml>", "ome-xml", "embedded", "MapAnnotation")
    return out


def read_ome_xml(xml) -> dict | None:
    """The record held in an OME-XML text (MapAnnotation of a Namespace in SCHEMAS_READ: improc-provenance/2,
    or /1 for files written before 1.2.0), or None. Empty values of install_id and config_sha256 (schema 1)
    are returned as None."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml if isinstance(xml, (bytes, bytearray)) else str(xml).encode("utf-8"))
    for el in root.iter():
        if el.tag.endswith("}MapAnnotation") and el.get("Namespace") in SCHEMAS_READ:
            out = {m.get("K"): (m.text or "") for m in el.iter() if m.tag.endswith("}M")}
            return {k: (None if v == "" and k in ("config_sha256", "install_id") else v) for k, v in out.items()}
    return None


# ---------------------------------------------------------------------------------------------
# TIFF: OME-TIFF ImageDescription only; any other TIFF is skipped
# ---------------------------------------------------------------------------------------------
def embed_tiff(path, arm: str | None = None, step: str | None = None, rec: dict | None = None,
               validate=None) -> str:
    """Add the record to the OME-XML in ImageDescription of an existing OME-TIFF.

    The tag value is rewritten in place by tifffile.tiffcomment (a longer value is written at the end
    of the file and the tag offset updated; the old value is zeroed); image strips and tiles are not
    read or rewritten. A TIFF whose first ImageDescription is absent or not OME-XML is skipped:
    adding or replacing another tool's description could change how that tool reads the file. So is a file that
    is cut short.
    Writers that build OME-XML themselves call embed_ome_xml() before writing instead."""
    if not embedding_enabled():
        return _note(path, "tiff", "disabled")
    try:
        import tifffile
        with tifffile.TiffFile(path) as tif:
            tag = tif.pages.first.tags.get(270)
            if tag is None:
                return _note(path, "tiff", "skipped", "no ImageDescription; not OME-TIFF")
            # A longer description is written at the end of the file. In a file whose end is missing that would be the place of
            # the missing pixels, which could then be read, wrongly and without an error (known issue 390).
            size = os.path.getsize(path)
            pages = list(tif.pages)
            for page in pages:
                pages.extend(page.pages or ())          # smaller copies, which a page can hold (SubIFDs)
                if any(n and start + n > size for start, n in zip(page.dataoffsets, page.databytecounts)):
                    return _note(path, "tiff", "skipped", "pixel data end after the end of the file; the file is cut short")
            raw = tag.value if isinstance(tag.value, bytes) else str(tag.value).encode("utf-8")
        raw = raw.rstrip(b"\0")
        if b"<OME" not in raw[:4000]:
            return _note(path, "tiff", "skipped", "ImageDescription is not OME-XML")
        if OME_ANNOTATION_ID.encode() in raw:
            return _note(path, "tiff", "skipped", "record already present")
        before = len(EMBED_LOG)
        new = embed_ome_xml(raw, _resolve(rec, arm, step), validate=validate)
        if EMBED_LOG[before]["status"] != "embedded":
            return _note(path, "tiff", "skipped", "OME-XML insertion refused: " + EMBED_LOG[before]["detail"])
        tifffile.tiffcomment(path, comment=new)
        return _note(path, "tiff", "embedded", "OME MapAnnotation")
    except Exception as err:
        return _note(path, "tiff", "skipped", _reason(err))


def read_tiff(path) -> dict | None:
    """The record held in the OME-XML of a TIFF, or None."""
    import tifffile
    with tifffile.TiffFile(path) as tif:
        tag = tif.pages.first.tags.get(270)
        if tag is None:
            return None
        raw = tag.value if isinstance(tag.value, bytes) else str(tag.value).encode("utf-8")
    try:
        return read_ome_xml(raw.rstrip(b"\0"))
    except Exception:
        return None


# ---------------------------------------------------------------------------------------------
# PDF: incremental update (document information + XMP); the original bytes are kept as a prefix
# ---------------------------------------------------------------------------------------------
def xmp_packet(rec: dict) -> bytes:
    """An XMP packet with dc:creator, xmp:CreatorTool and every record field in the ImProc namespace."""
    props = "".join(f"<improc:{k}>{_xml_text('' if rec[k] is None else rec[k])}</improc:{k}>" for k in _keys(rec))
    body = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmlns:improc="{XMP_NS}">'
            f'<dc:creator><rdf:Seq><rdf:li>{_xml_text(rec["author"])}</rdf:li></rdf:Seq></dc:creator>'
            f'<xmp:CreatorTool>{_xml_text(rec["tool"] + " " + rec["version"])}</xmp:CreatorTool>'
            f"{props}</rdf:Description></rdf:RDF></x:xmpmeta>"
            '<?xpacket end="w"?>')
    return body.encode("utf-8")


def embed_pdf(path, arm: str | None = None, step: str | None = None, rec: dict | None = None, name=None) -> str:
    """Append the record to a PDF as an incremental update: /ImProcProvenance in the document
    information dictionary (existing keys kept) and an XMP metadata stream (only if the PDF has no
    XMP yet; existing XMP is never replaced). Page content is not touched; the file is replaced
    only if the new bytes start with the complete original bytes. Needs pypdf with incremental
    writing (>= 5); without it the PDF is skipped and the skip logged. name: the name that the file takes
    afterwards, for the manifest."""
    name = name or path
    if not embedding_enabled():
        return _note(name, "pdf", "disabled")
    try:
        import io
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject, TextStringObject
    except ImportError:
        return _note(name, "pdf", "skipped", "pypdf not installed")
    try:
        r = _resolve(rec, arm, step)
        original = Path(path).read_bytes()
        w = PdfWriter(io.BytesIO(original), incremental=True)
        if PDF_INFO_KEY in dict(w.metadata or {}):
            return _note(name, "pdf", "skipped", "record already present")
        w.add_metadata({PDF_INFO_KEY: TextStringObject(record_json(r))})
        root = w._root_object
        how = "info only (PDF already has XMP)"
        if "/Metadata" not in root:
            stream = DecodedStreamObject()
            stream.set_data(xmp_packet(r))
            stream.update({NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")})
            root[NameObject("/Metadata")] = w._add_object(stream)
            how = "info + XMP"
        buf = io.BytesIO()
        w.write(buf)
        new = buf.getvalue()
        if len(new) <= len(original) or not new.startswith(original):
            return _note(name, "pdf", "skipped", "incremental update would rewrite existing bytes")
        _atomic_write(path, new)
        return _note(name, "pdf", "embedded", how)
    except Exception as err:
        return _note(name, "pdf", "skipped", _reason(err))


def read_pdf(path) -> dict | None:
    """The record in the document information of a PDF (/ImProcProvenance), or None."""
    from pypdf import PdfReader
    md = PdfReader(str(path)).metadata or {}
    v = md.get(PDF_INFO_KEY)
    return json.loads(str(v)) if v else None


def read_pdf_xmp(path) -> dict | None:
    """The record fields in the XMP packet of a PDF (ImProc namespace), or None."""
    from pypdf import PdfReader
    root = PdfReader(str(path)).trailer["/Root"]
    if "/Metadata" not in root:
        return None
    import xml.etree.ElementTree as ET
    tree = ET.fromstring(root["/Metadata"].get_object().get_data())
    out = {el.tag.split("}", 1)[1]: (el.text or "") for el in tree.iter() if el.tag.startswith("{" + XMP_NS)}
    return out or None


# ---------------------------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------------------------
def file_sha256(path, chunk: int = 16 << 20) -> str:
    """SHA-256 of a file's bytes (hex)."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def _file_state(path) -> tuple:
    st = os.stat(long_path(path))
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino


def file_sha256_remembered(path) -> str:
    """SHA-256 of a file's bytes (hex), kept for the manifest of this run so that the file is not read again.

    The digest is computed here, from the file, and held in this process together with the state of the file
    (size, modification time and change/creation time in nanoseconds, file number). write_manifest uses it only
    while the file still has that state, and hashes the file itself in every other case. start_run() drops all
    kept digests. A digest read from a record or a table is never passed in: the only other way in is
    take_digests(), which takes what this function kept in another process of the same run.
    If the state of the file changes while it is hashed, nothing is kept."""
    key = os.path.normcase(os.path.abspath(str(path)))
    before = _file_state(key)
    sha = file_sha256(key)
    with _lock:
        if _file_state(key) == before:
            _hashed[key] = (before, sha)
        else:
            _hashed.pop(key, None)
    return sha


def file_sha256_now(path) -> str:
    """SHA-256 of a file's bytes (hex) as they are now, for a step that compares them with a record before it uses the file.
    A digest that file_sha256_remembered keeps is taken while the file has the state it had then, so that a whole run reads
    the file once. Nothing is kept here: a file that is not the recorded one must not get into the manifest as right."""
    key = os.path.normcase(os.path.abspath(str(path)))
    with _lock:
        state, sha = _hashed.get(key, (None, None))
    return sha if state is not None and _file_state(key) == state else file_sha256(key)


def note_moved(path, to) -> None:
    """Remember that this run moved the file `path` to `to` (LmProc moves what it replaces, or does not make again, to
    `_superseded/`), for "moved_aside" in the manifest of the run. The prefix of a long path on Windows (\\\\?\\) is left
    out."""
    with _lock:
        _moved.append(_plain(path, to))


def note_absent(path, to) -> None:
    """Remember that this run is complete for the series of `path` and makes no such file, and that `to` in `_superseded/`
    is an earlier one. A run that was stopped can have moved it there: it wrote no manifest that says so, and nothing is
    left to move. write_run_manifests then lists it under "moved_aside", if the last manifest that names it lists it as a
    file, and that very file lies in the folder of `to`. A file that was lost in another way is not taken for moved."""
    with _lock:
        _absent.append(_plain(path, to))


def note_kept(last, files=()) -> None:
    """Remember that this run takes outputs of an earlier run as done. `last`: the file that the earlier run wrote last, the
    record of an image, for example; files: the others, a list, or a function that gives it (called only when it is needed,
    at the end of the run and in this process only).

    A run that is stopped writes no manifest. It leaves notes (note_finished); one of 1.3.1 or earlier leaves nothing. When no
    manifest lists `last`, write_run_manifests lists it and those of the files that no manifest lists, as they are now, and
    names them under "from_earlier_runs". A file that a manifest lists is not listed again: when it has other bytes,
    `improc verify` goes on saying so, whoever wrote them."""
    with _lock:
        _kept.append((_known(last), files if callable(files) else [_known(f) for f in files]))


def _known(path) -> list:
    """[path, size, SHA-256] of a file, the last two as file_sha256_remembered found them in this run, or None: what was
    compared with a record is listed, also when the file changes before the manifest is written."""
    path = _plain(path)[0]
    with _lock:
        state, sha = _hashed.get(os.path.normcase(path), ((None,), None))
    return [path, state[0], sha]


def note_finished(files, now=None) -> list:
    """Note, now, that this run has finished these files. Called by the process that made them as soon as a series, a
    table or a cache is complete, so that the next run would take it as done. The path, the size and the SHA-256 of each go
    into a file in the folder `_unfinished/` of the output folder; write_run_manifests deletes the notes of a run that ends.
    When the run is stopped they stay, and the next run in that folder writes the manifest of the stopped one from them
    (list_stopped_runs). So that manifest holds the SHA-256 of a file as the run had made it, and `improc verify` finds
    whatever changed afterwards. now: {file: where it lies until it takes its name}; what is returned is for note_named(),
    when they have their names (written_whole).

    Nothing is noted outside a command-line run (snapshot_roots). Notes that cannot be written do not stop the run: they are
    written with the next ones."""
    setting, unnamed = os.environ.get(ENV_RUN_NOTES) or "".join(_long_setting), []
    if not setting:
        return unnamed
    try:
        setting = json.loads(setting)
        left, now = list(dict.fromkeys(_plain(*files))), {_plain(f)[0]: tmp for f, tmp in (now or {}).items()}
        resolved: dict = {}
        for root, real in setting["roots"]:       # the innermost folder that holds the file comes first (_innermost_first)
            spelled = _spelled_below(root, real, resolved)
            mine = {f: p for f in left for p in [spelled(f)] if p}
            folders = {d: _without_links(root, d) for d in {os.path.dirname(p) for p in mine.values()}}
            mine = {f: os.path.join(d, os.path.basename(p)) for f, p in mine.items() for d in [folders[os.path.dirname(p)]] if d}
            left = [f for f in left if f not in mine]                          # behind a link: another folder can hold it
            entries = [_entry(root, p, now.get(f)) for f, p in mine.items() if os.path.isfile(long_path(now.get(f, p)))]
            if entries:
                unnamed += [(root, {k: v for k, v in e.items() if k != "mtime_ns"}, setting) for e in entries if "mtime_ns" in e]
                _add_notes(root, entries, setting)
    except Exception as err:
        log.warning("what is finished could not be noted: %s: %s (only a run that is stopped needs it)",
                    type(err).__name__, err)
    return unnamed


def note_named(noted: list) -> None:
    """The files for which note_finished() returned `noted` have their names now."""
    for root, entry, setting in noted:
        with contextlib.suppress(OSError):       # it is written with the next one then
            _add_notes(root, [entry], setting)


def _without_links(root, folder):
    """A folder below `root` as a manifest lists it: a link to a folder inside `root` is replaced by that folder. None behind a
    link that leads out of `root`: no manifest lists what lies there."""
    base, real = os.path.realpath(root), os.path.realpath(folder)
    if os.path.normcase(real) == os.path.normcase(os.path.normpath(os.path.join(base, os.path.relpath(folder, root)))):
        return folder
    inside = os.path.join(os.path.normcase(real), "").startswith(os.path.join(os.path.normcase(base), ""))
    return os.path.normpath(os.path.join(root, os.path.relpath(real, base))) if inside else None


def _entry(root, path, now=None) -> dict:
    """The path (relative to `root`), size and SHA-256 of a file, as in a manifest. now: where it lies until it takes its
    name; then with its time, which it keeps when it is renamed (_not_named_yet)."""
    size, sha = _sha256_for_manifest(now or path)
    return {"path": Path(os.path.relpath(path, root)).as_posix(), "size": size, "sha256": sha,
            **({"mtime_ns": os.stat(long_path(now)).st_mtime_ns} if now else {})}


def again(what):
    """what(), up to three times more when it is refused: on Windows another program can hold a file for a moment."""
    for wait in (0.05, 0.2, 0.5):
        try:
            return what()
        except PermissionError:
            time.sleep(wait)
    return what()


def _add_notes(root, entries: list, setting: dict) -> None:
    """One line of JSON per call; the first line of the file is the head: the record and the run block of the manifest. One
    file per process, so that no two write into the same. A line starts with a line end: one that was cut off spoils no
    other. What cannot be written waits for the next call (a disk that is full for a moment)."""
    folder, run_id = os.path.join(root, NOTES_DIR), current_run()["run_id"]
    with _lock:
        mine = _notes.setdefault((run_id, root), {"waiting": [], "head": False, "path": os.path.join(
            folder, f"{run_id[:8]}_{uuid.uuid4().hex[:8]}.jsonl")})
        mine["waiting"].append({"files": entries})

        def write():
            os.makedirs(long_path(folder), exist_ok=True)
            with open(long_path(mine["path"]), "a", encoding="utf-8", newline="\n") as fh:
                lines = [] if mine["head"] and fh.tell() else [
                    {"record": record(setting["arm"], setting["step"]), "run": run_block()}]
                fh.writelines("\n" + json.dumps(line, ensure_ascii=False) for line in [*lines, *mine["waiting"]])
                fh.flush()
                if time.monotonic() - _synced[0] > 1:        # after a power cut the notes show which output did not
                    os.fsync(fh.fileno())                    # reach the disk; not for each of thousands of rows of a table
                    _synced[0] = time.monotonic()
        again(write)
        mine["head"] = True
        mine["waiting"].clear()


def _notes_in(folder, ending=".jsonl") -> list:
    """The names of the files with notes in the folder `_unfinished/` of an output folder."""
    try:
        return sorted(e.name for e in os.scandir(long_path(os.path.join(folder, NOTES_DIR)))
                      if e.name.endswith(ending) and e.is_file())
    except OSError:
        return []


def _read_notes(root, strict: bool = False) -> dict:
    """{run id: (head, {path: [entries]}, {file: its size})} of the runs that left notes in `root`: for each path the last
    entry of every process that noted it. A line that was cut off, or that is no list of files, is passed over. The files
    without a head that can be read have the run id None. A file that cannot be opened now is left for the next run (strict:
    OSError)."""
    runs = {}
    for name in _notes_in(root):
        path, head, last = os.path.join(root, NOTES_DIR, name), None, {}
        try:
            data = again(Path(long_path(path)).read_bytes)
        except OSError as err:
            if strict and os.path.lexists(long_path(path)):
                raise
            log.warning("%s cannot be read: %s", path, err)
            continue
        for line in data.decode("utf-8", "replace").split("\n"):
            with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError, RecursionError):
                doc = json.loads(line)
                if "run" in doc:
                    read = {"record": dict(doc["record"]), "run": dict(doc["run"])}
                    str(read["run"]["run_id"] + read["run"]["created_utc"])                   # both are text
                    head = read
                else:
                    last.update((e["path"], e) for e in doc["files"] if re.fullmatch("[0-9a-f]{64}", e["sha256"])
                                and int(e["size"]) >= 0 and not re.match(r"(.*/)?\.\.(/|$)|/|[A-Za-z]:", e["path"]))
        _, files, sizes = runs.setdefault(head and head["run"]["run_id"], (head, {}, {}))
        sizes[name] = len(data)
        for path, e in last.items():
            files.setdefault(path, []).append(e)
    return runs


def _delete_notes(root, run_id, sizes=None) -> None:
    """Delete the notes of a run (all its processes), and the folder when it is empty. sizes: only the files that still have
    the size that they had when they were read ({file: size}); a run that goes on can have added to them."""
    folder = os.path.join(root, NOTES_DIR)
    for name in _notes_in(root) if sizes is None else sizes:
        path = long_path(os.path.join(folder, name))
        try:
            if name.startswith(run_id[:8] + "_") if sizes is None else os.path.getsize(path) == sizes[name]:
                again(lambda path=path: os.remove(path))
        except FileNotFoundError:
            pass
        except OSError as err:
            log.warning("%s could not be deleted: %s", os.path.join(folder, name), err)
    with contextlib.suppress(OSError):
        os.rmdir(long_path(folder))


def list_stopped_runs(root) -> list:
    """Write the manifest of every run that left notes in the output folder `root` (note_finished): it was stopped, and what
    it had finished is in no manifest, or a manifest lists the file that it replaced. Returns [(manifest, number of
    files)], the runs in the order in which they began. The manifest has the record and the run block of the stopped run,
    the files with the SHA-256 that they had when it finished them, "stopped": true, and "listed_utc", the start of the run
    that writes it: the clock can have been set back since the stopped run began, and what a run made after this manifest
    was written is newer. The notes are deleted then. (A run that has not ended and goes on in another process loses
    nothing: it lists all its files itself at its end.)"""
    out = []
    try:
        runs, ended, later = _read_notes(root), set(), {}
        for name in runs.pop(None, (None, {}, {}))[2]:       # nothing says whose they are, so they are only put away
            aside = Path(root) / "_superseded" / name
            with contextlib.suppress(OSError):
                os.makedirs(long_path(aside.parent), exist_ok=True)
                again(lambda to=aside: os.replace(long_path(os.path.join(root, NOTES_DIR, to.name)), long_path(to)))
                log.warning("the notes of a run that was stopped cannot be read: they are now %s", aside)
        for m in [Path(root) / MANIFEST_NAME, *manifests_below(Path(root) / "_superseded")] if runs else ():
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):     # none, or no manifest
                doc = manifest_entries(m)[0]
                run = doc.get("run") or doc["record"]                         # in "record" up to 1.1.0
                if not doc.get("stopped"):                                    # this run has written its manifest, and only
                    ended.add(run["run_id"])                                  # its notes were not deleted
                created = min(run["created_utc"], doc.get("listed_utc") or run["created_utc"])      # as _listed_as_files
                for e in doc["files"]:
                    later[e["path"]] = max(later.get(e["path"], ""), created)
        for run_id, (head, files, sizes) in sorted(runs.items(), key=lambda r: r[1][0]["run"]["created_utc"]):
            # a run of 1.3.1 or earlier does not look for notes: what it made again after the stopped one, it lists itself
            files = {rel: noted for rel, noted in files.items() if later.get(rel, "") <= head["run"]["created_utc"]}
            if files and run_id not in ended:
                last, listed = {rel: _last_note(root, noted) for rel, noted in sorted(files.items())}, []
                entries = [{"path": rel, "size": e["size"], "sha256": e["sha256"], "class": output_class(rel), "embedded": None}
                           for rel, e in last.items() if not _not_named_yet(root, rel, e, listed)]
                if entries:
                    out.append((_put_manifest(root, entries, head["record"], head["run"], stopped=True,
                                              listed_utc=current_run()["created_utc"]), len(entries)))
            _delete_notes(root, run_id, sizes)
        _delete_notes(root, "", {})                          # the folder, when nothing is left in it
    except Exception as err:                      # what no manifest lists is counted by `improc verify`
        log.warning("the finished files of a run that was stopped are not listed in %s: %s: %s", root, type(err).__name__, err)
        print(f"improc: the finished files of a run that was stopped are not listed in {root}: {type(err).__name__}: {err}",
              file=sys.stderr)
    return out


def _last_note(root, noted: list) -> dict:
    """Of the entries of one path, each of another process, the one that fits the file, or the last: the order of their notes
    is not known."""
    if len({e["sha256"] for e in noted}) > 1:
        with contextlib.suppress(OSError):
            sha = _sha256_for_manifest(os.path.join(root, noted[0]["path"]))[1]
            return next((e for e in noted if e["sha256"] == sha), noted[-1])
    return noted[-1]


def _not_named_yet(root, rel: str, entry: dict, listed: list) -> bool:
    """Whether a run was stopped after it had noted this file and before the file took its name (written_whole): what lies under
    the name is still the file of an earlier run, as a manifest lists it. Then the note is of no file, and the earlier
    manifest holds. listed: what the manifests in `root` list, read once, when it is needed."""
    if "mtime_ns" not in entry:                          # noted when it had its name
        return False
    path = os.path.join(root, rel)
    try:
        st = os.stat(long_path(path))
        if st.st_mtime_ns == entry["mtime_ns"]:          # it has its name
            return False
        if not listed:
            listed.append(_listed_as_files(root))
        old = listed[0].get(os.path.normcase(os.path.abspath(path)))
        return bool(old) and st.st_size == old["size"] and _sha256_for_manifest(path)[1] == old["sha256"] != entry["sha256"]
    except (OSError, KeyError):
        return False


def _plain(*paths) -> tuple:
    """Absolute paths without the prefix of a long path on Windows."""
    return tuple(os.path.abspath(re.sub(r"^\\\\\?\\(UNC\\)?", lambda m: "\\\\" if m.group(1) else "", str(p)))
                 for p in paths)


def hand_over_digests() -> dict:
    """What this process kept for the process that writes the manifest of the same run (a worker process hands it to the
    process that started it): the run id; per file that file_sha256_remembered hashed, the state the file had then and its
    SHA-256; the files that were moved aside (note_moved); and those that were taken as done (note_kept, with lists of
    files). It is handed over once: none is kept here."""
    with _lock:
        files = [[key, list(state), sha] for key, (state, sha) in _hashed.items()]
        moved, kept = [list(m) for m in _moved], [list(k) for k in _kept]
        _hashed.clear()
        _moved.clear()
        _kept.clear()
    return {"run_id": current_run()["run_id"], "files": files, "moved": moved, "kept": kept}


def take_digests(handed) -> int:
    """Take digests, and the files moved aside or taken as done, from hand_over_digests() of another process; returns how
    many digests were taken.

    Nothing is taken unless the run id is the id of the run of this process: a digest of another run is not used.
    A digest is taken only if the file has, now, the state it had when it was hashed; write_manifest checks the
    state once more and hashes the file itself if it has changed (_sha256_for_manifest). So a digest is used only
    for the bytes it was computed from, in the run that computed it."""
    try:
        if handed["run_id"] != current_run()["run_id"]:
            return 0
        files, moved = list(handed["files"]), [(str(path), str(to)) for path, to in handed.get("moved", ())]
        kept = [(list(last), [list(f) for f in others]) for last, others in handed.get("kept", ())]
    except (KeyError, TypeError, ValueError):
        return 0
    with _lock:
        _moved.extend(moved)
        _kept.extend(kept)
    n = 0
    for item in files:
        try:
            key, state, sha = item
            key, state = os.path.normcase(os.path.abspath(str(key))), tuple(int(x) for x in state)
            if not (isinstance(sha, str) and len(sha) == 64) or _file_state(key) != state:
                continue
        except (OSError, TypeError, ValueError):
            continue
        with _lock:
            _hashed[key] = (state, sha)
        n += 1
    return n


def _sha256_for_manifest(path) -> tuple:
    """(size, SHA-256) of a file for a manifest: the digest kept by file_sha256_remembered if the file still has
    the state it had then, else a new hash of the file."""
    key = os.path.normcase(os.path.abspath(str(path)))
    with _lock:
        kept = _hashed.get(key)
    try:
        state = _file_state(key)
    except OSError:
        state = None
    if kept is not None and state is not None and kept[0] == state:
        return state[0], kept[1]
    return os.path.getsize(long_path(path)), file_sha256_remembered(path)


def _atomic_write(path, data: bytes) -> None:
    tmp = temporary_name(path)
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        again(lambda: os.replace(tmp, long_path(path)))
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def _skipped(rel_parts) -> bool:
    name = rel_parts[-1]
    return (any(p in SKIP_DIRS for p in rel_parts[:-1]) or name == MANIFEST_NAME
            or (name.startswith(".") and name.endswith(".tmp")))


def snapshot(folder, notes=None) -> dict:
    """relative posix path -> (size, mtime_ns) of every file below folder (empty if absent); the folders SKIP_DIRS and the
    manifest itself are not included. notes: a list that gets the folders in which a run left notes (note_finished)."""
    folder = Path(folder)
    out = {}
    if not folder.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(folder):
        if notes is not None and NOTES_DIR in dirnames and _notes_in(dirpath):
            notes.append(dirpath)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            p = Path(dirpath) / f
            rel = p.relative_to(folder)
            if _skipped(rel.parts):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            out[rel.as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def changed_files(folder, before: dict) -> list[Path]:
    """Files below folder that are new or changed (size or mtime) since the snapshot `before`."""
    after = snapshot(folder)
    return [Path(folder) / k for k in sorted(after) if before.get(k) != after[k]]


def _embed_status_by_path() -> dict:
    out = {}
    for e in EMBED_LOG:
        if e["format"] in ("png", "tiff", "pdf"):
            out[os.path.normcase(e["path"])] = f'{e["format"]}: {e["status"]}' + (f' ({e["detail"]})' if e["detail"] else "")
    return out


def output_class(rel_path) -> str:
    """"data" or "run-record" for a path relative to an output folder (see RUN_RECORD_PATTERNS)."""
    rel = Path(str(rel_path)).as_posix()
    name = rel.rsplit("/", 1)[-1]
    return RUN_RECORD if any(fnmatch.fnmatchcase(name, pat) or fnmatch.fnmatchcase(rel, pat)
                             for pat in RUN_RECORD_PATTERNS) else DATA


CLASS_TEXT = {DATA: "must match this manifest; the same bytes in two runs of this version on the same source with "
                    "the same settings only when both runs were made with --identical-bytes",
              RUN_RECORD: "describes the run (log, clock time, duration, folders or command line); expected to "
                          "differ between runs, and may be rewritten by a later command in the same folder"}


def write_manifest(output_dir, files, rec: dict, run: dict | None = None, moved=(), earlier=None, as_noted=None, step_status=None) -> Path:
    """Write <output_dir>/improc_manifest.json: the record, the run block (run_record() and identical_bytes,
    whether the run asked for identical bytes; `run` given: that) and, for every file, its path relative to
    output_dir (posix separators), size in bytes, SHA-256 of the bytes on disk now, class (output_class) and
    the embedding outcome when the file was written in this process. A file that this run has already hashed
    with file_sha256_remembered, and that still has the size, times and file number it had then, is not read a
    second time: its entry holds that digest. "moved_aside" lists the files that the run moved to `_superseded/`
    (`moved`: (path, new path)), in the order of the moves: such a file is no longer where an earlier manifest lists it.
    "from_earlier_runs" names those of the files that this run did not write (`earlier`: {path: (size, SHA-256)};
    note_kept). as_noted: {file: (size, SHA-256)} of files that are listed with these values and not as they are now. step_status: how the steps ended ("step_status").

    Files outside output_dir are refused (ValueError): an absolute path could carry a user name. A
    previous manifest is moved to <output_dir>/_superseded/<UTC>_<random>__improc_manifest.json
    (never deleted). Written atomically; the manifest does not list itself."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = os.path.normcase(os.path.abspath(out))
    status = _embed_status_by_path()
    entries, seen, not_mine = [], set(), []
    earlier, as_noted = earlier or {}, as_noted or {}
    for f in [*files, *sorted(earlier)]:
        p = os.path.abspath(str(f))
        if os.path.commonpath([os.path.normcase(p), base]) != base:
            raise ValueError(f"{f} is not inside {output_dir}")
        rel = Path(os.path.relpath(p, out)).as_posix()
        if rel in seen or Path(rel).name == MANIFEST_NAME:
            continue
        seen.add(rel)
        if f in earlier:
            not_mine.append(rel)
        size, sha = earlier.get(f) or as_noted.get(f) or _sha256_for_manifest(p)
        entries.append({"path": rel, "size": size, "sha256": sha,
                        "class": output_class(rel), "embedded": status.get(os.path.normcase(p))})
    entries.sort(key=lambda e: e["path"])
    aside = []
    for pair in moved:
        if any(os.path.commonpath([os.path.normcase(os.path.abspath(p)), base]) != base for p in pair):
            raise ValueError(f"{pair[0]} or the place it was moved to is not inside {output_dir}")
        aside.append(dict(zip(("path", "to"), (Path(os.path.relpath(p, out)).as_posix() for p in pair))))
    return _put_manifest(out, entries, rec, run if run is not None else run_block(), aside, not_mine,
                         **({"step_status": step_status} if step_status else {}))


def _put_manifest(out, entries: list, rec: dict, run: dict, aside=(), not_mine=(), **more) -> Path:
    """The manifest of these entries in the folder `out`; see write_manifest."""
    same = run["identical_bytes"] if "identical_bytes" in run else identical_bytes()
    statement = ("Provenance is written to metadata and to this manifest only. Pixel data and table values are "
                 "never modified. Nothing is sent over a network. " +
                 ("This run asked for identical bytes: the record embedded in files holds no run id, time or install "
                  "id; those are in 'run' here, and a file is tied to this run by its SHA-256." if same else
                  "The record embedded in files carries the run keys of 'run' here; a file is also tied to this "
                  "run by its SHA-256."))
    doc = {"manifest_schema": MANIFEST_SCHEMA, "record": {k: rec.get(k) for k in _keys(rec)},
           "run": {**{k: run.get(k) for k in RUN_KEYS}, **{k: run[k] for k in ("settings_sha256",) if run.get(k)},
                   "identical_bytes": bool(same)}, **more,
           "hash_algorithm": "sha256", "n_files": len(entries),
           "classes": dict(CLASS_TEXT), "files": entries, "moved_aside": list(aside),
           "from_earlier_runs": sorted(not_mine),
           "embedding_enabled": embedding_enabled(),
           "statement": statement}
    out = Path(out)
    target = out / MANIFEST_NAME
    doc["replaces"] = _newest_superseded(out)     # a step can have moved the last one there itself
    if target.exists():
        sup = out / "_superseded"
        sup.mkdir(exist_ok=True)
        old = sup / f"{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}__{MANIFEST_NAME}"
        again(lambda: os.replace(long_path(target), long_path(old)))
        doc["replaces"] = f"_superseded/{old.name}"
    _atomic_write(target, (json.dumps(doc, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return target


def _newest_superseded(out: Path) -> str:
    """The manifest before the present one in the folder `out`, as `_superseded/...` ("" when there is none): the names of the files
    and folders in `_superseded/` begin with the UTC time at which a run moved them there."""
    names = [m.relative_to(out).as_posix() for m in manifests_below(out / "_superseded") if manifest_base(m) == out]
    return max(names, key=lambda n: (n.split("/")[1][:16], n), default="")


def manifests_gone(manifests) -> list[Path]:
    """The manifests of earlier runs that these manifests name as the one that they replaced ("replaces", since 1.4.1) and that are not
    there: `_superseded/` was deleted, or not copied with the folder. What only they list cannot be checked."""
    gone = []
    for m in manifests:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            name = json.loads(Path(long_path(m)).read_text(encoding="utf-8")).get("replaces")
            if name and not os.path.isfile(long_path(p := manifest_base(m) / name)):
                gone.append(p)
    return sorted(set(gone))


def manifests_below(folder, strict: bool = False) -> list[Path]:
    """Every manifest in a folder and in the folders below it, sorted by path, whatever the length of a path (long_path).
    A folder that cannot be read is passed over (strict: OSError), and so is a link to a folder."""
    found, todo = [], [os.fspath(folder)]
    while todo:
        here = todo.pop()
        with contextlib.suppress(FileNotFoundError if strict else OSError), os.scandir(long_path(here)) as entries:
            for e in entries:
                if e.is_dir(follow_symlinks=False):
                    todo.append(os.path.join(here, e.name))
                elif os.path.normcase(e.name).endswith(MANIFEST_NAME) and e.is_file():
                    found.append(Path(here) / e.name)
    return sorted(found)


def files_in_no_manifest(folder, manifests, notes=None, marks=None, links=None) -> list[Path]:
    """The files below `folder` that none of these manifests lists: what a run made that was stopped, or what somebody put
    there. Not looked at: manifests, the folders SKIP_DIRS and temporary files, which no manifest lists, and the files that
    Windows and macOS put into a folder to show it. None for a folder inside `_superseded/`. notes: a list that gets the
    folders in which a run left notes (note_finished). marks: a list that gets (folder, step) of each step of vEmProc or SEmProc that
    began there and did not finish (emproc.outputs.begin; since 1.5). links: a list that gets the links to folders: they are not
    followed, so what lies behind one is in no list (known issue 472)."""
    def key(f):
        return os.path.normcase(os.path.abspath(f))
    listed = {key(os.path.join(manifest_base(m), e["path"])) for m in manifests for e in manifest_entries(m)[1]}
    inside = os.path.join(key(folder), "")
    if any(not os.path.join(key(manifest_base(m)), "").startswith(inside) for m in manifests):
        return []
    out, todo = [], [os.fspath(folder)]
    while todo:
        here = todo.pop()
        with contextlib.suppress(OSError), os.scandir(long_path(here)) as entries:
            for e in entries:
                p = os.path.join(here, e.name)
                if e.is_dir(follow_symlinks=False):
                    if e.name not in SKIP_DIRS:
                        todo.append(p)
                    elif e.name == NOTES_DIR:
                        if notes is not None and _notes_in(here):
                            notes.append(Path(here))
                        if marks is not None:
                            marks += [(Path(here), name[:-len(".txt")]) for name in _notes_in(here, ".txt")]
                elif links is not None and e.is_symlink() and e.is_dir():
                    links.append(Path(p))
                elif not (_skipped((e.name,)) or e.name.lower() in SYSTEM_FILES or key(p) in listed) and e.is_file():
                    out.append(Path(p))
    return sorted(out)


def manifest_base(path) -> Path:
    """The folder that the paths of a manifest are relative to.

    A manifest lists paths relative to the output folder it was written in. When a later run replaces it, the
    earlier manifest is moved into a `_superseded` folder of that output folder (as
    `_superseded/<UTC>_<random>__improc_manifest.json`, or by a pipeline's own housekeeping as
    `_superseded/<UTC>/improc_manifest.json`). For such a file the base is the folder that holds `_superseded`,
    not the folder the file now lies in."""
    path = Path(path)
    if path.parent.name == "_superseded":
        return path.parent.parent
    if path.parent.parent.name == "_superseded" and re.match(r"\d{8}T\d{6}Z", path.parent.name):       # <UTC>, and not an output folder that somebody put there
        return path.parent.parent.parent
    return path.parent


def check_manifest(path, base=None) -> list[dict]:
    """Every file listed in a manifest, re-hashed: [{"path", "class", "status", "expected"}], status "same", "changed" or
    "missing"; expected is True for a changed file of RUN_RECORDS_REWRITTEN that is not empty. class is the one recorded in the manifest; a manifest written before 1.2.0 has none, and
    output_class() of the path is used.

    base: the folder the listed paths are relative to; None = manifest_base(path), which also resolves a
    manifest that has been moved to `_superseded` (before 1.1.0 every file of such a manifest was reported as missing).
    A file that a later run has replaced is reported as changed: it is no longer the file that this run wrote.
    Exception: a manifest archived as `_superseded/<UTC>/improc_manifest.json` lies beside copies of the tables
    of its run (lmproc copies them there before rewriting them); a listed file that has such a copy is checked
    against the copy, which is the file the earlier run wrote.
    Raises OSError or ValueError (json.JSONDecodeError, KeyError as ValueError) for an unreadable manifest, and
    ValueError for a manifest whose "files" is not a non-empty JSON array (an object, a string, null or []; [] is
    accepted from a run that only moved files aside, "moved_aside"): such a manifest lists nothing that could be
    checked, and ImProc never writes one (write_run_manifests writes no manifest for a folder that the run left as it
    was). Before this check, `{}`, `""` and `[]` were read as an empty list and `python -m improc verify` reported OK
    with 0 files checked."""
    path = Path(path)
    root = Path(base) if base is not None else manifest_base(path)
    archived = path.parent if base is None and path.parent.parent.name == "_superseded" and root != path.parent else None
    out = []
    for e in manifest_entries(path)[1]:
        p = root / e["path"]
        if archived is not None and os.path.isfile(long_path(archived / e["path"])):
            p = archived / e["path"]
        out.append(check_entry(p, e))
    return out


def manifest_entries(path) -> tuple[dict, list]:
    """(the manifest as read, its list of file entries). Raises as check_manifest() does for a file that cannot
    be read, is not a manifest, or lists no file. The list is empty for a run that only moved files ("moved_aside")."""
    path = Path(path)
    doc = json.loads(Path(long_path(path)).read_text(encoding="utf-8"))
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, list):
        raise ValueError(f"{path.name} is not an ImProc manifest (no list of files)")
    if not files and not doc.get("moved_aside"):
        raise ValueError(f"{path.name} lists no file: nothing to check (ImProc never writes an empty manifest)")
    return doc, files


def check_entry(file, entry: dict) -> dict:
    """One manifest entry compared with `file`: {"path", "class", "status", "expected"} as in check_manifest(). A file is a
    run-record only when its path says so to this version too: up to 1.4.0 a manifest gave that class to the tables of an image or a session with "_log_"
    in its name, and a changed one was not counted (known issue 140)."""
    p = long_path(file)                           # the folder can have been copied to a longer place
    if not os.path.isfile(p):
        st = "missing"
    elif os.path.getsize(p) != entry["size"] or file_sha256(p) != entry["sha256"]:
        st = "changed"
    else:
        st = "same"
    kind = output_class(entry["path"])
    kind = DATA if kind == DATA else entry.get("class") or kind
    name = Path(str(entry["path"])).name
    expected = (st == "changed" and kind == RUN_RECORD and os.path.getsize(p) > 0          # no command empties a file
                and any(fnmatch.fnmatchcase(name, pat) for pat in RUN_RECORDS_REWRITTEN))
    return {"path": entry["path"], "class": kind, "status": st, "expected": expected}


def verify_manifest(path, base=None) -> list[str]:
    """Problems found when re-hashing the files listed in a manifest ([] = every file matches), as
    "<path>: missing" or "<path>: changed" (see check_manifest).

    A changed run.log, source_hashes.csv or run_config.used.yaml (RUN_RECORDS_REWRITTEN) is not a problem: a later command in
    the same folder adds to it or writes it again. check_manifest() lists it. Every other changed file is one (since 1.4.1 also
    of class "run-record", such as <base>.conversion.json), and so is a missing or emptied file whatever its class."""
    return [f"{e['path']}: {e['status']}" for e in check_manifest(path, base)
            if e["status"] == "missing" or (e["status"] == "changed" and not e["expected"])]


def _innermost_first(roots) -> dict:
    """{output folder of a run: its real path}, each folder once, one that lies in another before that one. Two of them can have
    different spellings (a link, or a drive letter for a network path), so the real paths are compared."""
    real: dict = {}
    for r in roots:
        if r:
            path = os.path.realpath(str(r))
            real.setdefault(os.path.normcase(path), (str(r), path))
    return dict(real[path] for path in sorted(real, key=len, reverse=True))


def _spellings(roots) -> dict:
    """{output folder: its path and its real path}, both as _folders_in() compares them."""
    return {str(r): tuple(os.path.join(os.path.normcase(how(str(r))), "") for how in (os.path.abspath, os.path.realpath))
            for r in roots if r}


def _folders_in(root, spellings: dict) -> tuple:
    """Those of the output folders (_spellings) that lie in the folder `root`, one of them, relative to it: by their names, and by
    their real paths. A file whose relative path begins with one of them belongs to the manifest there."""
    return tuple({p[len(base):] for paths in spellings.values() for p, base in zip(paths, spellings[str(root)])
                  if p.startswith(base) and p != base})


def snapshot_roots(roots, arm: str | None = None, step: str | None = None) -> dict:
    """{normalised absolute root: snapshot(root)} for write_run_manifests(). Called once by a command, before it writes
    anything there. A run that was stopped in one of these folders, or in one below, gets its manifest first
    (list_stopped_runs). arm and step given, as for write_run_manifests(): this run notes what it finishes (note_finished)."""
    roots, notes, out = [os.path.abspath(str(r)) for r in roots if r], [], {}
    for r in roots:
        out[os.path.normcase(r)] = snapshot(r, notes)
    for folder in dict.fromkeys(notes):
        for manifest, n in list_stopped_runs(folder):
            print(f"provenance manifest: {manifest} (of a run that was stopped: the {n} file(s) that it had finished)", flush=True)
    if arm:
        setting = json.dumps({"roots": list(_innermost_first(roots).items()), "arm": arm, "step": step})
        if len(setting) <= MAX_SETTING:           # so that the worker processes have it too
            os.environ[ENV_RUN_NOTES] = setting
        else:                                     # one output folder for each of hundreds of sessions (`lmproc.qc avg-build`,
            _long_setting[:] = [setting]          # which has no worker process)
    return out


class ManifestRun(list):
    """The manifests written by write_run_manifests() (a list of paths), with `failed`: a list of
    (output root, reason) for every root whose manifest could not be written. Empty = no failure.
    `earlier`: {manifest: how many of its files an earlier run made} where there are any (note_kept)."""

    def __init__(self, written=(), failed=(), earlier=None):
        super().__init__(written)
        self.failed = list(failed)
        self.earlier = dict(earlier or {})

    def lines(self) -> list[str]:
        """What a command prints: one line per manifest."""
        return [f"provenance manifest: {m}" + (f" (also lists {self.earlier[m]} file(s) of a run that was stopped or wrote no "
                                               "manifest)" if m in self.earlier else "") for m in self]


def _spelled_below(root, real=None, folders=None):
    """A function that gives a path as `root` spells it, or None when it does not lie below `root`. The paths of a run come
    from its catalogue, `root` from its configuration: one can have another spelling (a link, or a drive letter for a network
    path). real: the real path of `root`, when it is known; folders: a dict that keeps the real paths of the folders of these
    files, for the next `root`."""
    base = os.path.join(os.path.abspath(str(root)), "")
    real, folders = os.path.join(real or os.path.realpath(base), ""), {} if folders is None else folders

    def spelled(p):
        if os.path.normcase(p).startswith(os.path.normcase(base)):
            return p
        d = os.path.dirname(p)
        if d not in folders:
            folders[d] = os.path.join(os.path.realpath(d), "")
        d = folders[d]
        return os.path.join(base, d[len(real):], os.path.basename(p)) \
            if os.path.normcase(d).startswith(os.path.normcase(real)) else None
    return spelled


def _below(root, moves, *known) -> list:
    """The (path, new path) of `moves` that lie below `root`, also under another spelling of the folder. known: as for
    _spelled_below()."""
    spelled = _spelled_below(root, *known)
    found = [tuple(spelled(p) for p in m) for m in moves]
    return [m for m in found if None not in m]


def _copy_in(folder, name: str, entry: dict, read: dict):
    """The file <UTC time>__<name> in the `_superseded/` folder `folder` that has the size and the SHA-256 of the manifest
    entry, or None. Several runs that were stopped can have left several: the newest need not be the listed one. read: what
    was read before (a folder can hold thousands of files, and each is asked for)."""
    if folder not in read:
        read[folder] = {}
        with contextlib.suppress(OSError):
            for f in sorted(os.listdir(long_path(folder)), reverse=True):
                if re.match(r"\d{8}T\d{6}Z(_\d+)?__", f):
                    read[folder].setdefault(f.partition("__")[2], []).append(os.path.join(folder, f))
    return next((copy for copy in read[folder].get(name, ()) if _is(copy, entry)), None)


def _listed_as_files(root, strict: bool = False, of_step: str | None = None, ever: bool = False) -> dict:
    """{path (normalised, absolute): its entry} of what the manifests in `root` list as files, without those that a later
    one says were moved aside. "steps" and "arms" in an entry: those of every manifest that lists the file; "created": when
    the run of the last one began. A manifest that cannot be read is passed over; strict: ValueError or OSError. of_step: only
    the manifests of this step. ever: also what was moved aside."""
    docs, made_by = [], {}
    for m in [Path(root) / MANIFEST_NAME, *manifests_below(Path(root) / "_superseded", strict)]:
        try:
            doc = manifest_entries(m)[0]
            names = [{os.path.normcase(os.path.abspath(os.path.join(str(root), e["path"]))): e for e in doc.get(k) or []}
                     for k in ("moved_aside", "files")]
            created = str((doc.get("run") or doc["record"])["created_utc"])            # in "record" up to 1.1.0
            created = min(created, str(doc.get("listed_utc") or created))              # of a stopped run (list_stopped_runs)
            step, arm = ((doc.get("record") or {}).get(k) for k in ("step", "arm"))
            if of_step not in (None, step):
                continue
            docs.append(((m.parent == Path(root), created, os.stat(long_path(m)).st_mtime_ns), *names))
            for k in names[1]:
                steps, arms = made_by.setdefault(k, (set(), set()))
                steps.add(step)
                arms.add(arm)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            if strict and os.path.lexists(long_path(m)):
                raise ValueError(f"{m} cannot be read: {type(err).__name__}: {err}") from err
    there: dict = {}
    for (_, created, _), moved, files in sorted(docs, key=lambda d: d[0]):             # the present manifest is the last one
        for k in () if ever else moved:
            there.pop(k, None)
        there.update({k: {**e, "created": created} for k, e in files.items()})
    return {k: {**e, "steps": made_by[k][0], "arms": made_by[k][1]} for k, e in there.items()}


def _listed_by_another(root, path, above: list, read: dict) -> dict:
    """The entry of a file in the manifests of another output folder, or {}: the innermost one between the file and `root` that
    lists it (`lmproc.qc avg-build` has an output folder in every session folder of LmProc), or else one of `above`, the output
    folders of this run that hold `root`. read: what was read before."""
    path = os.path.normcase(os.path.abspath(path))
    base, folder, folders = os.path.normcase(os.path.abspath(str(root))), os.path.dirname(path), []
    while len(folder) > len(base):
        folders.append(folder)
        folder = os.path.dirname(folder)
    for folder in [*folders, *above]:
        if folder not in read:
            read[folder] = _listed_as_files(folder)
        if path in read[folder]:
            return read[folder][path]
    return {}


def changed_since_listed(paths, *folders) -> list:
    """Those of the files that have other bytes than the last manifest in `folders` (output folders of the run) gives that lists
    them. More than one folder: a step can have run with the one and with the other as its output folder, and the manifest of
    the last run counts. A file that is not there, or that no such manifest lists, is not among them."""
    there = [p for p in paths if os.path.isfile(long_path(p))]
    listed = [_listed_as_files(f, ever=True) for f in dict.fromkeys(_plain(*folders))] if there else []
    entries = [(p, [d[k] for d in listed if k in d]) for p in there for k in [os.path.normcase(_plain(p)[0])]]
    last = [(p, [e for e in found if e["created"] == max(x["created"] for x in found)]) for p, found in entries if found]
    return [p for p, found in last if all(check_entry(p, e)["status"] == "changed" for e in found)]


def unreadable_manifest(folder) -> str:
    """Why a manifest of this output folder, present or superseded, cannot be read (the first one), or "". changed_since_listed
    passes such a manifest over, so that what only it lists cannot be compared: the caller says so."""
    try:
        _listed_as_files(folder, strict=True)
    except (OSError, ValueError) as err:
        return str(err)
    return ""


def listed_beginning(path, folder) -> int | None:
    """For a file to which rows are only added: its size in the last manifest in `folder` that lists it, when it is longer now
    and still begins with the very bytes that were listed; else None. What follows them, no manifest lists."""
    entry = _listed_as_files(_plain(folder)[0]).get(os.path.normcase(_plain(path)[0])) or {}
    try:
        with open(long_path(path), "rb") as fh:
            first, more = fh.read(entry["size"]), fh.read(1)
    except (OSError, KeyError):
        return None
    return entry["size"] if more and hashlib.sha256(first).hexdigest() == entry.get("sha256") else None


def _listed_anywhere(root) -> set:
    """The files (normalised, absolute) that a manifest lists which lies in `root`, below it or above it: `improc verify` of a
    folder reads them all, and output folders can lie inside each other. Those that a run noted (note_finished) too, and those
    that a run moved aside: when one is there again, nothing shows who put it there, and a file that was changed on the way
    would be listed as right (KNOWN_ISSUES 114). Raises OSError or ValueError when one of them cannot be read: then nothing
    shows that a file is in none."""
    base = Path(os.path.abspath(str(root)))
    folders = {base, *(f for f in base.parents
                       if any(os.path.lexists(long_path(f / n)) for n in (MANIFEST_NAME, "_superseded", NOTES_DIR)))}
    folders |= {manifest_base(m) for m in manifests_below(base, strict=True)}
    snapshot(base, notes := [])
    out = set()
    for f in folders | {Path(n) for n in notes}:
        out.update(_listed_as_files(f, strict=True, ever=True))
        out.update(os.path.normcase(os.path.abspath(f / rel)) for _, files, _ in _read_notes(f, strict=True).values() for rel in files)
    return out


def _in_no_manifest(root, kept: list, usable, listed) -> dict:
    """{path: (size, SHA-256)} of the files of `kept` (note_kept) in `root` that no manifest lists, for the groups of which no
    manifest lists the file that was written last. usable(path): the path as `root` spells it, or None for a file that the
    manifest of `root` cannot list; listed(): what the manifests in `root` list, a first, quick answer."""
    def key(f):
        return os.path.normcase(os.path.abspath(f))
    groups = [(p, last, files) for last, files in kept for p in [usable(last[0])] if p]
    groups = [g for g in groups if key(g[0]) not in listed()] if groups else []
    if not groups:
        return {}
    known, out = _listed_anywhere(root), {}
    for p, last, files in groups:
        if key(p) in known:
            continue
        try:
            group = [last, *([_known(f) for f in files()] if callable(files) else files)]
        except Exception as err:                  # such a file is left out, not the manifest: `improc verify` counts it
            log.warning("the files of %s are not listed for an earlier run: %s: %s", last[0], type(err).__name__, err)
            continue
        for f, size, sha in group:
            p = usable(f)
            if p and key(p) not in known:
                try:
                    out[p] = (size, sha) if sha else _sha256_for_manifest(p)
                except OSError as err:
                    log.warning("%s is not listed for an earlier run: %s: %s", p, type(err).__name__, err)
    return out


def _changed_meanwhile(root, files: list, was: dict, noted: dict, moved: list, not_ours, listed, ever_listed, by_another, arm: str) -> tuple:
    """What something else changed while this run went on, of the `files` that are new or changed in `root`; was: what lay
    there when it began (snapshot); noted: what it had noted there ({path: [entries]}, _read_notes).
      - {file: (size, SHA-256)} as this run had made it, of a file that has other bytes than it noted when the file had its
        name ("mtime_ns" is in the other notes: a name can be refused), or that is gone, unless this run moved that very file
        aside: a copy with the same bytes that lay there when it began is another one;
      - the files with data that a manifest lists with other bytes, or listed before a run moved them aside, that this run neither noted nor moved aside, and that it
        does not write without a note or a move: not_ours(path, steps), see write_run_manifests; also those that only a
        manifest in another output folder lists (by_another: _listed_by_another), and those that another arm made there;
      - of all these files, those that have the very bytes that are listed: only the time is another, the run did not make
        them. A file that this very step made in another output folder can be of this run, with the same bytes as before;
      - {file: (size, SHA-256)} of the files that have the bytes that this run noted. The manifest lists these values: a file
        that is changed between this comparison and the writing of the manifest was listed as right."""
    def key(f):
        return os.path.normcase(os.path.abspath(f))
    mine, as_noted, strange, aside = {os.path.normcase(rel): entries for rel, entries in noted.items()}, {}, [], {}
    elsewhere, right = [], {}
    for path, to in moved:
        aside.setdefault(key(path), []).append(to)
    for f in files:
        rel, k = Path(os.path.relpath(f, root)).as_posix(), key(f)
        entries = mine.get(os.path.normcase(rel), ())
        if entries:
            now = _sha256_for_manifest(f)
            if now[1] in {e["sha256"] for e in entries}:
                right[f] = now
                continue
        named = [e for e in entries if "mtime_ns" not in e]
        if named:
            as_noted[f] = (named[-1]["size"], named[-1]["sha256"])
            continue
        if k in aside or output_class(rel) != DATA:
            continue
        entry = ever_listed().get(k) if not_ours and rel in was else None
        if entry and not_ours(rel, entry["steps"]):
            (elsewhere if _sha256_for_manifest(f)[1] == entry.get("sha256") else strange).append(f)
            continue
        entry = by_another(f)
        if entry and (arm not in entry["arms"] or (not_ours and not_ours(rel, entry["steps"]))):
            if _sha256_for_manifest(f)[1] != entry.get("sha256"):
                strange.append(f)
            elif k not in listed():
                elsewhere.append(f)
    for rel, entries in noted.items():
        f, named = Path(root) / rel, [e for e in entries if "mtime_ns" not in e]
        if named and not os.path.lexists(long_path(f)):
            at_first = {os.path.normcase(x): state for x, state in was.items()}.get(os.path.normcase(rel)) if key(f) in aside else None
            if not any(_is(to, named[-1]) and _state(to) != at_first for to in aside.get(key(f), ())):
                as_noted[f] = (named[-1]["size"], named[-1]["sha256"])
    return as_noted, strange, elsewhere, right


def _state(path) -> tuple:
    """(size, time) of a file, as in snapshot(): it keeps them when it is moved."""
    st = os.stat(long_path(path))
    return st.st_size, st.st_mtime_ns


def _is(path, entry: dict) -> bool:
    """Whether the file has the size and the SHA-256 of the entry of a manifest."""
    try:
        return os.path.getsize(long_path(path)) == entry.get("size") and file_sha256(long_path(path)) == entry.get("sha256")
    except OSError:
        return False


def write_run_manifests(roots, before: dict, arm: str, step: str, not_ours=None, status=None) -> ManifestRun:
    """Write one manifest per output root, listing the files the run created or changed there.

    roots: folders; before: snapshot_roots(roots) taken when the run started. A root that does not
    exist, or in which the run neither made or changed a file nor moved one to `_superseded/` (note_moved; or found one
    there that a stopped run had moved, note_absent; or took a file as done that no manifest lists, note_kept), gets no
    manifest. Nested roots: a file is listed only in the innermost root that contains it. A manifest that cannot be
    written is reported on stderr, logged and returned in `.failed`; the caller decides the exit code (the command
    lines of ImProc end such a run with exit code 1 since 1.2.0). The notes of the run (note_finished) are deleted in every
    root whose manifest was written, or needed none.

    A file that something else changed, damaged or deleted after this run had finished it is listed as this run had made it, so
    that `improc verify` gives it as CHANGED or MISSING. A file of an earlier run that was changed while this one went on is
    left out, and stays CHANGED against the manifest that lists it. Both are said on stderr. For the second, the caller knows
    which files it writes: not_ours(path relative to the root, steps of all manifests that list the file) is true for a file
    that this run does not write, or that it notes or moves aside whenever it does. Every other file whose size or time
    changed during the run is listed as it is at the end. Below a root another command can have its output folder, with its own
    manifests (`lmproc.qc avg-build` in every session folder): a file that is listed only there, as one of another step, and has
    the bytes that are listed, is not listed here too.

    status: {root: how the steps ended, a word or {step: word}}, for "step_status" of the manifest (since 1.5): the tables of a step that
    FAILED can be those of an earlier run, or hold only a part."""
    rec = record(arm, step)
    run = run_block()
    with _lock:
        all_moved, all_absent, all_kept = list(_moved), list(_absent), list(_kept)
    statuses = {os.path.normcase(os.path.abspath(r)): s for r, s in (status or {}).items()}
    os.environ.pop(ENV_RUN_NOTES, None)           # nothing is finished after this
    _long_setting.clear()
    written, failed, earlier, read, resolved, lists, spellings = [], [], {}, {}, {}, {}, _spellings(roots)
    for name, real in _innermost_first(roots).items():
        root = Path(name)
        k = os.path.normcase(os.path.abspath(name))
        try:
            inner = _folders_in(name, spellings)

            def here(f):
                return not inner or not os.path.normcase(os.path.relpath(f, root)).startswith(inner)
            now, was = snapshot(root), before.get(k, {})
            files = [f for f in (Path(root) / x for x in sorted(now) if was.get(x) != now[x]) if here(f)]
            moved, absent = ([m for m in _below(root, t, real, resolved) if here(m[0])] for t in (all_moved, all_absent))

            def listed():                         # what the manifests in this folder list: read once, when it is needed
                if k not in lists:
                    lists[k] = _listed_as_files(root)
                return lists[k]

            def ever_listed():                    # with what was moved aside: a file that was put back (KNOWN_ISSUES 114)
                if (k, "ever") not in lists:
                    lists[k, "ever"] = _listed_as_files(root, ever=True)
                return lists[k, "ever"]

            above = [os.path.dirname(p) for p, _ in spellings.values() if k.startswith(p)]

            def by_another(f):
                return _listed_by_another(root, f, sorted(above, key=len, reverse=True), lists)
            own = {os.path.normcase(m[0]) for m in moved}
            for path, to in dict.fromkeys(absent):                              # what this run did not move itself, once
                entry = None if os.path.normcase(path) in own else listed().get(os.path.normcase(path))
                copy = entry and not os.path.lexists(path) and _copy_in(os.path.dirname(to), os.path.basename(path), entry, read)
                if copy:
                    moved.append((path, copy))
            left: dict = {}
            if all_kept:                          # of what `snapshot` finds: not what lies behind a link to a folder
                mine = {os.path.normcase(os.path.abspath(f)) for f in files}
                seen = {os.path.normcase(os.path.abspath(Path(root) / x)) for x in now} - mine
                spelled = _spelled_below(root, real, resolved)

                def usable(f):
                    p = spelled(f)
                    return p if p and here(p) and os.path.normcase(p) in seen else None
                try:
                    left = _in_no_manifest(root, all_kept, usable, listed)
                except Exception as err:          # the manifest is written without them; `improc verify` counts them
                    log.warning("the files of an earlier run that this one took as done are not listed in %s, although a "
                                "manifest may lack them: %s: %s", root, type(err).__name__, err)
            noted = _read_notes(root).get(run["run_id"], (None, {}))[1]
            with _lock:                           # and what this process could not write (_add_notes)
                waiting = [e for (run_id, folder), n in _notes.items() if run_id == run["run_id"] and os.path.normcase(folder) == k
                           for line in n["waiting"] for e in line["files"]]
            for e in waiting:
                noted.setdefault(e["path"], []).append(e)
            as_noted, strange, elsewhere, right = _changed_meanwhile(root, files, was, noted, moved, not_ours, listed, ever_listed,
                                                                      by_another, arm)
            there, left_out = set(files), {*strange, *elsewhere}
            gone = {f for f in as_noted if f not in there}
            files = [f for f in files if f not in left_out] + sorted(gone)
            for f in [*as_noted, *strange]:
                print(f"improc: WARNING: {f} was {'deleted' if f in gone else 'changed'} by something else "
                      + ("after this run had finished it" if f in as_noted else "while this run went on")
                      + f"; `improc verify` gives it as {'MISSING' if f in gone else 'CHANGED'}", file=sys.stderr)
            if files or moved or left:
                written.append(write_manifest(root, files, rec, run, moved, left, {**right, **as_noted},
                                              statuses.get(k)))
                if left:
                    earlier[written[-1]] = len(left)
            _delete_notes(root, run["run_id"])
        except Exception as err:
            why = f"{type(err).__name__}: {err}"
            failed.append((root, why))
            log.warning("manifest for %s not written: %s", root, why)
            print(f"improc: manifest for {root} not written: {why}", file=sys.stderr)
    return ManifestRun(written, failed, earlier)


# ---------------------------------------------------------------------------------------------
# what is recorded (python -m improc provenance --explain; docs/PROVENANCE.md)
# ---------------------------------------------------------------------------------------------
EXPLAIN = f"""ImProc provenance record (schema {SCHEMA})

Recorded in the record, which is embedded in PNG, OME-TIFF and PDF outputs and written to every manifest.
These values are the same in two runs of one version:
  tool           "{TOOL}"
  version        ImProc version ({__version__})
  arm            lmproc, vem or sem
  step           the pipeline step that wrote the file (manifest: the requested steps)
  author         "{AUTHOR}"
  orcid          "{ORCID}"
  citation       how to cite ImProc
  repository     "{REPOSITORY}"
  license        "{LICENSE}"
  schema         "{SCHEMA}"
  conversion_id  (conversions only) SHA-256 of the source's SHA-256 (of every file of a source made of several,
                 such as a Hitachi micrograph with its text file), the series and the version

Recorded in the run block of every manifest and, by default, also at the end of the embedded record:
  run_id         random UUID4, new for every command-line run
  install_id     random UUID4 created on first use, stored in the file "{INSTALL_FILE}" in the
                 per-user configuration folder; reset with: python -m improc provenance --reset
  created_utc    start time of the run, ISO 8601, UTC
  config_sha256  SHA-256 of the configuration file bytes (null if none)
With --identical-bytes (or {ENV_IDENTICAL_BYTES}=1) these four are left out of the embedded record (kept in the
manifest), so that two runs on the same source with the same settings write the same bytes. The manifest's run
block also says whether the run asked for identical bytes (identical_bytes), and holds settings_sha256: the
SHA-256 of all settings of the run (the configuration as used, with its default values and the analysis
settings of the file that it names, and the options of the command line; since 1.4.1).

Where it is written:
  {MANIFEST_NAME} in each output folder of a run: the record, the run block, and path (relative),
  size, SHA-256 and class ("data" or "run-record") of every file the run created or changed there
  (all formats, CSV and JSON included), and the files it moved to _superseded/ (moved_aside). A file is
  tied to its run by its SHA-256. A run that was stopped leaves notes of the files that it had finished
  (folder {NOTES_DIR}/); the next run writes its manifest from them ("stopped": true). Finished files of an
  earlier run that no manifest lists are listed too when the run takes them as done (from_earlier_runs).
  Also in the manifest: manifest_schema ("{MANIFEST_SCHEMA}"), record, run, hash_algorithm (sha256),
  n_files (how many files are listed), classes (what "data" and "run-record" mean), files, and for each file
  embedded (whether the record is in the file, or why not); embedding_enabled (whether embedding was on),
  statement (the above in two sentences), replaces (the manifest of the run before, now in _superseded/; since 1.4.1),
  of vEmProc and SEmProc step_status (how each step of the run ended; since 1.5: the tables of a step that failed or did
  not finish can be incomplete) and, of a stopped run, listed_utc (when its manifest was written).
  PNG: iTXt chunk "{PNG_KEYWORD}". OME-TIFF: OME-XML MapAnnotation, Namespace "{SCHEMA}".
  PDF: document information key {PDF_INFO_KEY} and XMP (incremental update).
  Check a delivered folder: python -m improc verify <manifest or folder>

NOT recorded, ever:
  host name, user name, MAC address, machine id, hardware identifiers, IP address, absolute file
  paths (the manifest holds paths relative to its own folder only), file contents, data values.

Never done:
  pixel data and table values are not modified; the record is never sent over a network (no telemetry,
  no check-in, no update check). Embedding can be switched off with IMPROC_EMBED=0; the manifest
  is written regardless. If a manifest cannot be written (for example a read-only folder), the reason
  is printed and the run ends with exit code 1. Details: docs/PROVENANCE.md
"""
