# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.cli -- command line of the shared ImProc tools (`python -m improc`).

Usage (repository root, any ImProc environment)
    python -m improc provenance --show          print the install id, where it is stored, whether
                                                embedding is on, and an example record
    python -m improc provenance --explain       print what the record holds and what it never holds
    python -m improc provenance --reset         issue a new random install id (asks for "yes")
    python -m improc provenance --reset --yes   same, without the question (scripts)
    python -m improc templates --list           list the configuration templates and where each is read from
    python -m improc templates <name> --out <file or folder>
                                                copy a template to start a configuration (improc.resources);
                                                refused if the file exists or lies inside the code folder
    python -m improc verify <manifest or folder> [--include-superseded]
                                                re-hash every file listed in a run manifest (or in every
                                                improc_manifest.json below a folder) and report what differs.
                                                Folder: a file that only the manifest of an earlier run lists
                                                (kept in _superseded/) is checked against the newest manifest
                                                that lists it; --include-superseded checks every earlier
                                                manifest in full instead
    python -m improc quickstart <new folder> [--arm auto|sem|lm] [--identical-bytes]
                                                a first run on synthetic data, offline: build synthetic
                                                inputs in the folder, convert them, verify them
                                                (improc.quickstart; from a clone or an installed package).
                                                --identical-bytes: no run id or time in the record
                                                embedded in its outputs (also IMPROC_IDENTICAL_BYTES=1;
                                                docs/PROVENANCE.md)
    python -m improc check-update [--timeout S]  ask the public release list whether a newer release exists and
                                                print the installed and the latest version and the address of
                                                the changelog (improc.check_update; only when run, never by
                                                any other command; one HTTPS request, nothing else sent)
    Every command above takes --identical-bytes, as every command line of the toolkit does; provenance,
    templates, verify and check-update embed no record in any file, so there it changes nothing (provenance
    --show then shows the example record of a run with the switch).
    python -m improc --version
Exit code
    Every command: 2 for a value of IMPROC_IDENTICAL_BYTES other than 1, 0 or empty (nothing is done).
    provenance, templates: 0 done; 1 reset not confirmed; 2 wrong command line or a template copy refused
    (nothing written).
    verify: 0 every listed file of class "data" matches and no listed file is missing; 1 a data file differs
    or a listed file is missing; 2 wrong command line, no manifest found, or a manifest (current or, for a
    folder, superseded) that cannot be read or lists no file.
    A file of class "run-record" (a log, a file with a clock time; docs/PROVENANCE.md) that differs is
    printed with its class and does not change the exit code.
    quickstart: 0 converted and verified; 1 a conversion or the verification failed; 2 wrong command line, a
    folder that is not new or empty or lies inside the code folder, or no arm can run here (improc.quickstart).
    check-update: 0 up to date; 1 a newer release exists; 2 the check could not be made (no connection, a
    timeout, an HTTP error, an answer that is not a release), with the reason printed.
Only check-update opens a network connection, and only when it is run; its module (improc/check_update.py) is
imported by nothing else. Documentation: docs/PROVENANCE.md
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path

from improc import __version__
from improc import provenance as pv
from improc import resources as rs


