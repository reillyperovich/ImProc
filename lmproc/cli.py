# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.cli - run the pipeline.

    conda activate lmproc                                   # environment-lmproc.yml
    cd <ImProc clone>                                       # run from the repository root
    python -m lmproc --config <pipeline.yaml>                       # all steps
    python -m lmproc --config <pipeline.yaml> --steps catalog       # review sessions.csv first
    python -m lmproc --config <pipeline.yaml> --steps convert,render,report
    python -m lmproc ... --match "<regex>"      # only sources whose path matches (regex)
    python -m lmproc ... --match-base "<regex>$"   # only series whose output base name matches (regex)
    python -m lmproc ... --limit 3              # first N series (smoke test)
    python -m lmproc ... --force                # redo series already verified
    python -m lmproc ... --jobs 2               # convert: 2 source files at a time, each in its own process
    python -m lmproc ... --steps analyse        # per-micrograph analysis figures (lmproc/analysis.py,
                                                # spectral.py, flim.py; config/lmproc/blocks/analysis.yaml)
                                                # + one combined PDF per micrograph (lmproc/combine.py)
    python -m lmproc ... --steps analyse --combine   # only (re)build <base>__analysis_ALL.pdf
    python -m lmproc ... --identical-bytes      # no run id or time in the record embedded in PNG, OME-TIFF
                                                # and PDF outputs, so two runs write the same bytes
                                                # (also IMPROC_IDENTICAL_BYTES=1; docs/PROVENANCE.md)
    python -m lmproc --version                  # the version, and nothing else
    python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file> --out <folder>
                                                # check an OME-TIFF written by any converter against its
                                                # vendor source (lmproc/verify_cli.py; exit code 0 verified,
                                                # 1 not verified, 2 wrong input or refused layout)

Re-running is safe and resumes: a series whose verified OME-TIFF exists unchanged
(same size and same SHA-256 as recorded in its conversion.json; the file is read
once for this) is skipped unless --force. An output that differs from its record
is named in the log ("NOT ACCEPTED AS DONE") and converted again; the present
file is moved to _superseded/ and its record is replaced at once by one with
status FAILED_NOT_CONVERTED (since 1.3.1), so that the tables say "failed" until
the new conversion is verified. A record written by 1.2.0 or earlier holds no
SHA-256: its series is taken as done only when the run manifest of the run that
converted it lists the record and the size and SHA-256 that the file has now
("ACCEPTED AS DONE"; the SHA-256 is then written into the record), otherwise it
is converted again (its output stays when the source file cannot be opened). 'analyse'
skips a series whose <base>__analysis.json records status ok for the same
OME-TIFF (bytes + plane SHA-256 digest) unless --force.
Everything printed is also appended to <work_dir>/run.log.

Configuration: copy config/lmproc/pipeline.example.yaml to a folder OUTSIDE this
repository (from an installed package: python -m improc templates lmproc --out <file>)
and fill in every '<placeholder>'. The command line refuses a
configuration that still holds a placeholder, and refuses a work_dir, output_root,
config_dir or analysis.output_root inside the repository (no data or result may be
committed) or inside one of the source folders (no output is written into the data), and an
analysis.combined_dir that is not a plain folder name. A relative config_dir is relative to the
folder of the configuration file.
A key that the template (and the analysis/FLIM blocks) does not know, or an unknown --steps name, is refused
too: a misspelling would otherwise leave the default in force without notice.
Exit code: 0 = every requested step ran and no item failed; 1 = at least one item failed (a series in convert,
render, analyse or combine; a member of a display group that cannot be rendered on the group's range (since
1.2.0) or whose earlier PNGs are on another range than those of this run (since 1.4.1); an unreadable vendor file or source folder in catalog; a failed series counted by
report), nothing was selected or there is no series to convert (also a catalog step that finds no image series
at all, since 1.3.1 with a message and no traceback), convert, render or analyse was asked for without catalog and the
catalogue is that of another place (a copied or moved archive; since 1.4.0: nothing is done), the run stopped with an exception (counts per
step in run.log and the step tables), a run manifest (improc_manifest.json) could not be written (since 1.2.0), or
an output path would be longer than 250 characters: the series concerned are held, listed in path_too_long.csv and not
converted, and the run goes on (up to 1.3.1 it stopped); when every series is concerned, the run stops with a message
that says by how many characters to shorten output_root or analysis.output_root;
2 = wrong command line (including an invalid --match / --match-base regular
expression, a negative --limit or a value of IMPROC_IDENTICAL_BYTES other than 0 or 1) or configuration, or the run could not start (work_dir not writable or
in use by another run, JVM not started); nothing was run. --limit 0, like no --limit, means no limit.
130 = stopped with Ctrl+C, 5 seconds after it at the latest: what was not finished is not recorded as failed. The last line
of run.log begins with "run stopped (Ctrl+C"; it is missing when Java was busy for longer than these 5 seconds. After a stop
while the run manifests were written, that line stands behind "run ended: every requested step ran" or "exit code 1: ...".
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pandas as pd
import yaml

from . import __version__, one_run
from .bf import ends_after_ctrl_c, not_the_tested_bioformats
from .combine import ALL_SUFFIX
from .naming import MAX_OUTPUT_PATH, OutputPathTooLong, SeriesOfRows, lp
from .scalebar import holds_along_x_only
from .tables import SessionsTableError, earlier_table, name_unreadable_manifests, read_sessions, save_table, set_aside_changed, tables_in_use
from improc import provenance as _prov   # disclosed provenance record manifest (docs/PROVENANCE.md)


GIT_TIMEOUT_S = 20                               # each git call has its own limit
GIT_CHECK_FOLDERS = ("lmproc", "config/lmproc")  # the folders whose local changes mark the commit as -dirty


def _git(repo_dir: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)


def git_commit_state(repo_dir: str, tree_lmproc: str | None = None) -> dict:
    """The commit of the checkout and the outcome of the check for local changes in GIT_CHECK_FOLDERS.

    Returns {"git_commit": <short id>, <short id>-dirty or None,
             "git_check": "clean", "local changes" or "not checked: <reason>",
             "log": one line for run.log when a commit was read and the check gave no answer, else None}.

    A commit that was read is kept whatever the check does. The check takes no lock in the checkout: the tree
    ids that git holds for the commit (object lookups) are compared with git_tree_sha() of the folders. Only
    when they differ, or cannot be compared, git is asked with `git --no-optional-locks status`, which does
    not write .git/index; it decides, so a file that git ignores is not a local change. A change of line
    endings alone is not a local change either (git_tree_sha() reads text as LF).
    tree_lmproc: git_tree_sha() of <repo_dir>/lmproc when the caller has computed it.
    """
    state = {"git_commit": None, "git_check": "not checked: no commit was read", "log": None}
    try:                                          # 12 characters: the length that git takes by itself depends on the clone (known issue 287)
        r = _git(repo_dir, "rev-parse", "--short=12", "HEAD")
        commit = r.stdout.strip() if r.returncode == 0 else ""
    except Exception as e:                        # no git, no answer in time
        state["git_check"] = f"not checked: no commit was read ({type(e).__name__})"
        return state
    if not commit:                                # not a git checkout, or no commit yet
        return state
    state["git_commit"] = commit
    try:
        changed = _git_local_changes(repo_dir, tree_lmproc)
    except subprocess.TimeoutExpired:
        reason = f"did not answer within {GIT_TIMEOUT_S} s"
    except Exception as e:
        reason = f"failed ({type(e).__name__}: {e})".replace("\n", " ")[:200]
    else:
        state["git_check"] = "local changes" if changed else "clean"
        if changed:
            state["git_commit"] = commit + "-dirty"
        return state
    state["git_check"] = f"not checked: the check for local changes {reason}"
    state["log"] = (f"git: the check for local changes {reason}; the commit is recorded as read ({commit}); "
                    "git_tree_lmproc in run_config.used.yaml identifies the code")
    return state


def _git_local_changes(repo_dir: str, tree_lmproc: str | None = None) -> bool:
    """True when GIT_CHECK_FOLDERS differ from the commit. Raises when git gives no answer."""
    try:
        r = _git(repo_dir, "rev-parse", *("HEAD:./" + f for f in GIT_CHECK_FOLDERS))
        in_commit = r.stdout.split() if r.returncode == 0 else []
        if len(in_commit) == len(GIT_CHECK_FOLDERS):
            here = [tree_lmproc if f == "lmproc" and tree_lmproc else git_tree_sha(os.path.join(repo_dir, *f.split("/")))
                    for f in GIT_CHECK_FOLDERS]
            if here == in_commit:
                return False
    except subprocess.TimeoutExpired:
        raise
    except Exception:                             # the comparison cannot be made: git decides below
        pass
    r = _git(repo_dir, "--no-optional-locks", "status", "--porcelain", "--", *GIT_CHECK_FOLDERS)
    if r.returncode != 0:
        raise RuntimeError(f"git status: exit code {r.returncode}: {r.stderr.strip()}")
    return bool(r.stdout.strip())


def collect_versions(repo_dir: str, git_state: dict | None = None) -> dict:
    """Versions of the run. git_state: when given, it receives "git_check" and "log" of git_commit_state();
    these are not part of the versions, which are written into outputs that must not vary between runs."""
    from .bf import bf_version
    v = {"lmproc": __version__, "python": sys.version.split()[0], **bf_version()}
    for mod, name in (("numpy", "numpy"), ("tifffile", "tifffile"), ("imagecodecs", "imagecodecs"),
                      ("PIL", "pillow"), ("liffile", "liffile"), ("nd2", "nd2"), ("h5py", "h5py"), ("jpype", "jpype"),
                      ("pandas", "pandas"), ("zarr", "zarr"), ("czifile", "czifile"), ("oiffile", "oiffile")):
        try:
            m = __import__(mod)
            v[name] = getattr(m, "__version__", "?")
        except ImportError:
            v[name] = None
        except Exception as e:                    # installed for another version of a package that it needs, for example
            v[name] = f"cannot be loaded ({type(e).__name__})"
    try:
        from jpype import java
        v["java"] = str(java.lang.System.getProperty("java.version"))
    except Exception:
        pass
    # Content hash of the code, computed exactly as git computes a tree id
    # (text normalised to LF, as .gitattributes stores it). It equals
    # `git rev-parse <commit>:lmproc` for the commit holding this code, so a run
    # is tied to its code without needing a git checkout.
    tree = git_tree_sha(os.path.join(repo_dir, "lmproc"))
    state = git_commit_state(repo_dir, tree)
    v["git_commit"] = state["git_commit"]
    v["git_tree_lmproc"] = tree
    if git_state is not None:
        git_state.update(git_check=state["git_check"], log=state["log"])
    return v


def git_tree_sha(path: str) -> str:
    import hashlib
    entries = []
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if name in ("__pycache__",) or name.endswith(".pyc"):
            continue
        if os.path.isdir(p):
            entries.append((name + "/", b"40000 " + name.encode() + b"\0" + bytes.fromhex(git_tree_sha(p))))
        else:
            data = open(p, "rb").read().replace(b"\r\n", b"\n")
            sha = hashlib.sha1(b"blob %d\0" % len(data) + data).digest()
            entries.append((name, b"100644 " + name.encode() + b"\0" + sha))
    body = b"".join(e for _, e in sorted(entries, key=lambda x: x[0].encode()))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


def archive_previous_tables(wd: str) -> None:
    """Rule: nothing is deleted or overwritten. Tables from an earlier run
    (catalogue, reports, manifests) are COPIED to _superseded/<UTC time>/ before
    this run rewrites them, so every earlier version is kept. run.log and source_hashes.csv are append-only."""
    keep = {"run.log", "source_hashes.csv"}
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = os.path.join(wd, "_superseded", stamp)
    for sub in ("", "reports"):
        d = os.path.join(wd, sub)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if os.path.isfile(p) and name not in keep and name.endswith((".csv", ".json", ".yaml", ".md")):
                os.makedirs(lp(os.path.join(dst, sub)), exist_ok=True)       # up to 75 characters longer than work_dir
                shutil.copy2(lp(p), lp(os.path.join(dst, sub, name)))        # copy: later steps still read it


# the tables in <work_dir>/ that are noted whenever a run writes them (lmproc.tables.save_table, dedupe.add_hash_row)
NOTED_TABLES = frozenset((
    "access_denied.csv", "excluded_paths.csv", "catalog_files.csv", "catalog_series.csv", "derived_not_reprocessed.csv",
    "missing_pixel_data.csv", "duplicates.csv", "folder_date_issues.csv", "path_too_long.csv", "source_checks.csv",
    "display_ranges.csv", "png_skipped.csv", "scale_bars.csv", "scale_bar_missing.csv", "content_hashes.csv",
    "earlier_images.csv"))
