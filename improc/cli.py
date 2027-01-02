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
    verify: 0 every listed file of class "data" matches and no listed file is missing; 1 a data file differs,
    a listed file is missing, or (since 1.5) a step of vEmProc or SEmProc did not end well, as the manifests or its
    mark say, although the files match; 2 wrong command line, no manifest found, or a manifest (current or, for a
    folder, superseded) that cannot be read or lists no file.
    A file of class "run-record" (a log, a file with a clock time; docs/PROVENANCE.md) that differs is
    printed with its class and does not change the exit code. A folder: a line NOT CHECKED gives the number of
    files that no manifest lists (made by a run that was stopped or by a tool that writes no manifest, or put there
    by somebody), and a line NOTE names a folder in which a run was stopped, or goes on; the exit code stays. When the
    manifest of an earlier run is gone too (_superseded/ was deleted or not copied), it is a missing file: 1.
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
import contextlib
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
    found = pv.manifests_below(folder)
    old = [p for p in found if "_superseded" in p.relative_to(folder).parts]
    keep = found if include_superseded else [p for p in found if p not in old]
    return keep, (0 if include_superseded else len(old))


_STAMP = re.compile(r"^(\d{8}T\d{6}Z)")
# LmProc convert: a file that failed a check is tif/_failed/<base>.ome.tif (up to 1.3.0 tif/<base>.FAILED.ome.tif), one
# that passed tif/<base>.ome.tif
_FAILED_DIR, _FAILED, _GOOD = "_failed", ".FAILED.ome.tif", ".ome.tif"
_EARLIEST = _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
# Tables in the output folder itself that a later run moves aside without a new one: the hashes of LmProc and, since 1.4.1, the
# cross-check of the vEmProc step mrc and the images under an earlier name of LmProc
_NOT_MADE_AGAIN = ("content_hashes.csv", "source_hashes.csv", "mrc_crosscheck.csv", "earlier_images.csv")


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


def _created(doc: dict):
    """created_utc of the run of a manifest: its start; None where absent. Manifests of 1.0.0 to 1.1.0 have no "run" block
    and hold it in "record". For the manifest of a stopped run, the start of the run that wrote it ("listed_utc") when that is
    earlier: the clock was set back in between."""
    for block in ("run", "record"):
        if isinstance(doc.get(block), dict) and _utc(doc[block].get("created_utc")):
            return min(t for t in (_utc(doc[block]["created_utc"]), _utc(doc.get("listed_utc"))) if t)
    return None


def _superseded_times(manifest: Path, doc: dict) -> tuple:
    """(created_utc of the run of a superseded manifest, the UTC stamp in its file or folder name); None where
    absent."""
    created, stamp = _created(doc), None
    for name in (manifest.name, manifest.parent.name):
        found = _STAMP.match(name)
        if found:
            stamp = _utc(found.group(1), "%Y%m%dT%H%M%SZ")
            break
    return created, stamp


def _moves(base: Path, doc: dict) -> list:
    """[(key of the place, key of the copy)] of the files that the run of a manifest moved to `_superseded/` (its
    "moved_aside"; [] in a manifest of 1.3.1 or earlier)."""
    return [(_path_key(base, m["path"]), _path_key(base, m["to"])) for m in doc.get("moved_aside") or []]


def moved_aside(base: Path, entry: dict, earlier=()) -> Path | None:
    """Where a later run put the file of this manifest entry: a file `_superseded/<UTC>__<name>` beside its place with
    the size and the SHA-256 of the entry (LmProc moves every file that it replaces there). `earlier`: the keys of copies
    that are known to be of an earlier run (earlier_copies); they are passed over. None: there is none, or it cannot be
    read, so nothing shows that the file still exists."""
    place = Path(base) / entry["path"]
    aside = place.parent / "_superseded"
    try:
        for name in sorted(os.listdir(pv.long_path(aside))) if os.path.isdir(pv.long_path(aside)) else ():
            p = pv.long_path(aside / name)                  # 30 characters longer than the place: Windows can refuse it
            if (_STAMP.match(name) and name.partition("__")[2] == place.name and _path_key(aside, name) not in earlier
                    and os.path.isfile(p) and os.path.getsize(p) == entry["size"] and pv.file_sha256(p) == entry["sha256"]):
                return aside / name
    except OSError:
        pass
    return None