def build_parser() -> argparse.ArgumentParser:
    """argparse parser of `python -m improc`."""
    ap = argparse.ArgumentParser(prog="python -m improc", description="Shared ImProc tools.")
    ap.add_argument("--version", action="version", version=f"ImProc {__version__}")
    sub = ap.add_subparsers(dest="command")
    p = sub.add_parser("provenance", help="show, explain or reset the provenance install id")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--show", action="store_true", help="print the install record")
    g.add_argument("--reset", action="store_true", help="issue a new random install id")
    g.add_argument("--explain", action="store_true", help="print what is recorded and what is not")
    p.add_argument("--yes", action="store_true", help="with --reset: do not ask for confirmation")
    pv.add_identical_bytes_argument(p, help="with --show: show the example record as a run with the switch writes it "
                                            "(same as IMPROC_IDENTICAL_BYTES=1); accepted with --explain and --reset")
    t = sub.add_parser("templates", help="list the configuration templates, or copy one to start a configuration")
    t.add_argument("name", nargs="?", choices=rs.template_names(), help="template to copy")
    t.add_argument("--out", help="file (or existing folder) to copy the template to; outside the code folder")
    t.add_argument("--list", action="store_true", help="list the templates and where each is read from")
    pv.add_identical_bytes_argument(t, help=pv.IDENTICAL_BYTES_NO_EFFECT_HELP)
    v = sub.add_parser("verify", help="check a delivered folder against its run manifests (re-hash every file)")
    v.add_argument("target", help="an improc_manifest.json, or a folder: every improc_manifest.json below it")
    v.add_argument("--include-superseded", action="store_true",
                   help="check the manifests of earlier runs kept in _superseded folders in full (a file that a "
                        "later run replaced is then reported as changed, which is correct for that manifest); "
                        "without it, such a manifest is used only for the files that no newer manifest lists")
    pv.add_identical_bytes_argument(v, help=pv.IDENTICAL_BYTES_NO_EFFECT_HELP)
    q = sub.add_parser("quickstart", help="build synthetic inputs in a new folder, convert and verify them (offline)")
    q.add_argument("folder", help="a new or empty folder outside the code folder; everything is written there")
    q.add_argument("--arm", choices=("auto", "sem", "lm"), default="auto",
                   help="sem: SEmProc (emproc environment); lm: LmProc (lmproc environment, Java); "
                        "auto (default): every arm whose packages this environment has")
    pv.add_identical_bytes_argument(q)
    c = sub.add_parser("check-update", help="ask the public release list whether a newer release exists (network; "
                                            "only when run)")
    c.add_argument("--timeout", type=float, default=10.0, help="seconds to wait for the answer (default 10)")
    pv.add_identical_bytes_argument(c, help=pv.IDENTICAL_BYTES_NO_EFFECT_HELP)
    return ap


def list_templates() -> None:
    """Print every template name, what it is for, and the file it is read from (repository or installed
    copy; the path without the account name, see display_path)."""
    for name, (rel, what) in rs.TEMPLATES.items():
        src = rs.find(rel)
        where = "MISSING (incomplete installation)" if src is None else display_path(src)
        print(f"{name:16s} {what}\n{'':16s} {where}")


def templates(args) -> int:
    """`python -m improc templates`: 0 listed or copied; 2 wrong command line or copy refused."""
    if args.list and not args.name and not args.out:
        list_templates()
        return 0
    if not args.name or not args.out or args.list:
        print("python -m improc templates: give --list, or a template name and --out "
              f"(names: {', '.join(rs.template_names())})", file=sys.stderr)
        return 2
    try:
        dest = rs.copy_template(args.name, args.out)
    except (ValueError, FileExistsError, FileNotFoundError, OSError) as err:
        print(f"python -m improc templates: refused: {err}", file=sys.stderr)
        return 2
    print(f"copied {args.name} template to {display_path(dest)}")
    if dest.endswith(".yaml"):
        print("Fill in every <placeholder> before the first run.")
    return 0


def display_path(path) -> str:
    """`path` written without the account name: relative to $IMPROC_CONFIG_DIR, %LOCALAPPDATA%,
    %APPDATA%, $XDG_CONFIG_HOME or the home folder (~) when it lies inside one of them (the folders
    that provenance.config_dir() uses), else as it is.
    The output of --show is often pasted into bug reports; the path must not reveal who ran it."""
    p = Path(path)
    bases = [(f"%{v}%" if os.name == "nt" else f"${v}", os.environ.get(v)) for v in
             ("IMPROC_CONFIG_DIR", "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME")] + [("~", str(Path.home()))]
    for label, base in bases:
        if not base:
            continue
        try:
            rel = p.resolve().relative_to(Path(base).resolve())
        except (ValueError, OSError):
            continue
        return label + os.sep + str(rel) if str(rel) != "." else label
    return str(p)