# those in <work_dir>/reports/; qa_*.csv, qa_summary.json and flim_fit_summary.csv there are those of lmproc.tools.qa_full_run
NOTED_REPORTS = frozenset(("analysis_index.csv", "analysis_skipped.csv", "spectral_missing.csv", "qa_combined_pdfs.csv"))


def is_noted_or_not_ours(rel: str, steps, made_by=()) -> bool:
    """For improc.provenance.write_run_manifests: whether the file `rel` of an output folder is one that a run with these
    steps does not write, or that it notes (note_finished) or moves aside whenever it does. When such a file has other
    bytes than a manifest lists, and the run did neither, something else changed it. made_by: the steps of the manifests that
    list it. False for a file that LmProc does not know."""
    *folders, name = rel.split("/")
    folder = folders[-1] if folders else ""
    if made_by and all(str(step).startswith("qc.") for step in made_by):          # a step of lmproc.qc made it
        return True
    if folders == ["reports"]:                    # in work_dir; `report` writes the others without a note
        return "report" not in steps or name in NOTED_REPORTS or name.startswith("qa_") or name == "flim_fit_summary.csv"
    return (folder in ("tif", "_failed", "meta", "png", "analysis", "reports")    # these reports: of an earlier work_dir
            or name.endswith(ALL_SUFFIX) or name in NOTED_TABLES)


@ends_after_ctrl_c()
def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "verify":              # the step `verify` takes files, not a run configuration
        from .verify_cli import main as verify_main
        return verify_main(argv[1:])
    held = []                                     # the lock of work_dir (lmproc.one_run)
    try:
        return _main(argv, held)
    finally:
        one_run.release(held)


def _main(argv: list, held: list):
    ap = argparse.ArgumentParser(prog="lmproc", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"lmproc {__version__}")
    ap.add_argument("--config", required=True,
                    help="run configuration (a filled-in copy of config/lmproc/pipeline.example.yaml, "
                         "kept outside this repository)")
    ap.add_argument("--steps", default="catalog,convert,render,analyse,report")
    ap.add_argument("--match", default=None, help="regex on source path")
    ap.add_argument("--match-base", default=None,
                    help="regex on the series output base name (catalogue column out_base); "
                         "selects single series inside a multi-series file such as a .lif")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--jobs", type=int, default=None,
                    help="convert: number of worker processes, one source file each at a time (default: "
                         "convert.jobs of the configuration, else 1 = no worker process); outputs, records and "
                         "tables are the same for every value")
    ap.add_argument("--combine", action="store_true",
                    help="with --steps analyse: only (re)build the combined per-micrograph PDFs "
                         "<base>__analysis_ALL.pdf (no re-analysis); they are also built after every analyse run")
    _prov.add_identical_bytes_argument(ap)
    a = ap.parse_args(argv)

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _prov.show_every_name()
    try:                                          # --identical-bytes / IMPROC_IDENTICAL_BYTES (exit code 2 if unknown)
        same_bytes = _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"lmproc: {e}", file=sys.stderr)
        return 2
    try:                                          # wrong command line or configuration: exit code 2, nothing started
        steps = parse_steps(a.steps)
        check_selection(a)
        cfg = load_config(a.config, repo)
    except (ConfigError, OSError) as e:
        print(f"lmproc: {e}", file=sys.stderr)
        return 2
    wd = cfg["work_dir"]
    try:                                          # before snapshot_roots, which takes the notes of a run that still works for those of a stopped one
        held += one_run.hold(wd)
    except one_run.InUse as e:
        print(f"lmproc: {e}", file=sys.stderr)
        return 2
    # provenance: one improc_manifest.json per output root, listing the files this run created or changed
    prov_roots = [wd, cfg.get("output_root"), (cfg.get("analysis") or {}).get("output_root")]
    _prov.start_run(a.config)

    def analysis_settings():                      # with those of the file named in analysis_config; "_...": paths
        from .analysis import settings
        return {k: v for k, v in settings(cfg, repo).items() if not k.startswith("_")}
    _prov.note_settings(cfg, analysis_settings, {k: v for k, v in vars(a).items() if k not in ("config", "jobs", "identical_bytes")})
    prov_before = _prov.snapshot_roots(prov_roots, "lmproc", ",".join(steps))
    try:                                          # both folders exist before any step starts: `catalog` writes
        os.makedirs(wd, exist_ok=True)            # sessions.csv into config_dir only after all files are probed
        os.makedirs(cfg["config_dir"], exist_ok=True)
    except OSError as e:
        print(f"lmproc: cannot create work_dir or config_dir: {e}", file=sys.stderr)
        return 2
    in_use = tables_in_use(steps, wd, cfg["config_dir"])
    if in_use:
        print(f"lmproc: {len(in_use)} table(s) in {wd} or {cfg['config_dir']} that this run writes cannot be replaced now: {', '.join(in_use)}. Are they open in another program, for "
              "example a spreadsheet program? Close them and start again. Nothing was run.", file=sys.stderr)
        return 2
    try:
        logf = open(os.path.join(wd, "run.log"), "a", encoding="utf8")
    except OSError as e:
        print(f"lmproc: cannot write run.log into work_dir: {e}", file=sys.stderr)
        return 2

    def log(*x, at=None):                         # at: the time of a line made earlier in a worker process
        msg = f"[{at or dt.datetime.now():%Y-%m-%d %H:%M:%S}] " + " ".join(str(i) for i in x)
        logf.write(msg + "\n")                    # first: the console can be gone (a program behind `|` that has ended)
        logf.flush()
        print(msg, flush=True)

    def write_manifests():
        return _prov.write_run_manifests(prov_roots, prov_before, "lmproc", ",".join(steps),
                                         lambda rel, made_by: is_noted_or_not_ours(rel, steps, made_by))

    def stopped() -> int:
        nonlocal logf
        with contextlib.suppress(OSError):        # Ctrl+C ends the program behind `|` too
            if logf.closed:                       # stopped while the manifests were written
                logf = open(os.path.join(wd, "run.log"), "a", encoding="utf8")
            log("run stopped (Ctrl+C or a signal to end): what was not finished is not recorded as failed")
        logf.close()
        return 130

    jvm_gone = None
    try:                                          # could not start (nothing was run): exit code 2, one line
        archive_previous_tables(wd)
        from .bf import jvm_gone, start_jvm, stop_if_jvm_gone
        start_jvm(cfg.get("jvm_heap", "1g"))
        git_state = {}
        versions = collect_versions(repo, git_state)
        with open(os.path.join(wd, "run_config.used.yaml"), "w", encoding="utf8") as fh:
            yaml.safe_dump({"config": cfg, "versions": versions, "argv": sys.argv,
                            "git_check": git_state.get("git_check", "not checked: no outcome was reported")},
                           fh, sort_keys=False)
    except (Exception, KeyboardInterrupt) as e:
        if isinstance(e, KeyboardInterrupt) or (jvm_gone and jvm_gone()):
            return stopped()
        msg = f"lmproc: could not start, nothing was run: {type(e).__name__}: {e}".replace("\n", " ")[:500]
        print(msg, file=sys.stderr)
        logf.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
        logf.close()
        return 2
    log("lmproc", versions.get("lmproc"), "git", versions.get("git_commit"), "Bio-Formats", versions.get("bioformats"))
    other_release = not_the_tested_bioformats(versions)
    if other_release:
        log(f"WARNING: {other_release}")
    if git_state.get("log"):
        log(git_state["log"])
    log("identical bytes: " + ("on (--identical-bytes or IMPROC_IDENTICAL_BYTES=1): the record embedded in outputs "
                               "holds no run id or time"
                               if same_bytes else "off: the record embedded in outputs carries the run id and time"))
    try:
        try:
            try:
                failed = run_steps(a, cfg, wd, steps, versions, log) or {}
            finally:
                stop_if_jvm_gone()                    # an error for this reason is no error of the run
        except OutputPathTooLong as e:                # a planned stop of the catalogue: the message says what to do
            log(f"catalog stopped: {e}")
            log("exit code 1: catalog_files.csv and catalog_series.csv were not written and no later step ran; "
                "see the line above")
            logf.close()
            write_manifests()
            return 1
        except SessionsTableError as e:               # a table that a person writes: the message says what to put right
            log(f"STOPPED: {e}")
            log("exit code 1: nothing was catalogued or converted; see the line above")
            logf.close()
            write_manifests()
            return 1
        except Exception:
            import traceback
            log("FATAL: run stopped by an exception; traceback follows\n" + traceback.format_exc().rstrip())
            log("exit code 1: the run was stopped by an exception (traceback above)")
            logf.close()
            write_manifests()
            raise
        n_failed = sum(failed.values())
        if n_failed:
            log(f"exit code 1: failed or not verified: {', '.join(f'{k} {v}' for k, v in failed.items() if v)}; "
                "see run.log and the step tables in <work_dir>/reports")
        else:                                         # so that a run that was stopped is seen: it has no last line of these
            log("run ended: every requested step ran")
        logf.close()                                  # before the manifest, which holds the SHA-256 of run.log
        manifests = write_manifests()
        for line in manifests.lines():
            print(line, flush=True)
        if manifests.failed:                          # since 1.2.0: a run without its manifest is not a complete run
            line = (f"exit code 1: {len(manifests.failed)} run manifest(s) not written: "
                    + "; ".join(f"{root}: {why}" for root, why in manifests.failed))
            print(f"lmproc: {line}", file=sys.stderr, flush=True)
            with contextlib.suppress(OSError), open(os.path.join(wd, "run.log"), "a", encoding="utf8") as fh:
                fh.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {line}\n")
            return 1
        return 1 if n_failed else 0
    except KeyboardInterrupt:                     # not reached when Java is busy for longer (ends_after_ctrl_c)
        return stopped()


class ConfigError(ValueError):
    """The run configuration holds a template placeholder or an unknown key, or points into the repository."""


# values of convert.on_pixel_size_mismatch (lmproc.verify.PIXEL_SIZE_POLICIES; repeated here so that the check of
# a configuration needs no Java and no import of the conversion code; a test keeps the two equal)
PIXEL_SIZE_POLICIES = ("refuse", "ome", "vendor")
SOURCE_POLICIES = {"on_incomplete_source": "refuse",       # convert.<key>: default; both take the same two values
                   "on_suspect_source": "convert"}         # (lmproc/jobs.py)
STEPS = ("catalog", "convert", "render", "analyse", "report")     # 'analyze' is accepted as 'analyse'


def parse_steps(text: str) -> list:
    """--steps value -> list of step names; raises ConfigError naming every unknown step."""
    steps = [s.strip() for s in str(text).split(",") if s.strip()]
    steps = ["analyse" if s == "analyze" else s for s in steps]
    bad = [s for s in steps if s not in STEPS]
    if bad or not steps:
        raise ConfigError(f"unknown step(s) {bad or [text]}; valid steps: {', '.join(STEPS)}")
    return steps


def check_selection(a) -> None:
    """Refuse an invalid --match / --match-base regular expression and a negative --limit (ConfigError, exit
    code 2) before anything starts. --limit 0 keeps its meaning 'no limit', as an absent --limit."""
    for opt, rx in (("--match", getattr(a, "match", None)), ("--match-base", getattr(a, "match_base", None))):
        if rx:
            try:
                re.compile(rx, re.I)
            except re.error as e:
                raise ConfigError(f"{opt} {rx!r} is not a valid regular expression: {e}") from None
    if getattr(a, "limit", None) is not None and a.limit < 0:
        raise ConfigError(f"--limit {a.limit}: must be 0 (no limit) or a positive number of series")
    if getattr(a, "jobs", None) is not None and a.jobs < 1:
        raise ConfigError(f"--jobs {a.jobs}: must be 1 (no worker process) or a larger whole number")


def convert_jobs(a, cfg: dict) -> int:
    """Number of worker processes for convert: --jobs, else convert.jobs of the configuration, else 1."""
    n = getattr(a, "jobs", None)
    return int(n if n is not None else (cfg.get("convert") or {}).get("jobs", 1))


def size_setting(cfg: dict) -> str:
    """convert.on_pixel_size_mismatch of this run."""
    return str((cfg.get("convert") or {}).get("on_pixel_size_mismatch", "refuse"))


# A template placeholder is a value that BEGINS with '<name>' ('<data-root>', '<output-root>/_pipeline').
# Regular-expression values of the template never begin with '<'.
_PLACEHOLDER = re.compile(r"^<[^<>]+>")