def earlier_copies(manifest: Path, doc: dict) -> set:
    """The keys of the files in `_superseded/` that the run of this manifest, or one that began earlier in the same folder,
    moved there. A run that writes a file again moves the EARLIER one aside first, and the new one can have the same bytes
    (a table of `analyse --force`): that copy does not show where the new file is, when it is gone."""
    base, own = pv.manifest_base(manifest), _created(doc)
    out = {to for _, to in _moves(base, doc)}
    for m in [base / pv.MANIFEST_NAME, *pv.manifests_below(base / "_superseded")]:
        try:
            other = pv.manifest_entries(m)[0]
            if own and _created(other) and _created(other) < own:
                out.update(to for _, to in _moves(base, other))
        except (OSError, ValueError, KeyError, TypeError):                   # one that is not checked
            continue
    return out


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
      - the later run wrote no file for the series (it stopped with an error), and its manifest says that it moved the
        failed file aside ("moved_aside"), or the failed file itself lies in `_superseded/` with the size and the SHA-256
        of its entry (moved_aside; 1.3.1 and earlier did not list what they moved).
    A PNG, a figure or a table that is gone from its place is left out too when a newer manifest says that its run moved it
    aside: LmProc `render` and `analyse` do that with what they do not make again, and a table of hashes that was changed is
    not made again when no file needs a hash. So is a TIFF in export_<tag>/ of the vEmProc step `session-read` that the run after it did
    not export (known issue 488; only when the same bytes lie in `_superseded/`). So is mrc_crosscheck.csv of the vEmProc step `mrc`, which is not made without
    `crosscheck: true`, and earlier_images.csv of LmProc when no image has an earlier name any more. A run that was stopped writes no manifest,
    so what it moved and did not write again is still found missing. The OME-TIFF of LmProc and its record are always looked for; an OME-TIFF of SEmProc (convert/tif/, since
    1.5) is left out only when a newer manifest says that its run moved it aside, and the same bytes lie in `_superseded/`.
    In every other case the entry is returned, so a file that is lost is still found missing.

    Raises UnreadableManifest for a manifest that cannot be read, is not a manifest or lists no file."""
    taken, gone = set(), set()                     # what newer manifests list, and what they say was moved aside
    copies: set = set()                            # where the runs of this manifest and of older ones moved something
    old = []
    for m in [*current, *superseded]:
        try:
            doc, files = pv.manifest_entries(m)
            for e in files:
                e["path"], e["size"], e["sha256"]          # an entry without them: before anything is printed
            base = pv.manifest_base(m)
            keyed = [(_path_key(base, e["path"]), e) for e in files]      # a path that is no text: refused here too
            moves = _moves(base, doc)
            if m in current:
                taken.update(key for key, _ in keyed)
                gone.update(key for key, _ in moves)
            else:
                old.append((m, base, keyed, moves, *_superseded_times(m, doc)))
                copies.update(to for _, to in moves)
        except (OSError, ValueError, KeyError, TypeError) as err:
            raise UnreadableManifest(m, err) from err
    by_created = all(created is not None for *_, created, _ in old)

    def age(item):
        m, *_, created, stamp = item
        first, second = (created, stamp) if by_created else (stamp or created, created)
        return (first or _EARLIEST, second or _EARLIEST, os.stat(pv.long_path(m)).st_mtime_ns, m.as_posix())

    def replaced(base, key, entry, listed) -> bool:
        """Whether `entry` is a file that a later run moved aside and wrote none for (see above). `listed`: the keys of
        all files of its own manifest."""
        rel = entry["path"]
        if os.path.lexists(pv.long_path(os.path.join(str(base), rel))):
            return False
        folder, name = os.path.split(rel)
        name_of_1_3_0 = False
        if os.path.basename(folder) == _FAILED_DIR and name.endswith(_GOOD):
            folder, name = os.path.dirname(folder), name[:-len(_GOOD)]
        elif name.endswith(_FAILED):
            name, name_of_1_3_0 = name[:-len(_FAILED)], True
        else:
            session, kind = os.path.split(folder)
            if not session and kind.startswith("export_") and name.endswith(".tif"):       # session-read of vEmProc with other export_titles
                return key in gone and moved_aside(base, entry, copies) is not None
            if rel.startswith("convert/tif/") and name.endswith(_GOOD) and _path_key(
                    base, f"convert/meta/{name[:-len(_GOOD)]}.conversion.json") not in listed:       # of SEmProc: LmProc lists such a record
                return key in gone and moved_aside(base, entry, copies) is not None
            return bool(session or rel in _NOT_MADE_AGAIN) and kind not in ("tif", "meta", _FAILED_DIR) and key in gone
        stem = os.path.join(folder, name)                                   # <folder>/tif/<base>
        record = os.path.join(os.path.dirname(folder), "meta", name)       # <folder>/meta/<base>
        if (_path_key(base, record + ".conversion.json") not in listed
                or (name_of_1_3_0 and _path_key(base, record + ".FAILED.conversion.json") in listed)):
            return False
        return (_path_key(base, stem + _GOOD) in taken
                or _path_key(base, os.path.join(folder, _FAILED_DIR, name + _GOOD)) in taken
                or key in gone or moved_aside(base, entry, copies) is not None)

    out = {m: [] for m in superseded}
    for m, base, keyed, moves, *_ in sorted(old, key=age, reverse=True):
        listed = {key for key, _ in keyed}
        out[m] = [e for key, e in keyed if key not in taken and not replaced(base, key, e, listed)]
        taken |= listed
        gone.update(key for key, _ in moves)
        copies.difference_update(to for _, to in moves)
    return out


def as_last_written(folder: Path) -> set:
    """The keys of the run records below `folder` that are as the last run that wrote them left them, by the manifests that the default check uses."""
    now = find_manifests(folder, False)[0]
    earlier = earlier_entries(now, [m for m in find_manifests(folder, True)[0] if m not in now])      # UnreadableManifest, also for one of now
    last = {**{m: pv.manifest_entries(m)[1] for m in now}, **earlier}
    found = {}
    for m, files in last.items():
        for e in files:
            if pv.output_class(e["path"]) == pv.RUN_RECORD:
                with contextlib.suppress(OSError):             # verify() names the file that cannot be read
                    found.setdefault(_path_key(pv.manifest_base(m), e["path"]), set()).add(pv.check_entry(pv.manifest_base(m) / e["path"], e)["status"])
    return {key for key, said in found.items() if said == {"same"}}


def steps_without_folder(target, manifests) -> tuple[list[str], list[str]]:
    """(step folders of vEmProc with a manifest below target, step folders that the same runs were asked for and that are not there).

    vEmProc writes one manifest into each step folder and none above them, so a step folder that is gone takes its manifest with it.
    What is left to see is the list of steps in the manifests beside it ("step" of the record). A step whose section the configuration
    does not have is in that list too, and has no folder: so this is a hint, and no difference (known issue 472)."""
    here, asked = set(), set()
    for m in manifests:
        record = pv.manifest_entries(m)[0].get("record") or {}
        base = pv.manifest_base(m)
        if record.get("arm") == "vem" and base != Path(target):         # a step folder that is given alone says nothing about others
            here.add(base)
            asked |= {base.parent / s.strip().replace("-", "_") for s in str(record.get("step") or "").split(",") if s.strip()}

    def names(folders):
        return sorted(f.relative_to(target).as_posix() for f in folders)
    return names(here), names({f for f in asked - here if not f.is_dir()})


_STEP_WORDS = {"FAILED": "the step, or one of the files that it read, ended with an error: outputs can be missing, cut short or of an earlier run",
               "NOT VERIFIED": "it compared nothing, so its files prove nothing",
               "NOT RUN": "an earlier step had failed: its files, if there are any, are of an earlier run",
               "NOT FINISHED": "it was stopped, ended with an error or goes on: its files can be missing, cut short or of an earlier run"}


def steps_not_ok(current: list[Path], superseded: list[Path], marks=()) -> list:
    """[(folder, step, word)] of the steps that did not end well (since 1.5), sorted. The hashes of such a step match: they were taken from what it
    left. A manifest without "step_status" (LmProc, and every version before 1.5) says nothing about it.

    SEmProc has one manifest for all steps, {step: word}: the newest run that names a step decides. vEmProc has one per step, a word: the
    current manifest decides, and an earlier one that did not end with ok counts as long as files are there that no newer manifest lists, for
    example those of another session. marks: (folder, step) of the steps that began and did not finish; such a step may have written no
    manifest at all."""
    read = []
    for m in [*current, *superseded]:
        doc = pv.manifest_entries(m)[0]
        created, stamp = _superseded_times(m, doc)
        # two runs within one second: the time of the file decides, as in earlier_entries
        read.append((m in current, created or stamp or _EARLIEST, stamp or _EARLIEST, os.stat(pv.long_path(m)).st_mtime_ns, m.as_posix(), m, doc))
    words, still = {}, None
    for is_current, *_when, m, doc in sorted(read, key=lambda r: r[:5]):
        base, status = pv.manifest_base(m), doc.get("step_status")
        if isinstance(status, dict):
            words.update({(base, step): word for step, word in status.items()})
        elif isinstance(status, str):
            if not is_current and status != "ok":
                if still is None:                      # read once, and only when it is needed
                    still = earlier_entries(current, superseded)
                if not still.get(m):
                    continue
                words[base, base.name] = status
            elif is_current and (status != "ok" or (base, base.name) not in words):
                words[base, base.name] = status
        elif not doc.get("stopped"):                   # a later run of an older version made the step again: it says nothing
            record = doc.get("record")
            for step in [base.name, *str(record.get("step") if isinstance(record, dict) else "").split(",")]:
                words.pop((base, step), None)
    bad = {k: w for k, w in words.items() if w != "ok"}
    for folder, step in marks:                         # of vEmProc and of SEmProc: said once, with the word of the manifest
        if (folder, folder.name) not in bad and (folder.parent, step) not in bad:
            bad[folder, step] = "NOT FINISHED"
    return sorted((folder, step, str(word)) for (folder, step), word in bad.items())


def verify(args) -> int:
    """`python -m improc verify`: 0 all files match (but for run.log, source_hashes.csv and run_config.used.yaml, which a
    later command may change: improc.provenance.RUN_RECORDS_REWRITTEN) and none is missing; 1 a difference; 2 nothing to check
    (no manifest, or a manifest that lists no file) or an unreadable manifest. One line per file that differs and per step
    that did not end well (steps_not_ok; 1 too), then a summary. Paths are printed relative to the folder given (or to the manifest's folder), so the output
    can be shared without the account name.

    A folder without --include-superseded: every current manifest is checked in full, and a file that only
    manifests of earlier runs list (kept in `_superseded` folders) is checked once, as it lies in the output
    folder, against the newest of them that lists it; a failed conversion that a later run moved aside
    is not looked for (earlier_entries). With --include-superseded every manifest
    is checked in full instead, so a file that a later run replaced is reported for the earlier manifest.
    A missing file that lies in `_superseded/` beside its place with the listed SHA-256 (moved_aside) is counted as
    missing, and its line says where it is, unless a manifest says that it is the copy of an earlier run
    (earlier_copies)."""
    target = Path(args.target)
    earlier: dict = {}
    if os.path.isdir(pv.long_path(str(target))):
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
            pv.files_in_no_manifest(target, [], notes := [], marks := [])
            for folder in notes:
                print(f"NOTE: a run in {display_path(folder)} was stopped, or goes on. The next run there writes the manifest of "
                      "what it had finished")
            for folder, step in marks:                  # of vEmProc and SEmProc (known issue 489)
                print(f"NOTE: the step {step} in {display_path(folder)} was stopped, ended with an error or goes on: run it again")
            return 2
    elif os.path.isfile(pv.long_path(str(target))):
        manifests, left_out, shown_base = [target], 0, target.parent
    else:
        print(f"python -m improc verify: {display_path(target)} does not exist", file=sys.stderr)
        return 2
    try:
        rewritten = as_last_written(pv.manifest_base(target / pv.MANIFEST_NAME if os.path.isdir(pv.long_path(str(target))) else target)) \
            if args.include_superseded or "_superseded" in (target.name, target.parent.name, target.parent.parent.name) else set()
    except UnreadableManifest as err:
        print(f"python -m improc verify: cannot read {display_path(err.manifest)}: {type(err.reason).__name__}: {err.reason}", file=sys.stderr)
        return 2
    counts = {"files": 0, "data_bad": 0, "record_bad": 0, "record_changed": 0, "missing": 0, "earlier": 0}

    def shown(m: Path) -> str:
        return m.relative_to(shown_base).as_posix() if m.is_relative_to(shown_base) else m.name

    def classes(rows) -> str:
        return (f"({sum(r['class'] == pv.DATA for r in rows)} data, "
                f"{sum(r['class'] == pv.RUN_RECORD for r in rows)} run-record)")

    def report(rows, m) -> None:
        base, entries, copies = pv.manifest_base(m), {}, ()
        if any(r["status"] == "missing" for r in rows):
            doc, files = pv.manifest_entries(m)
            entries, copies = {e["path"]: e for e in files}, earlier_copies(m, doc)
        for r in rows:
            counts["files"] += 1
            if r["status"] == "same":
                continue
            if r["status"] == "missing":
                counts["missing"] += 1
                aside = moved_aside(base, entries[r["path"]], copies)
                print(f"  MISSING  {r['class']:<10s} {r['path']}"
                      + (f"  (a later run moved it to {aside.relative_to(base).as_posix()})" if aside else ""))
            elif r["expected"]:
                counts["record_changed"] += 1
                print(f"  changed  {r['class']:<10s} {r['path']}  (run record: expected to differ; not counted)")
            elif r["class"] == pv.RUN_RECORD and _path_key(base, r["path"]) in rewritten and not os.path.isfile(pv.long_path(m.parent / r["path"])):
                counts["record_changed"] += 1
                print(f"  changed  {r['class']:<10s} {r['path']}  (a later run wrote it again, and it is as that run left it; not counted)")
            elif r["class"] == pv.RUN_RECORD:
                counts["record_bad"] += 1
                print(f"  CHANGED  {r['class']:<10s} {r['path']}  (not as the last run that wrote it left it)")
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
    if not counts["files"]:                        # manifests of runs that only moved files: nothing was checked
        print("python -m improc verify: the manifest(s) list no file: nothing to check", file=sys.stderr)
        return 2
    alone, marks, every = [], [], manifests
    if os.path.isdir(pv.long_path(str(target))):   # no manifest, nothing to compare with: said, and no difference
        notes: list = []
        every = find_manifests(target, True)[0]
        alone = pv.files_in_no_manifest(target, every, notes, marks, links := [])
        steps, gone = steps_without_folder(target, every)
        if steps:
            print(f"NOTE: vEmProc writes one manifest into each step folder. Checked here: {', '.join(steps)}. A step folder that is not there "
                  "takes its manifest with it, so compare these names with the steps that you ran"
                  + (f". The same runs were asked for {', '.join(gone)}, too, which {'are' if len(gone) > 1 else 'is'} not here: "
                     "gone, or skipped because the configuration has no such section" if gone else ""))
        if links:
            print(f"NOT CHECKED: {len(links)} link(s) to folders, which are not followed: "
                  + ", ".join(f.relative_to(target).as_posix() for f in links[:3]) + (", ..." if len(links) > 3 else ""))
        for folder in notes:
            print(f"NOTE: a run in {display_path(folder)} was stopped, or goes on. Until the same steps have run again there, to "
                  "their end, files that it made again can be given above as CHANGED or MISSING")
        if alone:
            names = [f.relative_to(target).as_posix() for f in alone[:3]]
            for m in pv.manifests_gone(every):         # only when files are left over: else nothing depends on it
                n = sum(f.is_relative_to(pv.manifest_base(m)) for f in alone)
                if n:
                    counts["missing"] += 1
                    print(f"  MISSING  manifest   {m.relative_to(target).as_posix()}  (of an earlier run; it can list some of the {n} files "
                          "below that are not checked. Put the folder _superseded/ back, or copy it again with the archive; or run all "
                          "steps again with --force, then qa_full_run if it was used)")
            print(f"NOT CHECKED: {len(alone)} file(s) that no manifest below this folder lists: " + ", ".join(names)
                  + (", ..." if len(alone) > 3 else "") + " (made by a run that was stopped or by a tool that writes no "
                  "manifest, or put there by somebody; the same run again, to its end, lists the files of the stopped one; or the "
                  "folder _superseded/ is not there, which holds the manifests of earlier runs)")
    current = [m for m in every if "_superseded" not in m.relative_to(shown_base).parts] or every
    steps = steps_not_ok(current, [m for m in every if m not in current], marks)
    for folder, step, word in steps:
        where = folder.relative_to(shown_base).as_posix() if folder.is_relative_to(shown_base) else folder.name
        print(f"  STEP     {word:<12s} {step}  (in {where}/: {_STEP_WORDS.get(word, 'it did not end with ok')}. Read its messages, and run it again)")
    bad = counts["data_bad"] + counts["record_bad"] + counts["missing"]
    print(f"verify: {len(manifests) + len(earlier)} manifest(s), {counts['files']} files; "
          f"{counts['data_bad']} data file(s) changed, "
          + (f"{counts['record_bad']} run-record file(s) damaged or edited, " if counts["record_bad"] else "") +
          f"{counts['missing']} missing; {counts['record_changed']} run-record file(s) changed (not counted)"
          + (f"; {counts['earlier']} file(s) checked against an earlier run's manifest" if counts["earlier"] else "")
          + (f"; {left_out} superseded manifest(s) not checked (--include-superseded)" if left_out else "")
          + (f"; {len(steps)} step(s) did not end well" if steps else "")
          + (": DIFFERENCES FOUND" if bad else ": the files match their manifests, but NOT EVERY STEP ENDED WELL" if steps else f": OK for the files checked; {len(alone)} file(s) NOT CHECKED" if alone else ": OK"))
    return 1 if bad or steps else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the exit code (see the module header)."""
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as err:
        return int(err.code or 0)
    pv.show_every_name()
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