def show() -> None:
    """Print the install record (local information only; the path is printed without the account name)."""
    iid = pv.install_id()
    print(f"install_id      {iid if iid else 'UNAVAILABLE (configuration folder not writable)'}")
    print(f"stored in       {display_path(pv.install_id_path())}")
    print(f"embedding       {'on' if pv.embedding_enabled() else 'off (IMPROC_EMBED)'}")
    print(f"schema          {pv.SCHEMA}")
    print("network         none: the provenance record and the install id are never sent anywhere")
    same = pv.identical_bytes()
    print(f"identical bytes {'on (IMPROC_IDENTICAL_BYTES=1): no run keys in the embedded record' if same else 'off (default): the embedded record carries the run keys'}")
    print("example record (arm/step as written by a run" + ("; the same in every run of this version):" if same else
                                                             "; the run keys at the end differ between runs):"))
    print(json.dumps(pv.record("example", "example"), indent=1, ensure_ascii=False))
    print("example run block (in every manifest; run_id is new for every run):")
    print(json.dumps(pv.run_record(), indent=1, ensure_ascii=False))


def reset(assume_yes: bool) -> int:
    """Replace the install id after confirmation; 0 if replaced, 1 if not confirmed."""
    old = pv.install_id()
    print(f"current install_id {old}")
    print("A new random id will replace it. Outputs written before keep the old id; outputs written "
          "after carry the new one.")
    if not assume_yes:
        try:
            answer = input('type "yes" to continue: ')
        except EOFError:
            answer = ""
        if answer.strip().lower() != "yes":
            print("not reset")
            return 1
    new = pv.reset_install_id()
    print(f"new install_id     {new}")
    return 0


def find_manifests(folder: Path, include_superseded: bool) -> tuple[list[Path], int]:
    """(manifests to check, number of superseded manifests left out) below `folder`, sorted by path.
    A manifest under a `_superseded` folder belongs to an earlier run; it is checked in full only on request
    (verify() uses it otherwise for the files that no newer manifest lists; earlier_entries)."""
    found = sorted(p for p in folder.rglob("*" + pv.MANIFEST_NAME) if p.is_file())
    old = [p for p in found if "_superseded" in p.relative_to(folder).parts]
    keep = found if include_superseded else [p for p in found if p not in old]
    return keep, (0 if include_superseded else len(old))


_STAMP = re.compile(r"^(\d{8}T\d{6}Z)")
# LmProc convert: a file that failed a check is tif/_failed/<base>.ome.tif (up to 1.3.0 tif/<base>.FAILED.ome.tif), one
# that passed tif/<base>.ome.tif
_FAILED_DIR, _FAILED, _GOOD, _RECORD = "_failed", ".FAILED.ome.tif", ".ome.tif", ".conversion.json"
_ANALYSIS = "__analysis.json"                    # LmProc analyse: analysis/<base>__analysis.json
_EARLIEST = _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)


class UnreadableManifest(ValueError):
    """A manifest that cannot be read, is not a manifest or lists no file: `.manifest` (path), `.reason`."""

    def __init__(self, manifest: Path, reason: Exception):
        super().__init__(f"{manifest}: {type(reason).__name__}: {reason}")
        self.manifest, self.reason = manifest, reason


def _path_key(base: Path, rel: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.join(str(base), rel))))


def _utc(text, fmt: str | None = None):
    """A UTC time read from `text` (ISO 8601, or `fmt`); None when it is not one."""
    try:
        t = _dt.datetime.strptime(text, fmt) if fmt else _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    return t.replace(tzinfo=_dt.timezone.utc) if t.tzinfo is None else t.astimezone(_dt.timezone.utc)