def placeholders(obj, where: str = "") -> list:
    """Dotted keys of every text value that is still a '<placeholder>' of the template."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += placeholders(v, f"{where}.{k}" if where else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += placeholders(v, f"{where}[{i}]")
    elif isinstance(obj, str) and _PLACEHOLDER.match(obj.strip()):
        out.append(where)
    return out


def _inside(path: str, repo: str) -> bool:
    p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(repo))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def plain_folder_name(name) -> bool:
    """True for a non-empty folder name without a path separator ('/' or '\\'), drive or root, other than
    '.' and '..' (the rule for analysis.combined_dir)."""
    if not isinstance(name, str):
        return False
    n = name.strip()
    return bool(n) and n == name and n not in (".", "..") and not any(c in n for c in "/\\:") \
        and not os.path.isabs(n)


def check_config(cfg: dict, repo: str, where: str = "configuration") -> dict:
    """Refuse unfilled placeholders, unknown (misspelt) keys, output folders inside the repository or inside a
    source folder, an analysis.combined_dir that is not a plain folder name, values that no step can use (lmproc/config_values.py)
    and a faulty file in analysis_config.
    Returns cfg unchanged; raises ConfigError with every problem listed."""
    if not isinstance(cfg, dict):
        raise ConfigError(f"{where}: not a YAML mapping")
    problems = [f"'{k}' still holds a template placeholder" for k in placeholders(cfg)]
    problems += [f"'{k}' is not a known configuration key (misspelt? valid keys: {TEMPLATE} and the analysis/FLIM blocks)"
                 for k in unknown_keys(cfg, allowed_keys(repo))]
    for key in ("work_dir", "output_root", "config_dir"):
        if not isinstance(cfg.get(key), str) or not cfg[key].strip():
            problems.append(f"'{key}' is missing")
    jobs = (cfg.get("convert") or {}).get("jobs", 1) if isinstance(cfg.get("convert"), (dict, type(None))) else 1
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        problems.append(f"'convert.jobs' is {jobs!r}; it must be 1 (no worker process) or a larger whole number")
    policy = (cfg.get("convert") or {}).get("on_pixel_size_mismatch", "refuse") \
        if isinstance(cfg.get("convert") or {}, dict) else None
    if policy not in PIXEL_SIZE_POLICIES:
        problems.append(f"'convert.on_pixel_size_mismatch' is {policy!r}; valid values: "
                        + ", ".join(PIXEL_SIZE_POLICIES))
    for key, default in SOURCE_POLICIES.items():
        policy = (cfg.get("convert") or {}).get(key, default) if isinstance(cfg.get("convert") or {}, dict) else None
        if policy not in ("refuse", "convert"):
            problems.append(f"'convert.{key}' is {policy!r}; valid values: refuse, convert")
    from .config_values import value_problems
    problems += value_problems(cfg, allowed_keys(repo))
    block, block_problems = analysis_block(cfg, repo)
    problems += block_problems
    ana = {**block, **{k: v for k, v in cfg["analysis"].items() if v is not None}} if isinstance(cfg.get("analysis"), dict) else block
    outs = [("work_dir", cfg.get("work_dir")), ("output_root", cfg.get("output_root")),
            ("config_dir", cfg.get("config_dir")), ("analysis.output_root", ana.get("output_root"))]
    for key, val in outs:
        if isinstance(val, str) and val.strip() and not _PLACEHOLDER.match(val.strip()) and _inside(val, repo):
            problems.append(f"'{key}' ({val}) is inside the code repository; choose a folder outside it")
    # an output folder inside (or equal to) a source folder: outputs would be written into the data
    srcs = [x for x in (cfg.get("sources") or []) if isinstance(x, str) and x.strip()
            and not _PLACEHOLDER.match(x.strip())] if isinstance(cfg.get("sources"), list) else []
    for key, val in outs:
        if not (isinstance(val, str) and val.strip() and not _PLACEHOLDER.match(val.strip())):
            continue
        for src in srcs:
            if _inside(val, src):
                problems.append(f"'{key}' ({val}) is inside the source folder {src}; outputs must not be written "
                                "into a source folder")
                break
    if isinstance(cfg.get("render"), dict):
        from .render import check_display_groups
        problems += check_display_groups(cfg["render"].get("display_groups"))
    cdir = ana.get("combined_dir")
    if cdir is not None and not plain_folder_name(cdir):
        problems.append(f"'analysis.combined_dir' ({cdir!r}) must be a plain folder name (no path separator, "
                        "not absolute, not '.' or '..')")
    if problems:
        raise ConfigError(f"{where}: " + "; ".join(problems))
    return cfg


def analysis_block(cfg: dict, repo: str) -> tuple:
    """(the section 'analysis' of the file that analysis_config names, the problems of that file). Up to 1.4.0 nothing looked at
    this file: with a wrong path, a misspelt key or without the heading 'analysis:' the default parameters were in force and
    no message said so (KNOWN_ISSUES 183)."""
    from .analysis import block_file
    from .config_values import background_problems, type_problems
    name = cfg.get("analysis_config")
    if not name or not isinstance(name, str) or _PLACEHOLDER.match(name.strip()):        # another type: value_problems
        return {}, []
    path = block_file(cfg, repo)
    where = f"'analysis_config' ({path})"
    if not os.path.isfile(path):
        return {}, [f"{where}: there is no such file" + ("" if os.path.isabs(name) else
                                                        "; a relative path is looked for in the folder of the program, so write the whole path")]
    try:
        with open(path, encoding="utf8") as fh:
            block = yaml.safe_load(fh)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        return {}, [f"{where}: {_why_not_read(e)}"]
    if not isinstance(block, dict) or not isinstance(block.get("analysis"), dict):
        return {}, [f"{where}: it needs the heading 'analysis:', with the parameters below it"]
    allowed = {"analysis": allowed_keys(repo)["analysis"]}
    problems = [f"'{k}' still holds a template placeholder" for k in placeholders(block)]
    problems += [f"'{k}' is not a known key of this file (misspelt, or not below its heading?)" for k in unknown_keys(block, allowed)]
    return block["analysis"], [f"{where}: {p}" for p in problems + type_problems(block, allowed) + background_problems(block)]


def _why_not_read(e: Exception) -> str:
    if isinstance(e, UnicodeDecodeError):
        return "not a text in UTF-8; save the file with the encoding UTF-8 (in an editor: Save as, Encoding)"
    return ("not valid YAML: " if isinstance(e, yaml.YAMLError) else "") + " ".join(str(e).split())


# ---------------------------------------------------------------------------------------------------------------
# Unknown configuration keys (a misspelt key must not pass silently: it would leave the default in force)
# ---------------------------------------------------------------------------------------------------------------
# Children of these keys are data (paths, commit ids, organism codes), not settings; they are not checked.
FREE_MAPPINGS = {"exclude_reasons", "code_commits", "naming.organisms", "naming.organism_names",
                 "render.display_groups"}      # group names; each group is checked by render.check_display_groups
TEMPLATE = os.path.join("config", "lmproc", "pipeline.example.yaml")


def template_path(repo: str) -> str | None:
    """The LmProc template to read the allowed keys from: `<repo>/config/lmproc/pipeline.example.yaml` when it
    exists (a clone; its own copy always wins), else the copy installed with the package
    (improc/_config/lmproc/pipeline.example.yaml, see improc.resources), else None."""
    p = os.path.join(repo, TEMPLATE)
    if os.path.isfile(p):
        return p
    from improc import resources as _rs
    q = _rs.candidates(TEMPLATE.replace(os.sep, "/"))[1]
    return q if os.path.isfile(q) else None


def allowed_keys(repo: str) -> dict:
    """Tree of the keys a run configuration may hold: every key of the template
    (config/lmproc/pipeline.example.yaml), the analysis block keys of lmproc.analysis.DEFAULTS (under 'analysis'),
    and the FLIM keys of lmproc.flim.DEFAULTS (under 'analysis.flim' and, for a standalone FLIM run, 'flim')."""
    import copy
    from . import analysis as an
    from . import flim as fl
    path = template_path(repo)
    if path is None:
        # The template is the list of keys a run configuration may hold, so a run cannot be checked
        # without it. A clone has it under config/, an installed package a copy under improc/_config/
        # (improc.resources); neither is present only in an incomplete installation.
        raise ConfigError(
            f"the configuration template {TEMPLATE} was found neither under {repo} nor in the installed "
            "package (improc/_config); the installation is incomplete.\n"
            "Reinstall the package, or run from a clone of the release, which carries the templates:\n"
            f"    git clone --branch v{__version__} --depth 1 https://github.com/reillyperovich/ImProc.git\n"
            "    cd ImProc\n"
            "    python -m lmproc --config <your pipeline.yaml> --steps <names>\n"
            "See docs/INSTALL.md."
        )
    with open(path, encoding="utf8") as fh:
        tree = yaml.safe_load(fh) or {}
    tree = copy.deepcopy(tree)
    ana = copy.deepcopy(an.DEFAULTS)
    for background in ana["intensity"]["background"].values():          # both methods for every class of detector: up to 1.4.2 `value` was refused for a camera
        background.update({k: v for k, v in (("percentile", 1.0), ("value", 0.0)) if k not in background})
    ana["flim"] = copy.deepcopy(fl.DEFAULTS)
    if isinstance(tree.get("analysis"), dict):
        ana.update({k: v for k, v in tree["analysis"].items() if k not in ana})
    tree["analysis"] = ana
    tree["flim"] = copy.deepcopy(fl.DEFAULTS)
    return tree


def unknown_keys(cfg: dict, allowed: dict, where: str = "") -> list:
    """Dotted names of keys in cfg that the allowed tree does not have (recursing into mappings only)."""
    out = []
    if not isinstance(cfg, dict) or not isinstance(allowed, dict):
        return out
    for k, v in cfg.items():
        name = f"{where}.{k}" if where else str(k)
        if where in FREE_MAPPINGS:
            continue
        if k not in allowed:
            out.append(name)
        elif isinstance(v, dict) and isinstance(allowed[k], dict) and name not in FREE_MAPPINGS:
            out += unknown_keys(v, allowed[k], name)
    return out


def load_config(path: str, repo: str) -> dict:
    """Read the run configuration, resolve a relative config_dir against the folder of
    the configuration file, and check it (check_config). A file that is not valid YAML is a ConfigError."""
    with open(path, encoding="utf8") as fh:
        try:
            cfg = yaml.safe_load(fh)
        except (yaml.YAMLError, UnicodeDecodeError) as e:
            raise ConfigError(f"{path}: {_why_not_read(e)}") from None
    if isinstance(cfg, dict) and isinstance(cfg.get("config_dir"), str) and cfg["config_dir"].strip() \
            and not _PLACEHOLDER.match(cfg["config_dir"].strip()) and not os.path.isabs(cfg["config_dir"]):
        cfg["config_dir"] = os.path.join(os.path.dirname(os.path.abspath(path)), cfg["config_dir"])
    return check_config(cfg, repo, where=path)


def _searches(values: pd.Series, rx: str) -> pd.Series:
    """True where the case-insensitive regular expression `rx` is found in the value (re.search; a missing value
    never matches). Used instead of Series.str.contains, which warns (pandas UserWarning "has match groups")
    whenever the expression holds a group, such as '(a|b)'; the rows selected are the same."""
    from .dedupe import one_form
    pattern = re.compile(one_form(rx), re.I)
    return values.map(lambda v: isinstance(v, str) and pattern.search(one_form(v)) is not None).astype(bool)


def select_todo(todo: pd.DataFrame, match: str | None, match_base: str | None) -> pd.DataFrame:
    """--match (regex on source path) and --match-base (regex on out_base),
    both case-insensitive; both must hold when both are given."""
    if match:
        todo = todo[_searches(todo.path, match)]
    if match_base:
        todo = todo[_searches(todo.out_base.astype(str), match_base)]
    return todo


def earlier_catalogue(todo, steps, cfg) -> bool:
    """Whether this run would draw scale bars by a catalogue of 1.4.0 or before (todo: its selected rows).

    Those versions compared the pixel size of some formats only with the one that the file states, and took some wrong ones over: 1.4.0 drew
    "100 \u00b5m" on the photo of a whole slide, 75 mm wide (known issue 127). `catalog` of this version reads the stated size, and `convert` makes
    an image with another one again. Without `catalog`, the steps after `convert` cannot know, and would draw the same bar again (known issue
    192). `convert` alone draws nothing and may use such a catalogue (docs/UPGRADING.md, entries 71 and 74)."""
    from .scalebar import settings
    draws = {"render", "analyse", "analyze", "report"} & set(steps)
    return bool(draws and "catalog" not in steps and len(todo) and settings(cfg.get("render"))["enabled"]
                and ("catalog_version" not in todo.columns or (todo.catalog_version.fillna("").astype(str) == "").any()))


def run_steps(a, cfg, wd, steps, versions, log):
    """The steps (split out of main() so a crash is logged to run.log).
    Returns {step: number of items that failed in it}: catalog (unreadable vendor files + unreadable source
    folders), catalog_no_series = 1 when the catalogue holds no image series at all, path_too_long (series held for
    the length of their output paths), convert, render, analyse,
    combine (series), report (failed series in the report's summary),
    nothing_selected = 1 when a series step was requested but no series is selected or none is to convert,
    wrong_pixel_size (series that have to be converted again before a later step can use them),
    catalogue_of_another_place (series selected; nothing was done) without catalog in a copied or moved archive, and
    catalogue_of_an_earlier_version (the same) without catalog when 1.4.0 or before wrote the catalogue."""
    failed = {}
    name_unreadable_manifests([wd, None if "convert" in steps else cfg.get("output_root")], log)          # `convert` names that one itself

    if {"catalog", "report"} & set(steps):        # before any file is read: what a person confirmed there has to be usable
        sessions_csv = os.path.join(cfg["config_dir"], "sessions.csv")
        read_as = read_sessions(sessions_csv).attrs["read_as"] if os.path.isfile(sessions_csv) else []
        if read_as:
            log(f"sessions.csv: {len(read_as)} date(s) are not of the form YYYY-MM-DD and were read: " + ", ".join(read_as[:10])
                + (f" and {len(read_as) - 10} more" if len(read_as) > 10 else "") + ("" if "catalog" not in steps else
                                                                                     "; catalog writes them in that form again"))

    if "catalog" in steps:
        from .catalog import build_catalog
        res = build_catalog(cfg, log=log)
        s = res["series"]
        n_series = len(s)                         # a catalogue without one series has no columns either
        n_files = len(res["files"])
        log(f"catalog: {n_files} files; {int((s.action == 'convert').sum()) if n_series else 0} series to convert;",
            res["files"].file_class.value_counts().to_dict() if n_files else {})
        log("catalog series classes:", s.series_class.value_counts().to_dict() if n_series else {},
            "actions:", s.action.value_counts().to_dict() if n_series else {})
        n_unr, n_den = int(res.get("n_unreadable", 0)), len(res.get("denied") or [])
        if n_unr or n_den:
            log(f"catalog FAILED: {n_unr} vendor file(s) could not be read (catalog_files.csv, file_class "
                f"unreadable) and {n_den} source folder(s) or file(s) could not be read (access_denied.csv)")
        failed["catalog"] = n_unr + n_den + int(res.get("n_left_out", 0))
        if not n_series:
            log("catalog FAILED: no image series was found in the sources, so there is nothing to convert. "
                + (f"None of the {n_files} file(s) found could be read as an image: see the columns file_class "
                   f"and reason of {os.path.join(wd, 'catalog_files.csv')}." if n_files else
                   "No file was found: check 'sources' (and the exclude settings) in the configuration."))
            failed["catalog_no_series"] = 1
        sessions_csv = os.path.join(cfg["config_dir"], "sessions.csv")
        n_unc = 0                                 # a catalogue without series may not have written the table
        if n_series or os.path.isfile(sessions_csv):
            unconfirmed = read_sessions(sessions_csv)
            if "in_current_catalogue" in unconfirmed:            # not of a folder that is gone (known issue 665)
                unconfirmed = unconfirmed[unconfirmed.in_current_catalogue.astype(str).str.lower() != "false"]
            n_unc = int((unconfirmed.organism_confirmed == "").sum())
        if n_unc:
            log(f"TODO: {n_unc} session rows lack organism_confirmed in {cfg['config_dir']}/sessions.csv "
                "(proposals used; marked TODO in reports)")

    from .report import read_catalog_csv         # text columns stay text (all-digit session or image names)
    try:
        series = read_catalog_csv(os.path.join(wd, "catalog_series.csv"))
        from .catalog import other_zone
        zone = other_zone(series, cfg)
        if zone:
            log(f"WARNING: timezone is {cfg.get('timezone')} now, and the catalogue gave the images their days and folders by {zone}. Without the step "
                "catalog nothing of that changes, and the methods text names the zone of the catalogue. Run the steps again with catalog to use the new one")
    except FileNotFoundError:                     # only when catalog is not among the steps
        log(f"STOPPED: there is no catalogue in {wd} (catalog_series.csv), and the step(s) {', '.join(steps)} need one. Nothing was done. "
            "Run --steps catalog,convert first, or look whether work_dir is the folder of the earlier run")
        failed["no_catalogue"] = 1
        return failed
    except pd.errors.EmptyDataError:              # a catalogue without any image series
        series = pd.DataFrame(columns=["action", "path", "out_base"])
    if "action" not in series.columns:            # no series: the table has no row and not every column
        series = pd.DataFrame(columns=["action", "path", "out_base"])
    todo = series[series.action == "convert"]
    n_convertible = len(todo)
    todo = select_todo(todo, a.match, getattr(a, "match_base", None))
    from .catalog import PATH_TOO_LONG, how_to_shorten, output_places
    held = series[series.action == PATH_TOO_LONG]
    held = select_todo(held, a.match, getattr(a, "match_base", None)) if len(held) else held
    if len(held):                                 # said in every run: these images are not converted
        how = how_to_shorten(held, output_places(cfg))
        names = [f"{f}/{b}" for f, b in zip(held.out_folder, held.out_base)]
        log(f"NOT CONVERTED: {len(held)} series would write output paths longer than {MAX_OUTPUT_PATH} characters (Windows "
            f"allows 260) and are held (path_too_long.csv); {how}: "
            + ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
            + ". With another description the series of these sessions that are converted already, and with a shorter "
            "output_root every series, get a new folder and are converted again; their files in the earlier folder stay, and "
            "earlier_images.csv says after that run which of them have a new image. A shorter analysis.output_root changes the place of the figures only: the converted "
            "images stay where they are and in use")
        failed["path_too_long"] = len(held)
    undated = series[series.action == "hold:NODATE"]
    undated = undated if undated.empty or getattr(a, "match_base", None) else select_todo(undated, a.match, None)      # they have no output name
    if len(undated):                              # said in every run too; no failure, because undated.action asks for it
        names = [f"{r['path']} [{r['series']}: {r['name']}]" for r in undated.to_dict("records")]
        log(f"NOT CONVERTED: {len(undated)} series are held, because LmProc read no acquisition date from the file (folder_date_issues.csv, status NODATE). Set "
            "undated.action: convert to convert them into NODATE_ folders: " + ", ".join(names[:10])
            + (f" and {len(names) - 10} more" if len(names) > 10 else ""))
    if a.limit:                                   # --limit 0 (or none) = no limit
        todo = todo.head(a.limit)
    alone = "catalog" not in steps and set(steps) & {"convert", "render", "analyse", "analyze", "report"}
    place = place_outside(todo, cfg["output_root"]) if alone and cfg.get("output_root") else ""
    if place:
        log(f"STOPPED: the catalogue in {wd} gives {place} as the place of converted images, and that is not in output_root "
            f"({cfg['output_root']}): the archive was copied or moved, or output_root was changed, since catalog ran. The steps "
            f"{', '.join(steps)} would work in that other folder. Nothing was done. Run all steps, or catalog before these steps, "
            "with the source files in the folders that 'sources' names (without them catalog finds no image)")
        failed["catalogue_of_another_place"] = len(todo)
        return failed
    if earlier_catalogue(todo, steps, cfg):
        log(f"STOPPED: ImProc 1.4.0 or an earlier version wrote the catalogue in {wd}. It did not compare every pixel size with the one that "
            f"the source file states, so scale bars of the {len(todo)} selected image(s) can be wrong, and the step(s) {', '.join(steps)} "
            "would draw them. Nothing was done. Run --steps catalog,convert,render,analyse,report once, with the source files in the folders that "
            "'sources' names: an image whose pixel size is right is not converted again for this reason. If you do not have the source files, do not run catalog, "
            "which would find no image, but set render.scale_bar.enabled: false in the configuration and run --steps render,analyse,report --force: "
            "the pictures, figures and combined PDFs are then made again without a scale bar")
        failed["catalogue_of_an_earlier_version"] = len(todo)
        return failed
    from .convert import EARLIER_IMAGES, move_aside, outside_the_catalogue_lines
    outside = {"catalog", "convert", "report"} & set(steps) and cfg.get("output_root")
    if outside and "convert" in steps:            # made anew after it; a run that is stopped before that leaves none: a True can be wrong by then
        try:
            move_aside(os.path.join(wd, EARLIER_IMAGES))
        except OSError as e:
            log(f"STOPPED: {EARLIER_IMAGES} in {wd} cannot be moved to _superseded/ ({e}). Nothing was converted. Is it open in another program, in a spreadsheet "
                "for example? Close it, and run again")
            failed["table_in_use"] = 1
            return failed
    # `report` can say something without a series to convert, but nothing about a catalogue without any series
    series_steps = [x for x in steps if x in ("convert", "render", "analyse") + (("report",) if series.empty else ())]
    if series_steps and todo.empty:
        # 'nothing to do' is not a success: nothing was verified
        log("NOT VERIFIED: " + ("the catalogue has no image series" if series.empty else
                                "the catalogue has no series to convert" if not n_convertible else
                                f"--match/--match-base/--limit selected none of the {n_convertible} series to "
                                "convert") + f"; step(s) {', '.join(series_steps)} not run")
        failed["nothing_selected"] = 1
        steps = [x for x in steps if x not in series_steps]
    else:
        # cellSens projections after their parents + parent info for the
        # channel-name rule (lmproc/csmip.py)
        from .csmip import attach_parents
        todo = attach_parents(todo, series)
        if "convert" not in steps:                # `convert` makes such images again, and names those that it cannot
            from .convert import STATUS_WRONG_PIXEL_SIZE, pixel_size_lines, recorded_conversion
            wrong = [f"{r['out_folder']}/{r['out_base']}" for r in todo.to_dict("records")
                     if recorded_conversion(r)[0] == STATUS_WRONG_PIXEL_SIZE]
            if wrong:
                log(f"WARNING: {len(wrong)} image(s) that an earlier version converted have a wrong pixel size "
                    f"(status {STATUS_WRONG_PIXEL_SIZE}). No picture and no figure is made of them. Run --steps convert, then the other "
                    "steps: " + ", ".join(wrong[:20]) + (f", and {len(wrong) - 20} more" if len(wrong) > 20 else ""))
                if {"render", "analyse", "analyze", "report"} & set(steps):
                    failed["wrong_pixel_size"] = len(wrong)
            if {"render", "analyse"} & set(steps):  # pictures and figures with a bar are made: say which size nothing confirmed
                for line in pixel_size_lines([r for r in todo.to_dict("records") if recorded_conversion(r)[0] == "ok"], size_setting(cfg))[0]:
                    log(line)
        rest = series[(series.action == "convert") & ~series.out_tif.isin(set(todo.out_tif))] if {"catalog", "convert"} & set(steps) and "out_tif" in series else []
        if len(rest):                             # --match, --match-base or --limit: the others are not converted again in this run
            from .convert import STATUS_WRONG_PIXEL_SIZE, recorded_conversion
            wrong = [f"{r['out_folder']}/{r['out_base']}" for r in rest.to_dict("records")
                     if recorded_conversion(r)[0] == STATUS_WRONG_PIXEL_SIZE]
            if wrong:
                log(f"WARNING: {len(wrong)} image(s) that an earlier version converted, and that this run did not select, have a wrong pixel size "
                    f"(status {STATUS_WRONG_PIXEL_SIZE}; where X is wrong, the scale bar is, too). Do not use their pictures. Run all steps without --match, --match-base and "
                    "--limit: " + ", ".join(wrong[:20]) + (f", and {len(wrong) - 20} more" if len(wrong) > 20 else ""))

    if "convert" in steps:
        from . import jobs as _jobs
        from .complete import TO_LOOK_AT
        from .convert import (CATALOGUE_OUTPUTS, black_plane_lines, one_second_lines, repeated_plane_lines, same_image_lines, czi_of_one_tile, czi_of_other_files, ims_not_compared, lif_not_compared,
                              lif_other_names_shown, note_compared_sizes, other_times_in_file, path_key, pixel_size_lines, record_path,
                              second_decode_counts, second_reader_missing)
        from .dedupe import check_hash_table, hash_rows as read_hash_rows, keep_hash_row
        from .second_decode import how_to_install
        from .czi_names import holds_jpeg_xr
        from .jobs import convert_file, run_jobs
        from .source_change import stamp
        from .verify import h5py_installed
        hpath = os.path.join(wd, "source_hashes.csv")
        usable = check_hash_table(hpath, log)
        hcache = read_hash_rows(hpath, ("mtime", float), log) if usable else {}
        set_aside_changed(["source_checks.csv"], wd, log, ROWS_AWAY.format("convert"))
        refused = []               # source_hashes.csv, when it takes no row
        second = []                # second decode of every series that is ok or already done, one status each
        t0 = time.time()
        files = [(path, g.to_dict("records")) for path, g in todo.groupby("path", sort=False)]
        # the output names of every series of the catalogue, also of those that this run does not convert: a file
        # under one of them is never taken for what an earlier version left of another series (convert.py)
        cfg_convert = dict(cfg)
        if "out_tif" in series.columns:
            cfg_convert[CATALOGUE_OUTPUTS] = frozenset(path_key(p) for p in series.out_tif.dropna().astype(str))
        counts = dict(ok=0, fail=0, skip=0, retried=0)
        checked = []                              # what lmproc/complete.py found, one row per source file
        hash_rows = dict(hcache)                  # what source_hashes.csv holds: its last row for a file counts

        def apply(i, event, tag=""):
            """The effect of one event of source file i (lmproc/jobs.py); only this process writes shared files."""
            kind = event[0]
            if kind == "log":
                log(tag + event[2], **({"at": event[1]} if tag else {}))
            elif kind == "second":
                second.append(event[1])
            elif kind == "source":
                checked.append(event[1])
            elif kind == "hash":
                row = event[1]
                k = (row["path"], row["bytes"], row["mtime"])
                if hash_rows.get(k) == row["sha256"]:
                    return                        # two workers hashed the same file: one row, as with one job
                hash_rows[k] = row["sha256"]
                hcache[k] = row["sha256"]
                if usable:
                    keep_hash_row(hpath, row, log, refused)
            elif kind in ("ok", "retried"):
                counts[kind] += 1
            else:
                counts[kind] += event[1]

        # records that are not as the run that wrote them left them, with what shows afterwards whether this run made them again
        spelled = _prov._spelled_below(cfg.get("output_root", wd))      # the catalogue can have another spelling of this folder: a link, a mapped drive
        compared = {spelled(record_path(r)) or record_path(r): r for _, records in files for r in records}
        edited = {p: stamp(_prov.long_path(compared[p]["out_tif"])) for p in _prov.changed_since_listed(list(compared), cfg.get("output_root", wd))}
        if compared and (unread := _prov.unreadable_manifest(cfg.get("output_root", wd))):
            log(f"WARNING convert: a run manifest of the output folder cannot be read, so records and images that were changed after the run that it "
                f"describes may not be found: {unread}. The manifest that this run writes does not show it. If there is a copy of the manifest, put it back")
        n_jobs = min(convert_jobs(a, cfg), len(files))
        if n_jobs < convert_jobs(a, cfg):
            log(f"convert: note: {convert_jobs(a, cfg)} jobs were asked for; a source file is converted by one process, and "
                f"there {'is' if len(files) == 1 else 'are'} {len(files)}")
        if sys.platform == "win32" and n_jobs > _jobs.MOST_ON_WINDOWS:
            log(f"convert: note: {n_jobs} jobs are more than Windows can wait for; {_jobs.MOST_ON_WINDOWS} are started")
            n_jobs = _jobs.MOST_ON_WINDOWS
        apart = [path for path, _ in files if holds_jpeg_xr(path)] if n_jobs <= 1 else []
        if apart:
            log(f"convert: the pixels of {len(apart)} .czi file(s) are stored as JPEG XR. A damaged one can end Java, so the files are converted in a worker process "
                f"with a Java virtual machine of its own (heap {cfg.get('jvm_heap', '1g')}), and the run goes on without it (known issue 257)")
            run_jobs(files, 1, a.force, cfg_convert, versions, hcache, apply, init=_jobs.worker_init)
        elif n_jobs <= 1:
            for i, (path, records) in enumerate(files):
                convert_file(path, records, a.force, cfg_convert, versions, hcache, lambda *e, _i=i: apply(_i, e))
        else:
            threads = int((cfg.get("tiff") or {}).get("threads", 8))
            cores = os.cpu_count() or 1
            log(f"convert: {len(files)} source files in {n_jobs} worker processes, each with its own Java virtual "
                f"machine (heap {cfg.get('jvm_heap', '1g')}); the lines of a file carry [file n/{len(files)}] and "
                "are written in the order of the catalogue, a file's lines when every file before it is finished")
            if n_jobs * threads > cores:
                log(f"convert: note: {n_jobs} jobs x tiff.threads {threads} is more than the {cores} logical "
                    "processors of this computer; the outputs do not depend on it, a lower tiff.threads may be "
                    "as fast")
            announced = set()

            def apply_tagged(i, event):
                tag = f"[file {i + 1}/{len(files)}] "
                if i not in announced:
                    announced.add(i)
                    log(tag + f"{files[i][0]}: {len(files[i][1])} series")
                apply(i, event, tag)

            run_jobs(files, n_jobs, a.force, cfg_convert, versions, hcache, apply_tagged, init=_jobs.worker_init)
        edited = [p for p, was in edited.items() if was and stamp(_prov.long_path(compared[p]["out_tif"])) == was]
        n_ok, n_fail, n_skip = counts["ok"], counts["fail"], counts["skip"]
        if usable and os.path.exists(hpath):      # it gets a row only for a file that no earlier run hashed
            _prov.note_kept(hpath)
        left = staging_files({os.path.dirname(r["out_tif"]) for _, records in files for r in records})
        if left:
            log(f"convert: note: {sum(left.values())} file(s) of conversions that did not end are in {len(left)} folder(s) "
                "tif/_staging/. No step reads them; they can be deleted when no run is active: " + ", ".join(list(left)[:5])
                + (", ..." if len(left) > 5 else ""))
        # the series that passed only when they were converted once more are named (lmproc/jobs.py)
        after_retry = f" ({counts['retried']} after a retry for Java heap)" if counts["retried"] else ""
        log(f"convert: ok {n_ok}{after_retry}, failed {n_fail}, already done {n_skip}, {time.time() - t0:.0f}s")
        # "ok" and "already done" include series with no independent second decode; they are counted here
        log(f"convert: second decode of the {len(second)} series ok or already done: {second_decode_counts(second)}")
        for why, names in _jobs.not_decoded_twice([r for path, records in files for r in records
                                                 if not (path.lower().endswith(".ims") and ims_not_compared(r)) and not second_reader_missing(r)]).items():     # those have a line of their own
            log(f"WARNING convert: {len(names)} image(s) were decoded by Bio-Formats alone, because the second decoder did not compare them "
                f"({why}). Nothing shows that they are wrong, and nothing but Bio-Formats shows that they are right: " + ", ".join(names[:20])
                + (f" and {len(names) - 20} more" if len(names) > 20 else ""))
        rows_done = [r for _, records in files for r in records]
        damaged = _jobs.damaged_planes(rows_done)
        if damaged:
            log(f"WARNING convert: in the source file of {len(damaged)} image(s) the data of some planes are damaged, as the second decoder reads them. Bio-Formats gives "
                "pixels for them without an error, and they can be wrong: look at these planes, and do not measure in them. Compare the file with the one that the "
                "microscope saved. Which planes is in the column second_decoder_reason of conversion_log.csv (step report): " + ", ".join(damaged[:20])
                + (f" and {len(damaged) - 20} more" if len(damaged) > 20 else ""))
        lines, n_wrong_size = pixel_size_lines(rows_done, size_setting(cfg))
        for line in lines + black_plane_lines(rows_done) + repeated_plane_lines(rows_done) + one_second_lines(rows_done) + same_image_lines(rows_done):
            log(line)
        note_compared_sizes([r for p, r in compared.items() if p not in edited], versions["lmproc"])
        if edited:
            log(f"WARNING convert: the record(s) of {len(edited)} image(s) that were already done are not as the last manifest lists them: they were edited or damaged, or a run of 1.3.1 or before that was stopped wrote them. "
                "To make the images and their records again (and those of the same names in other folders), run --steps catalog,convert --force --match-base "
                + '"^(' + "|".join(dict.fromkeys(re.escape(compared[p]["out_base"]) for p in edited[:20])) + ')$", then the other steps: '
                + ", ".join(f"{compared[p]['out_folder']}/{compared[p]['out_base']}" for p in edited[:20]) + (f" and {len(edited) - 20} more" if len(edited) > 20 else ""))
        ims = [path for path, records in files if path.lower().endswith(".ims") and any(map(ims_not_compared, records))]
        if ims:
            log(f"WARNING convert: {len(ims)} .ims file(s) are ok without the second decode or the check of the pixel size, "
                "because h5py or hdf5plugin was not installed or an earlier version converted them: their scale bars can be "
                "wrong (known issue 65), and so can their pixels when Bio-Formats 8.1.0 or later read them (known issues 90 and "
                "91). " + ("" if h5py_installed(with_filters=True)
                                              else "Install both (pip install h5py hdf5plugin). ")
                + 'Run --steps catalog,convert --match "[.]ims$" --force (catalog reads the length that the file states), '
                  "then the other steps")
        lif = [path for path, records in files if path.lower().endswith(".lif") and any(map(lif_not_compared, records))]
        if lif:
            log(f"WARNING convert: {len(lif)} .lif file(s) were converted by an earlier version: the dye names and excitation "
                "wavelengths inside their OME-TIFFs can be those of another channel, mostly in sequential scans (known issue "
                '101). To write them again, run --steps catalog,convert --match "[.]lif$" --force, then the other steps')
        shown = [r["out_base"] for path, records in files if path.lower().endswith(".lif") for r in records
                 if lif_other_names_shown(r)]
        if shown:
            log(f"WARNING convert: the PNGs, figures and tables of {len(shown)} .lif image(s) too can show the names, roles and "
                "colours of other channels, because an earlier version could not match the image with its entry in the .lif, "
                "mostly for a letter beyond Latin-1 in its name (known issue 101): "
                + ", ".join(shown[:20]) + (", ..." if len(shown) > 20 else "")
                + '. Run --steps catalog,convert --match "[.]lif$" --force, then the other steps: they give the names that the '
                  "file states, and none where it does not confirm them")
        for exts, entry, what in (((".oir",), 110, "the times of the planes (DeltaT) in {} .oir time series of an earlier version are not those that the microscope wrote, "
                                   "or the file does not prove them. A pause between two scans is left out in them (known issue 105), also in the "
                                   "time axis of the time course (t_profile)"),
                          ((".czi",), 110, "the exposure times in {} .czi image(s) of an earlier version are not those that the file records, mostly 1000 "
                                   "times too long (known issues 93 and 104). So is exposure_s in the tables of analyse"),
                          ((".nd2",), 314, "the exposure times in {} .nd2 image(s) of an earlier version are not those that the file records for the channels (known "
                                   "issue 451). So is exposure_s in the tables of analyse"),
                          ((".lif",), 395, "the time between two time points (TimeIncrement) in {} .lif image(s) of an earlier version is not the time that passed "
                                   "(known issue 567). The pictures and the tables of analyse are right, and so are the times of the planes"),
                          ((".oif", ".oib"), 92, "the time between two time points (TimeIncrement) in {} .oif or .oib image(s) of an earlier version is not "
                                   "the time that passed, or there is one although the image has one time point (known issue 152). Other programs show it as "
                                   "the frame interval. The pictures and the tables of analyse are right, and so are the times of the planes, except in an image of "
                                   "the reference scan, whose planes are numbered 0 s, 1 s, 2 s")):
            other = [f"{r['out_folder']}/{r['out_base']}" for path, records in files if path.lower().endswith(exts) for r in records
                     if other_times_in_file(r)]
            if other:
                log(f"WARNING convert: {what.format(len(other))}: " + ", ".join(other)
                    + f'. Run --steps catalog,convert --match "[.]({"|".join(x[1:] for x in exts)})$" --force, then the other steps (UPGRADING.md, '
                      f'entry {entry})')
        czi = [f"{r['out_folder']}/{r['out_base']}" for path, records in files if path.lower().endswith(".czi") for r in records
               if czi_of_other_files(r)]
        if czi:
            log(f"WARNING convert: {len(czi)} .czi image(s) were made from other files too, or from another file, because "
                "Bio-Formats goes by the names (known issue 107): " + ", ".join(czi)
                + ". Such an image is wrong or can be wrong. Only where a file is gone or renamed since then, it is right if the "
                  "files were the parts of one recording. Take exact copies out of the folder, leave the names of the parts of one "
                  "recording as they are, and give the other files names without brackets, or a folder of their own. Then run "
                  '--steps catalog,convert --match "[.]czi$" --force, then the other steps (UPGRADING.md, entry 71)')
        tile = [f"{r['out_folder']}/{r['out_base']}" for path, records in files if path.lower().endswith(".czi")
               for r in czi_of_one_tile(records, series[series.path == path].to_dict("records"))]
        if tile:
            log(f"WARNING convert: {len(tile)} .czi image(s) hold one tile only of a mosaic, hold black planes, or have displaced rows, "
                "because Bio-Formats read their tiles wrongly (known issues 110, 175 and 195): " + ", ".join(tile)
                + ". Do not use them. What to do: UPGRADING.md, entries 74, 112 and 128")
        # what the two warnings above name cannot be compared: such a file is refused now, with the pictures of its label and overview too
        lacks = [(path, {w for w in map(second_reader_missing, (r for r in records if f"{r['out_folder']}/{r['out_base']}" not in czi)) if w})
                 for path, records in files if not any(f"{r['out_folder']}/{r['out_base']}" in tile for r in records)]
        lacks = [(path, why) for path, why in lacks if why]
        if lacks and (cfg.get("second_decoder") or {}).get("enabled", True):
            need = sorted({w for _, why in lacks for w in why} - {"earlier"})
            missing = [text for text in map(how_to_install, need) if text]
            kinds = sorted({os.path.splitext(path)[1].lower()[1:] for path, _ in lacks})
            log(f"{'WARNING ' if need else ''}convert: {'' if need else 'note: '}{len(lacks)} file(s) ({', '.join('.' + k for k in kinds)}) are ok "
                "without the second decode, because "
                + (f"{' and '.join(need)} {'were' if len(need) > 1 else 'was'} not installed or too old" if need else
                   "an earlier version converted them") + ". " + (f"First: {', '.join(missing)}. " if missing else "")
                + f'To compare them, run --steps convert --match "[.]({"|".join(kinds)})$" --force, then the other steps')
        write_source_checks(os.path.join(wd, "source_checks.csv"), checked)
        for outcome in TO_LOOK_AT:                # said last, because the status of these series is "ok"
            look = [x for x in checked if x["outcome"] == outcome]
            if look and (cfg.get("convert") or {}).get("on_suspect_source", "convert") == "refuse":
                log(f"convert: LOOK AT {len(look)} source file(s) with the check '{outcome}': convert.on_suspect_source is "
                    "refuse, so their series are not converted; an output that an earlier run made and that is accepted "
                    "keeps the status ok (source_checks.csv; column source_check of conversion_log.csv)")
            elif look:
                log(f"convert: LOOK AT {sum(x['series'] for x in look)} series of {len(look)} source file(s) with the check "
                    f"'{outcome}': planes, mostly the last ones, can be missing although the status is ok (source_checks.csv; column "
                    "source_check of conversion_log.csv)")
        failed["convert"] = n_fail + n_wrong_size

    if outside:
        # images of earlier runs that the catalogue does not hold, because their source file is gone, for example: no step looks at them any more, so they
        # are named here. After `convert`: only then it is known which of those with another folder or name have a new image
        lines, n_outside, earlier = outside_the_catalogue_lines(cfg["output_root"], series.to_dict("records"), "convert" in steps or "catalog" not in steps, cfg.get("sources") or ())
        for line in lines:
            log(line)
        try:
            if earlier:
                save_table(pd.DataFrame(earlier), os.path.join(wd, EARLIER_IMAGES))
            else:
                move_aside(os.path.join(wd, EARLIER_IMAGES))    # that of an earlier run: there is nothing to delete any more
        except OSError as e:
            log(f"ERROR {EARLIER_IMAGES} in {wd} is that of an earlier run and could not be replaced ({e}): do not use it. Is it open in another program? Close it, "
                "and run again")
            failed["table_in_use"] = 1
        if n_outside:
            failed["wrong_size_outside_the_catalogue"] = n_outside

    replaced = {}
    if set(steps) & {"render", "analyse", "analyze", "report"} and "out_tif" in series.columns:
        # an image that was made of an earlier state of its source file is not shown as the image of the present one
        from .source_change import mark, replaced_sources
        groups_ = (cfg.get("render") or {}).get("display_groups")
        replaced = replaced_sources((series[series.action == "convert"] if groups_ or "report" in steps else todo).to_dict("records"), wd, log,
                                    usable if "convert" in steps else None, **({"read": hcache, "refused": refused,
                                       "said": {(str(f), str(b)) for f, b in zip(todo.out_folder, todo.out_base)}} if "convert" in steps else {}))
        if replaced:
            names = [f"{f}/{b}" for f, b in replaced]
            log(f"WARNING: the source file of {len(names)} image(s) is not the file that was converted: it was changed or replaced since. "
                "They count as not converted, and no picture, figure or table is made of them. Run --steps catalog,convert, then the other "
                "steps: " + ", ".join(names[:20]) + (f", and {len(names) - 20} more" if len(names) > 20 else ""))
            series, todo = mark(series, replaced), mark(todo, replaced)

    if "render" in steps:
        from .convert import projection_unproven, recorded_conversion
        from .report import STATUS_OUTPUT_CHANGED, STATUS_OUTPUT_MISSING, conversion_status
        from .verify import SIZE_CHECK_NOT_RECORDED
        from .render import (BITS_NOT_READ, GROUP_SKIP_VARIANT, NOT_VERIFIED_VARIANT, EarlierPngs, averaged_otherwise, member_id, members_on_another_range,
                             members_of_another_folder, plan_display_groups, render_series)
        set_aside_changed(["display_ranges.csv", "png_skipped.csv", "scale_bars.csv", "scale_bar_missing.csv"], wd, log,
                          ROWS_AWAY.format("render"))
        allp, alls, bars, nobars, pngs = [], [], [], [], []
        earlier, n_aside, not_moved, other_size, other_channels = EarlierPngs(), 0, [], [], []
        n_png = n_rfail = n_rskip = n_gskip = n_blind = 0
        # display groups (render.display_groups): ranges of each group's reference, from every series to convert
        # (a reference need not be selected by --match to lend its range)
        groups = (cfg.get("render") or {}).get("display_groups") or {}
        conv_rows = {member_id(x): x for x in series[series.action == "convert"].to_dict("records")} if groups else {}
        plans = plan_display_groups(groups, conv_rows, cfg["render"]) if groups else {}
        for m in sorted(m for m in plans if m not in conv_rows):     # a member the catalogue does not have
            alls.append(dict(base=m, variant=GROUP_SKIP_VARIANT, reason=plans[m]["skip"]))
            n_gskip += 1
        done = {("", str(x["base"])) for x in alls}          # the series of this run, for rows_to_keep()
        try:
            for r in todo.to_dict("records"):
                done.add((str(r["out_folder"]), str(r["out_base"])))
                made, converted, failed_, n_skipped, n_bars, n_nobars = [], True, None, len(alls), len(bars), len(nobars)
                try:
                    gone = conversion_status(r)[0]            # the words of conversion_log.csv
                    if gone in (STATUS_OUTPUT_MISSING, STATUS_OUTPUT_CHANGED):          # its projection is there and would be drawn (KNOWN_ISSUES 271)
                        raise RuntimeError(f"{gone}: the OME-TIFF {r['out_tif']} "
                                           + ("is not there" if gone == STATUS_OUTPUT_MISSING else "has another size than the file that was verified")
                                           + ". Run --steps convert, then this step again")
                    # render_series makes no PNG for a conversion that failed verification (one row, variant "all"),
                    # nor for a member of a display group that cannot be rendered on its group's range
                    others = []
                    p, s_ = render_series(r, cfg, versions, bars=bars, bars_missing=nobars,
                                          display=plans.get(member_id(r)), made=made, other_channels=others)
                    if others:                    # one of them is enough: the same channels came or went in the others
                        variant, was, now = others[0]
                        other_channels.append(f"{r['out_folder']}/{r['out_base']} ({variant}: {', '.join(was)}; now {', '.join(now)})")
                    allp += p
                    alls += s_
                    n_rskip += sum(1 for x in s_ if x.get("variant") == NOT_VERIFIED_VARIANT)
                    n_gskip += sum(1 for x in s_ if x.get("variant") == GROUP_SKIP_VARIANT)
                    rec = recorded_conversion(r)[1]
                    n_blind += bool(made) and projection_unproven(r, rec)
                    if made and averaged_otherwise(rec, cfg["render"].get("max_png_px")):
                        other_size.append(f"{r['out_folder']}/{r['out_base']}")
                except FileNotFoundError as e:
                    cst = recorded_conversion(r)[0]
                    if cst is None:                   # no conversion record: the series was not converted
                        log(f"render: no PNG of {r['out_base']} (not converted: it has no conversion record)")
                        converted = False
                    else:                             # recorded as converted, yet a file is missing: a failure
                        failed_ = f"conversion recorded as {cst} but {e!r}"
                except Exception as e:
                    failed_ = repr(e)
                if failed_:                       # no PNG of an unfinished series is a current one, and no table has a row of it
                    log(f"render ERROR {r['out_base']}: {failed_}"[:400])
                    alls.append(dict(base=r["out_base"], variant="all", reason=f"render failed: {failed_}"[:400]))
                    n_rfail += 1
                    made = []
                    del bars[n_bars:], nobars[n_nobars:]
                n_png += len(made)
                pngs += made
                for x in alls[n_skipped:]:
                    x["out_folder"] = r["out_folder"]
                if converted:                         # png/ keeps, under the name of the series, only what was made now
                    n, held = earlier.set_aside(r, made, look_again=bool(failed_))
                    n_aside += n
                    not_moved += [f"{r['out_folder']}/{f}" for f in held]
        except Exception:                         # not after Ctrl+C: PNGs are noted with the tables that describe them
            _prov.note_finished(pngs)
            raise
        _prov.note_finished(pngs)
        for name, rows_ in (("display_ranges.csv", allp), ("png_skipped.csv", alls),
                            ("scale_bars.csv", bars), ("scale_bar_missing.csv", nobars)):
            fp = os.path.join(wd, name)
            new = pd.DataFrame(rows_)
            old = rows_to_keep(fp, "base", done, catalogue_keys(series))            # rows of images not re-rendered
            if name == "scale_bars.csv" and len(old):       # rows of a version without this check say so
                was = old["pixel_size_x_check"] if "pixel_size_x_check" in old.columns else pd.Series("", index=old.index)
                old["pixel_size_x_check"] = was.where(was.notna() & (was != ""), SIZE_CHECK_NOT_RECORDED)
            new = pd.concat([old, new], ignore_index=True) if len(old.columns) else new
            save_table(new, fp)
            if name == "display_ranges.csv":
                apart = members_on_another_range(groups, conv_rows, {"/".join(x) for x in done}, new.to_dict("records"))
        log(f"render: {n_png} PNGs; {len(alls) - n_rskip - n_rfail - n_gskip} variants not applicable; "
            f"scale bar on {len(bars)} PNGs, none on {len(nobars)} (scale_bar_missing.csv)")
        along_x = sorted({f"{x['out_folder']}/{x['base']}" for x in bars if holds_along_x_only(x)})
        if along_x:
            log(f"WARNING render: the scale bar of {len(along_x)} image(s) holds along X only, because their pixels are not square; "
                "its label has the words \"(X)\" where there is room. Both sizes are in scale_bars.csv: "
                + ", ".join(along_x[:20]) + (f", and {len(along_x) - 20} more" if len(along_x) > 20 else ""))
        if n_blind:
            log(f"render: the projections of {n_blind} series could not be compared with what convert wrote: their conversion "
                "record holds no SHA-256 of them (written by 1.3.1 or earlier). `improc verify` compares them with the run manifests")
        no_number = sorted({f"{x['out_folder']}/{x['base']}" for x in allp if x.get("not_finite_px")})
        if no_number:
            log(f"WARNING render: {len(no_number)} image(s) hold pixels without a finite number (NaN or infinite). They are left out of the "
                "display range; NaN is drawn black. How many: column not_finite_px of display_ranges.csv: "
                + ", ".join(no_number[:20]) + (f", and {len(no_number) - 20} more" if len(no_number) > 20 else ""))
        no_bits = sorted({f"{x['out_folder']}/{x['base']}" for x in allp if BITS_NOT_READ in str(x.get("range_source"))})
        if no_bits:
            log(f"WARNING render: the bits per value of {len(no_bits)} colour picture(s) are the fewest that hold the image, because "
                "<name>.original_metadata.json, which holds those that the file states, cannot be read: they can be brighter than others of the same "
                "camera. Convert them again (--steps convert,render --force --match-base): "
                + ", ".join(no_bits[:20]) + (f", and {len(no_bits) - 20} more" if len(no_bits) > 20 else ""))
        one_value = sorted({f"{x['out_folder']}/{x['base']} ({x['name']}: {x['all_black_value']:g})" for x in allp if "all_black_value" in x})
        if one_value:
            log(f"WARNING render: {len(one_value)} channel(s) are drawn all black although their pixels are not 0: (nearly) every pixel of the "
                "projection has the same value, given behind the name, so that there is no contrast to show. When it is the highest value "
                "that the camera or detector gives, the image is saturated. Column all_black_value of display_ranges.csv: "
                + ", ".join(one_value[:20]) + (f", and {len(one_value) - 20} more" if len(one_value) > 20 else ""))
        if other_channels:
            log(f"WARNING render: merged pictures of {len(other_channels)} image(s) show other channels or colours than those of an earlier run with the same file "
                "names, because the channels are read or configured otherwise now. The earlier ones are in png/_superseded/. Do not compare the two, and check "
                "the ones that you have used: " + "; ".join(other_channels[:20]) + (f"; and {len(other_channels) - 20} more" if len(other_channels) > 20 else ""))
        if other_size:
            log(f"WARNING render: the PNGs of {len(other_size)} image(s) have the size of the render.max_png_px with which they were converted, "
                "not that of the configuration now. For the new size, run `--steps convert,render --force` for them (--match-base): "
                + ", ".join(other_size[:20]) + (f", and {len(other_size) - 20} more" if len(other_size) > 20 else ""))
        if n_rskip:
            log(f"render: {n_rskip} series NOT rendered because their conversion is not verified (png_skipped.csv)")
        if n_gskip:
            log(f"render: {n_gskip} member(s) of display groups NOT rendered: no stated range for them "
                f"(png_skipped.csv, variant '{GROUP_SKIP_VARIANT}')")
        for old, new in members_of_another_folder(groups, conv_rows).items():
            log(f"WARNING render: {old} of a display group is not in the catalogue. An image of this name is in another folder now: "
                f"{', '.join(new[:5])}{f' and {len(new) - 5} more' if len(new) > 5 else ''}. Its pictures are not those of the group, but on a range of their own, so do "
                "not compare them with the others. If it is this image, write its new name into render.display_groups and run `--steps render,analyse`")
        for g, m in apart.items():
            log(f"WARNING render: display group {g}: the PNGs of {len(m)} member(s) that this run did not make are on another display "
                f"range than those that it made: {'; '.join(m[:20])}{f'; and {len(m) - 20} more' if len(m) > 20 else ''}. Do not "
                "compare them: run `--steps render` for every member (without --match, --match-base and --limit)")
        if n_aside:
            log(f"render: {n_aside} earlier PNG(s) of these series moved to png/_superseded/, because this run did not "
                "make them again (an image that is not verified, or a channel or variant that is no longer there)")
        for f in not_moved:
            log(f"WARNING render: the earlier PNG {f} is not a current output and could not be moved to "
                "png/_superseded/ (is it open in another program?); do not use it")
        if n_rfail:
            log(f"render: {n_rfail} series FAILED (run.log; png_skipped.csv, variant 'all'). They have no PNG in png/: those of an earlier "
                "run, and those made before the error, are in png/_superseded/" + ("" if not not_moved else ", but for those named in a WARNING above, "
                "which are still in png/ and must not be used"))
        failed["render"] = n_rfail + n_gskip + sum(map(len, apart.values()))

    if "analyse" in steps or "analyze" in steps:
        if not getattr(a, "combine", False):
            failed["analyse"] = run_analyse(a, cfg, wd, series, todo, versions, log)
        # combined per-micrograph PDF (lmproc/combine.py): always after analyse;
        # `--steps analyse --combine` runs only this pass (no re-analysis)
        from . import analysis as an
        from .combine import COMBINE_OK, run_combine
        from .naming import vocabulary
        set_aside_changed(["reports/qa_combined_pdfs.csv"], wd, log, ROWS_AWAY.format("analyse"))
        acfg = an.settings(cfg, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        rows_ = run_combine(todo, wd, acfg, versions, force=a.force, log=log, tree_commits=cfg.get("code_commits") or {},
                            organism_names=vocabulary(cfg)["names"], known=catalogue_keys(series))
        if getattr(a, "combine", False):          # else run_analyse says it
            early = [r for r in todo.to_dict("records") if isinstance(r.get("out_tif"), str)
                     for st, rec, _ in [an.analysis_status(r, acfg)] if st == "ok" and an.of_an_earlier_reading(r, acfg, rec)]
            for n, text in an.kept_texts(early):
                log(f"WARNING combine: the figures of {n} item(s) show {text}")
        ok_ = COMBINE_OK if not getattr(a, "combine", False) else tuple(x for x in COMBINE_OK if x != "not-verified")
        failed["combine"] = sum(1 for q in (rows_ or []) if q.get("status") not in ok_)

    if "report" in steps:
        from .report import build_reports
        s = build_reports(cfg, versions, log=log, replaced=replaced)
        log("summary:", json.dumps({k: s[k] for k in ("series_converted_ok", "second_decode_of_series_converted_ok",
                                                      "source_check_of_series_converted_ok",
                                                      "series_failed", "series_not_run", "ome_tiff_GB", "png_files")
                                    if k in s}))
        failed["report"] = int(s.get("series_failed") or 0)    # the report itself counts failed series
    return failed


# what set_aside_changed says of a table that keeps the rows of images which a run does not make again
ROWS_AWAY = ("The rows of images that this run does not make are in that table only; {} without --match and --limit makes those "
             "of every image of the catalogue again")


def write_source_checks(path: str, rows: list) -> None:
    """<work_dir>/source_checks.csv: one row per source file, sorted by path. Rows of files that this run did not look
    at (--match, --limit) stay; an earlier table is in _superseded/ (archive_previous_tables)."""
    cols = ["path", "series", "outcome", "reason", "missing_bytes", "zero_bytes_at_end", "warning"]
    new, old = pd.DataFrame(rows, columns=cols), earlier_table(path)
    if "path" in old:
        new = pd.concat([old[~old.path.isin(new.path)], new], ignore_index=True)
    save_table(new.sort_values("path", kind="stable"), path)


def staging_files(tif_folders) -> dict:
    """{folder: number of files} of the folders tif/_staging/ that hold files: what a conversion had written when it
    stopped (an error, no Java heap, a run that was ended). A conversion that ends leaves none there."""
    found = {}
    for d in sorted(tif_folders):
        folder = os.path.join(d, "_staging")
        n = sum(len(names) for _, _, names in os.walk(lp(folder)))
        if n:
            found[folder] = n
    return found


def place_outside(todo, output_root: str) -> str:
    """A folder of converted images in these rows of the catalogue that is not in output_root, or "". The catalogue holds
    absolute paths: in a copy of an archive a step without `catalog` changed the files of the original. Two spellings of one
    folder (a mapped drive, a link) are one place, and so is a folder that cannot be asked."""
    root = os.path.abspath(output_root)

    def is_root(folder):
        try:
            return os.path.samefile(lp(folder), lp(root))
        except FileNotFoundError:                 # `convert` makes it
            return False
        except OSError:
            return True
    tifs = [os.path.abspath(t) for t in todo.get("out_tif", ()) if isinstance(t, str) and t]
    for folder in dict.fromkeys(os.path.dirname(os.path.dirname(t)) for t in tifs):
        if os.path.normcase(folder).startswith(os.path.normcase(root).rstrip(os.sep) + os.sep):
            continue
        above = folder
        while not is_root(above):
            if os.path.dirname(above) == above:
                return folder
            above = os.path.dirname(above)
    return ""


def catalogue_keys(series) -> set:
    """{(output folder, base name)} of the series to convert, for naming.SeriesOfRows."""
    t = series[series.action == "convert"] if "action" in series else series
    return set(zip(t.out_folder.astype(str), t.out_base.astype(str)))


def earlier_rows(fp: str, column: str, known) -> tuple:
    """(rows, series): the rows of the table `fp` of earlier runs, every cell as the text that it is, and for each row the
    set of the series that it can be of (naming.SeriesOfRows; `column` holds the base name, `known`: the series of the
    catalogue). Where that is one, the row gets its name and its out_folder, which 1.3.1 or before did not always write.
    An empty table when there is none."""
    old = earlier_table(fp)
    if not len(old.columns):
        return old, []
    if column not in old:
        return old, [set()] * len(old)
    path = next((c for c in ("file", "png", "combined_pdf") if c in old), None)
    blank = [""] * len(old)
    series_of = SeriesOfRows(known)
    owners = [series_of(*cells) for cells in zip(old[column], old["out_folder"] if "out_folder" in old else blank,
                                                 old[path] if path else blank)]
    one = [next(iter(o)) if len(o) == 1 else None for o in owners]
    old[column] = [o[1] if o else name for o, name in zip(one, old[column])]
    if "out_folder" in old or any(o and o[0] for o in one):
        old["out_folder"] = [o[0] if o else f for o, f in zip(one, old["out_folder"] if "out_folder" in old else blank)]
    return old, owners


def rows_to_keep(fp: str, column: str, done: set, known=None) -> pd.DataFrame:
    """The rows of the table `fp` of earlier runs that this run did not make again. done: the series of this run, each
    (output folder, base name); known: those of the catalogue (default: done). A row that can be of several series goes
    when all of them are done, so that none is lost. An empty table when there is none."""
    old, owners = earlier_rows(fp, column, done if known is None else known)
    return old[pd.Series([not o or not o <= done for o in owners], index=old.index, dtype=bool)]


def run_analyse(a, cfg, wd, series, todo, versions, log):
    """STEP 'analyse' (after convert): intensity, spectral and FLIM analysis
    figures per converted series (lmproc/analysis.py). Resumable; respects
    --match/--limit/--force. Writes <work_dir>/reports/analysis_index.csv,
    analysis_skipped.csv and spectral_missing.csv (rows of series not
    re-analysed in this run are kept; a series is its output folder and base name, columns out_folder and
    series: two folders can hold the same base name). The rows of a series that is already analysed come from its
    <base>__analysis.json, so that a run that was stopped before the tables were written leaves none out; a record of
    1.3.1 or before does not hold them, and they come from the tables. Returns the number of series that failed: an
    exception, or a status other than 'ok' from analyse_series (a spectral or FLIM track that raised)."""
    from . import analysis as an
    from .convert import (OUTPUT_NOT_READ, STATUS_RECORD_UNREADABLE, output_changed, projection_unproven, recorded_conversion,
                          recorded_sha256)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    acfg = an.settings(cfg, repo)
    rep = os.path.join(wd, "reports")
    os.makedirs(rep, exist_ok=True)
    idx, skipped, missing = [], [], []
    done = set()                                  # the series whose rows of the three tables are made again
    noted = set()                                 # the series whose figures stay: only a row "all" is made again
    kept = set()                                  # with a record of 1.3.1: their rows in spectral_missing.csv stay
    known = catalogue_keys(series)
    set_aside_changed(["reports/analysis_index.csv"], wd, log, ROWS_AWAY.format("analyse") +
                      ". A series that 1.3.1 or earlier analysed is analysed again")
    set_aside_changed(["reports/analysis_skipped.csv", "reports/spectral_missing.csv"], wd, log, ROWS_AWAY.format("analyse"))
    table, owners = earlier_rows(os.path.join(rep, "analysis_index.csv"), "series", known)
    indexed = {}                                  # series -> its rows in analysis_index.csv
    for x, o in zip(table.to_dict("records"), owners):
        if len(o) == 1:
            indexed.setdefault(next(iter(o)), []).append(x)
    in_missing = set().union(*earlier_rows(os.path.join(rep, "spectral_missing.csv"), "series", known)[1])
    n_ok = n_skip = n_fail = n_aside = n_away = n_fields = n_blind = n_blind_proj = 0
    early = []                                    # rows that keep the tables of an earlier version
    otherwise = {}                                # series that keep figures made with other settings -> these settings
    drawn, bins, zeros = [], [], []                          # (name, why, why not again) of figures that stay although an.drawn_otherwise; names: an.bins_that_grow; an.planes_not_recorded
    aside, there = {}, {}                         # folder -> what lies in its _superseded/, and in it itself, read once
    former = {}                                   # folder in which an earlier analysis lies (an.former_folders) -> names of the series
    t0 = time.time()
    for r in todo.to_dict("records"):
        base = r["out_base"]
        key = (str(r["out_folder"]), str(base))
        n_rows = [len(t) for t in (idx, skipped, missing)]
        for d in an.former_folders(r, acfg, indexed.get(key, [])):
            former.setdefault(d, []).append(str(base))
        cst, conv = recorded_conversion(r)        # checked BEFORE the file test: a failed conversion is in tif/_failed/
        why = None
        if cst is None:
            why = "not converted (no conversion.json)"
        elif cst == STATUS_RECORD_UNREADABLE:
            why = f"conversion.json cannot be read (status {cst})"            # the word of the other tables
        elif cst != "ok":
            why = f"conversion not verified (status {cst})"
        elif not (isinstance(r.get("out_tif"), str) and os.path.exists(r["out_tif"])):
            why = "conversion recorded as ok but the OME-TIFF is missing"
        if why:
            skipped.append(dict(series=base, kind="all", channel="", reason=why, out_folder=key[0]))
            (noted if cst in (None, "ok") else done).add(key)    # an OME-TIFF or a folder that is away can come back
            n_away += cst in (None, "ok")
            if cst not in (None, "ok"):           # figures of an image that is not verified do not stay as current ones
                n, held = an.set_aside_products(r, acfg, combined=True)
                n_aside += n
                for f in held:
                    log(f"WARNING analyse {r['out_folder']}/{base}: {f} is not a current output and could not be moved to "
                        "_superseded/ (is it open in another program?); do not use it")
                an.note_absent_products(r, acfg, combined=True, aside=aside)
            continue
        # KNOWN_ISSUES 86, 87: no figure and no table of a file that was not verified. Figures that are there already were
        # made after this comparison, or by 1.3.1 or earlier, which made none: then the file is compared now
        finished = not a.force and an.already_analysed(r, acfg)
        unproven = an.made_without_comparison(r, acfg)
        changed = output_changed(r, conv) if unproven or not finished else ""
        if finished and not changed:
            rec, folder = an.analysis_record(r, acfg), an.analysis_dir(r, acfg)
            rows_ = an.recorded_rows(rec, folder)
            of_131 = rows_ is None                # a record of 1.3.1 or before
            if of_131:
                rows_ = an.indexed_rows(rec, indexed.get(key, []), folder)
                if rows_ is not None and key in in_missing:
                    kept.add(key)
                elif rows_ is not None:           # that table was set aside, now or in a run with --match, or it has none
                    fields = an.missing_fields(rec, folder)
                    rows_ = None if fields is None else (*rows_[:2], fields)
            if rows_ is not None:
                an.note_absent_products(r, acfg, made=an.listed_outputs(rec) or [], aside=aside)
                an.note_kept_products(r, acfg, there)
                n_skip += 1
                n_blind += unproven and not recorded_sha256(conv)
                n_blind_proj += unproven and projection_unproven(r, conv)
                try:
                    otherwise[f"{r['out_folder']}/{base}"] = an.other_settings(rec, cfg, acfg, r)
                except (ValueError, TypeError, AttributeError, KeyError):         # a record of another form shows nothing
                    pass
                if an.of_an_earlier_reading(r, acfg, rec):              # and not made again: an.KEPT_WHY
                    early.append(r)
                why = an.drawn_otherwise(r, acfg, rec)                  # and not made again, for the same reason
                drawn += [(f"{r['out_folder']}/{base}", why, an.KEPT_WHY.get(an.file_type(r), ("its files cannot be read",))[0])] if why else []
                bins += [f"{r['out_folder']}/{base}"] if an.bins_that_grow(r, acfg, rec) else []
                zeros += [f"{r['out_folder']}/{base}"] if "as measured" in an.planes_not_recorded(conv)[1] else []
                for t, new in zip((idx, skipped, missing), rows_):
                    t += [dict(x, out_folder=key[0]) for x in new]
                done.add(key)
                continue
            log(f"analyse {r['out_folder']}/{base}: the tables in reports/ do not hold its rows (a run was stopped, a table was "
                "set aside, or two folders hold the name): analysed again")
        elif not (finished or a.force or changed):
            if an.waits_for_its_lif(r, acfg):
                n_fail += 1
                why = f"its .lif was changed since its figures were made, and it cannot be analysed again now, because {an.KEPT_WHY['.lif'][0]}"
                log(f"analyse ERROR {r['out_folder']}/{base}: {why}. Its figures and tables stay as they are, with the laser lines and "
                    f"lifetimes of the earlier .lif. {an.KEPT_WHY['.lif'][1]}")
                skipped.append(dict(series=base, kind="all", channel="", reason=why, out_folder=key[0]))
                noted.add(key)
                continue
            why = an.why_again(r, acfg)
            if why:
                log(f"analyse {r['out_folder']}/{base}: {why[:800]}: analysed again")
        why = changed or (output_changed(r, conv) if finished else "")      # finished: its rows are not in the tables
        if why:
            n_fail += 1
            unproven = unproven and not why.startswith(OUTPUT_NOT_READ)
            why = f"{why}: not analysed, run convert"
            log(f"analyse ERROR {r['out_folder']}/{base}: {why}. " + (
                "Its figures and tables were made by a version that did not compare the file (1.3.1 or earlier) and can be those of "
                "the changed one" if unproven else "Figures and tables that it has stay as they are"))
            skipped.append(dict(series=base, kind="all", channel="", reason=why, out_folder=key[0]))
            noted.add(key)                        # the figures of an earlier analysis stay, with their rows
            if unproven:
                try:
                    if not an.note_changed_file(r, acfg, cfg.get("output_root"), acfg.get("output_root")):
                        log(f"WARNING analyse {r['out_folder']}/{base}: its __analysis.json was changed after an earlier run had "
                            "written it: moved to _superseded/")
                except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
                    log(f"WARNING analyse {r['out_folder']}/{base}: its __analysis.json could not be marked: {e!r}. When the right "
                        "file is there again, run --steps analyse --force for this image")
            continue
        compared = bool(recorded_sha256(conv))
        n_blind += not compared
        n_blind_proj += projection_unproven(r, conv)
        occ = 0
        if str(r["path"]).lower().endswith(".lif"):          # k-th LAS X image of that path
            if pd.notna(r.get("lif_entry", float("nan"))) and str(r.get("lif_entry")).strip() != "":
                occ = int(float(r["lif_entry"]))              # matched by catalog (tiles counted; lmproc.naming)
            else:                                             # catalogue without lif_entry: k-th series of the name
                same = series[(series.path == r["path"]) & (series.name.astype(str) == str(r["name"]))]
                occ = int((same.series < r["series"]).sum())
        try:
            of_an_export = an.fitted_from_an_export(r, acfg)
            res = an.analyse_series(r, cfg, versions, acfg, lif_occurrence=occ, log=log, compared=compared)
            if of_an_export and not an.fitted_from_an_export(r, acfg):
                log(f"WARNING analyse {r['out_folder']}/{base}: its lifetimes were fitted from a PTU export, and now none could be found "
                    "or read (the package ptufile reads it). Lifetimes in the new tables, if any, are of the decays that LAS X stored, "
                    "without a phasor of each pixel; the earlier tables are in _superseded/")
            idx += res["index"]
            skipped += res["skipped"]
            missing += res["spectral_missing"]
            done.add(key)
            if res.get("status", "ok") == "ok":
                n_ok += 1
                log(f"analyse OK {r['out_folder']}/{base}: {len(res['index'])} outputs, {len(res['skipped'])} skipped")
            else:                                 # a track raised: counted as failed, retried on the next run
                n_fail += 1
                errs = res.get("errors") or []
                log(f"analyse FAILED {r['out_folder']}/{base}: status {res.get('status')}, {len(errs)} track "
                    f"error(s): {'; '.join(errs)}"[:1000])
        except Exception as e:
            import traceback
            n_fail += 1
            skipped.append(dict(series=base, kind="all", channel="", reason=f"ERROR {e!r}"[:400]))
            done.add(key)
            log(f"analyse ERROR {base}: {e!r}\n" + traceback.format_exc()[-1500:])
            try:
                an.write_failure(r, acfg, f"{e!r}"[:400], versions)
            except OSError as e2:
                log(f"analyse: {base}__analysis.json could not be written: {e2!r}"[:300])
        for t, n in zip((idx, skipped, missing), n_rows):
            for x in t[n:]:
                x["out_folder"] = key[0]
    for name, rows_, cols in (("analysis_index.csv", idx, ["series", "file", "kind", "channel", "scale_bar_um", "notes",
                                                           "out_folder"]),
                              ("analysis_skipped.csv", skipped, ["series", "kind", "channel", "reason", "out_folder"]),
                              ("spectral_missing.csv", missing, ["series", "source", "channel", "field", "reason",
                                                                 "out_folder"])):
        fp = os.path.join(rep, name)
        new = pd.DataFrame(rows_, columns=None if rows_ else cols)
        old = rows_to_keep(fp, "series", done - kept if name == "spectral_missing.csv" else done, known)
        if name == "analysis_skipped.csv" and "kind" in old:
            old = old[(old["kind"] != "all") | old.index.isin(rows_to_keep(fp, "series", noted, known).index)]
        if name == "spectral_missing.csv":        # with the rows that stay for the series in `kept`
            n_fields = len(missing) + len(old) - len(rows_to_keep(fp, "series", done, known))
        save_table(pd.concat([old, new], ignore_index=True) if len(old.columns) else new, fp)
    if n_aside:
        log(f"analyse: {n_aside} earlier file(s) of series whose conversion is not verified moved to _superseded/")
    if zeros:                                     # known issue 672: of those that are analysed now, analyse_series says it
        log(f"WARNING analyse: {len(zeros)} series that are analysed already have planes of zeros, or parts of planes, that can be missing in the source file. They count as measured "
            "in the statistics, histograms and profiles, because it is not known which were recorded, or because no plane of a channel is whole. Where the second decoder was not used, converting with "
            "it shows which they are (--steps catalog,convert,render --force, then analyse): " + ", ".join(zeros[:20]) + (f", and {len(zeros) - 20} more" if len(zeros) > 20 else ""))
    if an.planes_apart_not_done(acfg):
        log("WARNING analyse: analysis.flim.fit.z_mode: per_z does nothing. The planes of a PTU export are added before the fit, as with sum_all_z, and there is "
            "no lifetime for a single plane")
    if n_away:
        log(f"WARNING analyse: {n_away} series left out, because no converted image is where the catalogue says; figures that "
            "they have stay as they are (analysis_skipped.csv). If the archive was moved, run catalog first. Then run convert")
    if former:
        some = list(former)[:10]
        log(f"WARNING analyse: figures and tables of {sum(map(len, former.values()))} series from an earlier run lie in {len(former)} other folder(s), because "
            "analysis.output_root was another one then. They stay there, and no run looks at them any more, so they can show an earlier state of the "
            "image. Move them away, or delete them: " + ", ".join(some) + (f", and {len(former) - 10} more" if len(former) > 10 else ""))
    if n_blind:
        log(f"analyse: {n_blind} OME-TIFF(s) could not be compared with what convert verified: their conversion record holds no "
            "SHA-256 (written by 1.2.0 or earlier). `improc verify` compares them with the run manifests")
    if n_blind_proj:
        log(f"analyse: the projections of {n_blind_proj} series could not be compared with what convert wrote: their conversion "
            "record holds no SHA-256 of them (written by 1.3.1 or earlier). `improc verify` compares them with the run manifests")
    otherwise = {name: keys for name, keys in otherwise.items() if keys}
    if otherwise:
        keys, names = list(dict.fromkeys(k for ks in otherwise.values() for k in ks)), list(otherwise)
        log(f"WARNING analyse: {len(names)} series that are already analysed keep figures and tables that were made with other settings "
            f"than those of this run ({', '.join(keys[:8])}{', ...' if len(keys) > 8 else ''}): {', '.join(names[:20])}"
            f"{', ...' if len(names) > 20 else ''}. Each <base>__analysis.json holds the settings of its figures. To make them again "
            "with the present settings, run --steps analyse --force")
    for n, text in an.kept_texts(early):
        log(f"WARNING analyse: {n} series keep {text}")
    for name, why, not_again in drawn:
        log(f"WARNING analyse {name}: {why} (known issue 185, or a setting of render was changed). It cannot be analysed again now, "
            f"because {not_again}. Do not use the figures that this names")
    if bins:
        log(f"NOTE analyse: the histograms of {len(bins)} series were drawn by version 1.4.0 or earlier with bins that grow in width with "
            "the grey value. They are right and say \"log-spaced bins\"; since 1.4.1 all bins of a histogram have one width. To draw "
            f"them again, run --steps analyse --force: {', '.join(bins[:20])}{', ...' if len(bins) > 20 else ''}")
    log(f"analyse: ok {n_ok}, failed {n_fail}, already analysed {n_skip}; rows of these series: {len(idx)} outputs, "
        f"{len(skipped)} skipped items, {n_fields} missing spectral fields; {time.time() - t0:.0f}s")
    return n_fail


if __name__ == "__main__":
    sys.exit(main())