def _run_times(doc: dict) -> tuple:
    """(created_utc, finished_utc, run_id) of the run of a manifest: its start, and the time at which the manifest was
    written (since after 1.3.1); None where absent."""
    run = doc.get("run") if isinstance(doc.get("run"), dict) else {}
    record = doc.get("record") if isinstance(doc.get("record"), dict) else {}
    return (_utc(run.get("created_utc")) or _utc(record.get("created_utc")), _utc(run.get("finished_utc")),
            run.get("run_id") or record.get("run_id"))


def _superseded_times(manifest: Path, doc: dict) -> tuple:
    """(created_utc of the run of a superseded manifest, the UTC stamp in its file or folder name); None where
    absent. Manifests of 1.0.0 to 1.1.0 have no "run" block and hold created_utc in "record"."""
    created, stamp = _run_times(doc)[0], None
    for name in (manifest.name, manifest.parent.name):
        found = _STAMP.match(name)
        if found:
            stamp = _utc(found.group(1), "%Y%m%dT%H%M%SZ")
            break
    return created, stamp


def moved_later(manifest: Path, times: dict):
    """A test for the UTC stamp of a file in `_superseded/`: whether it was moved there after the run of `manifest`, so
    that it can be the file that this run wrote. `times`: {manifest: _run_times of it}, of all manifests.
    A run that writes a file again moves the EARLIER one aside first, and the new one can have the same bytes (a table of
    `analyse --force`): that copy does not show where the new file is, when it is gone. So the stamp must be later than
    the end of this run (without finished_utc: than the file time of its manifest), or not before the start of a later
    run into this output folder or one that holds it or lies in it. A run writes a manifest with the same run_id in each
    of its output folders (work_dir can lie in output_root): these are no later run."""
    own, finished, run_id = times.get(manifest) or (None, None, None)

    def folder(m):
        return os.path.join(os.path.normcase(os.path.abspath(pv.manifest_base(m))), "")
    here = folder(manifest)
    first = min((start for m, (start, _, other) in times.items() if own and start and other != run_id and start >= own
                 and (folder(m).startswith(here) or here.startswith(folder(m)))), default=None)
    if finished is None:
        try:
            finished = _dt.datetime.fromtimestamp(manifest.stat().st_mtime, _dt.timezone.utc)
        except (OSError, OverflowError, ValueError):
            pass
        if own and finished and finished < own:    # not the time at which it was written: another clock, an unpacked archive
            finished = None
    return lambda stamp: bool(stamp and ((first and stamp >= first) or (finished and stamp > finished)))


def moved_aside(base: Path, entry: dict, later) -> Path | None:
    """Where a later run put the file of this manifest entry: a file `_superseded/<UTC>__<name>` beside its place with
    the size and the SHA-256 of the entry (LmProc moves every file that it replaces there), moved after the run that lists
    it (`later`: moved_later). None: there is none, or it cannot be read, so nothing shows that the file still exists."""
    place = Path(base) / entry["path"]
    aside = place.parent / "_superseded"
    try:
        for p in sorted(aside.iterdir()) if aside.is_dir() else ():
            stamp = _STAMP.match(p.name)
            if (stamp and p.name.partition("__")[2] == place.name and later(_utc(stamp.group(1), "%Y%m%dT%H%M%SZ"))
                    and p.is_file() and p.stat().st_size == entry["size"] and pv.file_sha256(p) == entry["sha256"]):
                return p
    except OSError:
        pass
    return None


def from_a_series(base: Path, rel: str) -> bool:
    """Whether `rel` is a file that LmProc `render` or `analyse` made for a series: <folder>/<any>/<name>__<rest>, where
    <folder>/meta/ holds the conversion record of <name>, in no folder that `convert` writes (tif/, meta/). With
    `analysis.output_root` there is no meta/ beside the figures: then <folder>/analysis/ holds <name>__analysis.json, or
    held it (in _superseded/)."""
    folder, name = os.path.split(rel)
    session, kind = os.path.split(folder)
    if not session or kind in ("tif", "meta", _FAILED_DIR):
        return False
    for sub, end in (("meta", _RECORD), ("analysis", _ANALYSIS), (os.path.join("analysis", "_superseded"), _ANALYSIS)):
        try:
            found = [f[:-len(end)] for f in os.listdir(os.path.join(str(base), session, sub)) if f.endswith(end)]
        except OSError:
            continue
        if any(name.startswith((b.partition("__")[2] if _STAMP.match(b) and "_superseded" in sub else b) + "__")
               for b in found):
            return True
    return False


def earlier_entries(current: list[Path], superseded: list[Path]) -> dict:
    """{superseded manifest: its entries that no newer manifest lists}, for the default check of a folder.

    Every listed path is resolved against improc.provenance.manifest_base() of its manifest. A path listed by a
    current manifest belongs to that manifest. Of the superseded manifests, the newest that lists a path supplies
    it, whichever output folder it lies in (nested output folders can both list a file): by the created_utc of
    their runs when every one of them has it, otherwise by the UTC stamp in the file or folder name (the time it
    was moved or copied aside, later for a later run); the other of the two times, then the file time and the
    name, decide between equal values.

    One file is replaced by a file of another name: LmProc `convert` writes a series that fails a check as
    tif/_failed/<base>.ome.tif (up to 1.3.0 tif/<base>.FAILED.ome.tif), and the run that converts it again moves
    that file to `_superseded/`. It is left out like every other replaced file when all of this holds: it is gone
    from its place; its own manifest shows that it is the failed conversion of <base> (it lists the record
    meta/<base>.conversion.json and, for the older name, none for "<base>.FAILED", which a source of that name
    would have); and
      - a NEWER manifest lists tif/<base>.ome.tif, or for the older name tif/_failed/<base>.ome.tif (the series
        failed again), which is then checked against its own entry; or
      - the later run wrote no file for the series (it stopped with an error), and the failed file itself lies in
        `_superseded/` with the size and the SHA-256 of its entry (moved_aside).
    A file that LmProc made from an OME-TIFF (a PNG, a figure, a table; from_a_series) and moved aside, because a later
    run did not make it again, is left out too: it is gone from its place and lies in `_superseded/` beside it with the
    size and the SHA-256 of its entry.
    A copy that was moved before the run that lists the file does not count (moved_later): it is the file of an earlier run.
    In every other case the entry is returned, so a file that is lost is still found missing.

    Raises UnreadableManifest for a manifest that cannot be read, is not a manifest or lists no file."""
    taken, run_times = set(), {}
    old = []
    for m in [*current, *superseded]:
        try:
            doc, files = pv.manifest_entries(m)
            for e in files:
                e["path"], e["size"], e["sha256"]          # an entry without them: before anything is printed
            base = pv.manifest_base(m)
            keyed = [(_path_key(base, e["path"]), e) for e in files]      # a path that is no text: refused here too
            times = _superseded_times(m, doc)
            run_times[m] = _run_times(doc)
            if m in current:
                taken.update(key for key, _ in keyed)
            else:
                old.append((m, base, keyed, *times))
        except (OSError, ValueError, KeyError, TypeError) as err:
            raise UnreadableManifest(m, err) from err
    by_created = all(created is not None for *_, created, _ in old)

    def age(item):
        m, _, _, created, stamp = item
        first, second = (created, stamp) if by_created else (stamp or created, created)
        return (first or _EARLIEST, second or _EARLIEST, m.stat().st_mtime_ns, m.as_posix())

    def replaced(base, entry, listed, later) -> bool:
        """Whether `entry` is a file that a later run moved aside and wrote none for (see above). `listed`: the keys of
        all files of its own manifest; `later`: moved_later of it."""
        rel = entry["path"]
        if os.path.lexists(os.path.join(str(base), rel)):
            return False
        folder, name = os.path.split(rel)
        name_of_1_3_0 = False
        if os.path.basename(folder) == _FAILED_DIR and name.endswith(_GOOD):
            folder, name = os.path.dirname(folder), name[:-len(_GOOD)]
        elif name.endswith(_FAILED):
            name, name_of_1_3_0 = name[:-len(_FAILED)], True
        elif from_a_series(base, rel):
            return moved_aside(base, entry, later) is not None
        else:
            return False
        stem = os.path.join(folder, name)                                   # <folder>/tif/<base>
        record = os.path.join(os.path.dirname(folder), "meta", name)       # <folder>/meta/<base>
        if (_path_key(base, record + ".conversion.json") not in listed
                or (name_of_1_3_0 and _path_key(base, record + ".FAILED.conversion.json") in listed)):
            return False
        return (_path_key(base, stem + _GOOD) in taken
                or _path_key(base, os.path.join(folder, _FAILED_DIR, name + _GOOD)) in taken
                or moved_aside(base, entry, later) is not None)

    out = {m: [] for m in superseded}
    for m, base, keyed, _, _ in sorted(old, key=age, reverse=True):          # `taken`: what newer manifests list
        listed, later = {key for key, _ in keyed}, moved_later(m, run_times)
        out[m] = [e for key, e in keyed if key not in taken and not replaced(base, e, listed, later)]
        taken |= listed
    return out


def verify(args) -> int:
    """`python -m improc verify`: 0 all data files match and none is missing; 1 a difference; 2 nothing to check
    (no manifest, or a manifest that lists no file) or an unreadable manifest. One line per file that differs,
    then a summary. Paths are printed relative to the folder given (or to the manifest's folder), so the output
    can be shared without the account name.

    A folder without --include-superseded: every current manifest is checked in full, and a file that only
    manifests of earlier runs list (kept in `_superseded` folders) is checked once, as it lies in the output
    folder, against the newest of them that lists it; a failed conversion that a later run moved aside
    is not looked for (earlier_entries). With --include-superseded every manifest
    is checked in full instead, so a file that a later run replaced is reported for the earlier manifest.
    A missing file that lies in `_superseded/` beside its place with the listed SHA-256 (moved_aside) is counted as
    missing, and its line says where it is. One that LmProc made from an OME-TIFF (from_a_series) is not counted then, as
    in earlier_entries: a later run moved it aside and wrote nothing in this output folder, so no manifest there is
    newer."""
    target = Path(args.target)
    earlier: dict = {}
    if target.is_dir():
        manifests, left_out = find_manifests(target, args.include_superseded)
        shown_base = target
        if left_out:
            old = [m for m in find_manifests(target, True)[0] if m not in manifests]
            try:
                earlier = earlier_entries(manifests, old)
            except UnreadableManifest as err:
                print(f"python -m improc verify: cannot read {display_path(err.manifest)}: "
                      f"{type(err.reason).__name__}: {err.reason}", file=sys.stderr)
                return 2
            earlier = {m: files for m, files in earlier.items() if files}
            left_out -= len(earlier)
        if not manifests and not earlier:
            print(f"python -m improc verify: no {pv.MANIFEST_NAME} below {display_path(target)}", file=sys.stderr)
            return 2
    elif target.is_file():
        manifests, left_out, shown_base = [target], 0, target.parent
    else:
        print(f"python -m improc verify: {display_path(target)} does not exist", file=sys.stderr)
        return 2
    counts = {"files": 0, "data_bad": 0, "record_changed": 0, "missing": 0, "earlier": 0, "moved": 0}
    run_times: dict = {}                           # {manifest: _run_times of it}, read when a file is missing

    def shown(m: Path) -> str:
        return m.relative_to(shown_base).as_posix() if m.is_relative_to(shown_base) else m.name

    def classes(rows) -> str:
        return (f"({sum(r['class'] == pv.DATA for r in rows)} data, "
                f"{sum(r['class'] == pv.RUN_RECORD for r in rows)} run-record)")

    def report(rows, m) -> None:
        base, entries = pv.manifest_base(m), {}
        if any(r["status"] == "missing" for r in rows):
            entries = {e["path"]: e for e in pv.manifest_entries(m)[1]}
            for other in ([m] if target.is_file() else find_manifests(target, True)[0]) if m not in run_times else ():
                try:
                    run_times[other] = _run_times(pv.manifest_entries(other)[0])
                except (OSError, ValueError, KeyError, TypeError):           # one that is not checked
                    run_times[other] = (None, None, None)
            later = moved_later(m, run_times)
        for r in rows:
            counts["files"] += 1
            if r["status"] == "same":
                continue
            if r["status"] == "missing":
                aside = moved_aside(base, entries[r["path"]], later)
                if aside and target.is_dir() and not args.include_superseded and from_a_series(base, r["path"]):
                    counts["moved"] += 1
                    print(f"  moved    {r['class']:<10s} {r['path']}  (a later run moved it to "
                          f"{aside.relative_to(base).as_posix()}; not counted)")
                    continue
                counts["missing"] += 1
                print(f"  MISSING  {r['class']:<10s} {r['path']}"
                      + (f"  (a later run moved it to {aside.relative_to(base).as_posix()})" if aside else ""))
            elif r["class"] == pv.RUN_RECORD:
                counts["record_changed"] += 1
                print(f"  changed  {r['class']:<10s} {r['path']}  (run record: expected to differ; not counted)")
            else:
                counts["data_bad"] += 1
                print(f"  CHANGED  {r['class']:<10s} {r['path']}")

    for m in manifests:
        try:
            rows = pv.check_manifest(m)
        except (OSError, ValueError, KeyError, TypeError) as err:
            print(f"python -m improc verify: cannot read {display_path(m)}: {type(err).__name__}: {err}",
                  file=sys.stderr)
            return 2
        print(f"manifest {shown(m)}: {len(rows)} files {classes(rows)}")
        report(rows, m)
    for m in sorted(earlier):
        base = pv.manifest_base(m)
        try:
            listed = len(pv.manifest_entries(m)[1])
            rows = [pv.check_entry(base / e["path"], e) for e in earlier[m]]   # the file in the output folder
        except (OSError, ValueError, KeyError, TypeError) as err:
            print(f"python -m improc verify: cannot read {display_path(m)}: {type(err).__name__}: {err}",
                  file=sys.stderr)
            return 2
        print(f"manifest {shown(m)}: {len(rows)} of {listed} files checked (listed in no newer manifest) "
              f"{classes(rows)}")
        counts["earlier"] += len(rows)
        report(rows, m)
    bad = counts["data_bad"] + counts["missing"]
    print(f"verify: {len(manifests) + len(earlier)} manifest(s), {counts['files']} files; "
          f"{counts['data_bad']} data file(s) changed, "
          f"{counts['missing']} missing; {counts['record_changed']} run-record file(s) changed (not counted)"
          + (f"; {counts['moved']} moved aside by a later run (not counted)" if counts["moved"] else "")
          + (f"; {counts['earlier']} file(s) checked against an earlier run's manifest" if counts["earlier"] else "")
          + (f"; {left_out} superseded manifest(s) not checked (--include-superseded)" if left_out else "")
          + (": OK" if not bad else ": DIFFERENCES FOUND"))
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the exit code (see the module header)."""
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as err:
        return int(err.code or 0)
    if args.command:                               # every command takes the switch and refuses a value it does not know
        try:
            pv.identical_bytes_switch(args.identical_bytes)
        except ValueError as err:
            print(f"python -m improc {args.command}: {err}", file=sys.stderr)
            return 2
    if args.command == "templates":
        return templates(args)
    if args.command == "verify":
        return verify(args)
    if args.command == "check-update":
        from improc import check_update                      # imported here only: no other command loads it
        return check_update.main(args.timeout)
    if args.command == "quickstart":
        from improc import quickstart
        return quickstart.main(args.folder, args.arm, identical_bytes=args.identical_bytes)
    if args.command != "provenance":
        ap.print_usage(sys.stderr)
        return 2
    if args.explain:
        print(pv.EXPLAIN)
        return 0
    if args.show:
        show()
        return 0
    return reset(args.yes)
