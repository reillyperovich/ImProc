# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.combine - one combined PDF of all analysis figures per micrograph.

Purpose: every analysis figure of one micrograph in one PDF, in addition to the
individual PDFs.

For every analysed series (micrograph item) `<base>` with figures in
`<session>/analysis/`, written to its own folder, a sibling of tif/png/meta/analysis
named by the analysis config key `combined_dir` (default 'analysis_ALL'):

    <session>/analysis_ALL/<base>__analysis_ALL.pdf
        page 1   cover: item name, source raw path, instrument, construct,
                 organism (display text from config naming.organism_names,
                 else the code of the folder name), pixel size, acquisition date, lmproc code ids,
                 credit, table of contents (page numbers)
        page 2.. every individual analysis PDF of the item, pages copied
                 verbatim with pypdf (no re-rendering: vector content and
                 embedded images are kept byte-for-byte as page objects),
                 one bookmark per source figure

Order (deterministic): intensity -> spectral -> LAS X FLIM maps -> own
decay-curve fits -> phasor -> fast FLIM -> other; alphabetical by file name
inside a group (GROUPS below).

Rules
  * Inputs = top-level `<base>__*.pdf` files of the analysis folder whose
    longest matching item base is `<base>` (so `X__DECON__*.pdf` never lands in
    item `X`). `*__analysis_ALL.pdf`, `_superseded/` and the combined folder are
    never inputs (inputs are read from analysis/ only; the combined folder holds
    only combined PDFs, plus its own `_superseded/` of earlier combined PDFs).
  * Individual PDFs are opened read-only and never changed.
  * Idempotent: an item is skipped (status 'up-to-date') when its combined PDF
    is newer than every input and the input list is unchanged, unless force.
  * An existing combined PDF that is rebuilt is moved to `_superseded/` first
    (rule: nothing is deleted or overwritten); the new file is written
    to a temporary name and renamed.
  * QA: the new file is re-opened under its temporary name and its page count
    must equal the sum of the input page counts + 1 (cover) BEFORE it replaces
    the combined PDF; on a mismatch the earlier combined PDF stays in place.
    Unreadable or locked inputs, a page mismatch or a write failure give a
    non-ok status with the reason; no input is dropped silently (an item with
    an unreadable input gets no new combined PDF).
  * Only verified items are combined: a series whose conversion.json or
    __analysis.json records a status other than 'ok', or whose __analysis.json
    names other planes, another pixel size or other channel names than the
    conversion does now (the figures of an earlier image) or lists a file that
    is gone, or whose figures have no __analysis.json (the analysis did not
    end), gets status 'not-verified' and no new combined PDF.
  * Only the figures of the last analysis are combined: a figure of a kind that
    `analyse` makes and that __analysis.json does not list is left out and named
    in `detail` and in the log.
  Rows go to `<work_dir>/reports/qa_combined_pdfs.csv`.

Credit: Reilly Perovich (ORCID 0009-0002-2767-9060).
"""
from __future__ import annotations

import json
import os
import re

from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

ALL_SUFFIX = "__analysis_ALL.pdf"
DEFAULT_COMBINED_DIR = "analysis_ALL"
CREDIT = "Reilly Perovich (ORCID 0009-0002-2767-9060, https://orcid.org/0009-0002-2767-9060)"

FLIM_IMAGE = r"(?P<image>[A-Za-z0-9._+-]{1,44}__)?"      # the name of the FLIM image stands before flim_ when a series has several (lmproc.analysis.flim_stems)
# (group label, regex on the figure kind = file name minus '<base>__' and '.pdf')
GROUPS = [
    ("intensity", re.compile(r"^(ch\d+_intensity|intensity.*|z_profile|t_profile|rgb_histogram(_c\d+)?)$")),
    ("spectral", re.compile(r"^(spectral.*|emission_profile)$")),
    ("LAS X FLIM maps", re.compile(rf"^{FLIM_IMAGE}flim_lasx_")),
    ("own decay-curve fits", re.compile(rf"^{FLIM_IMAGE}flim_(fit|tailfit|decay)")),
    ("phasor", re.compile(rf"^{FLIM_IMAGE}flim_phasor")),
    ("fast FLIM", re.compile(rf"^{FLIM_IMAGE}flim_fastflim")),
]
OTHER = "other"
# The kinds that `analyse` writes under the name of a series (lmproc/analysis.py, spectral.py, flim.py). A file
# <base>__<something else> was put there by somebody and is never moved or left out (for the names of FLIM images see is_product).
PRODUCTS = re.compile(r"^(ch\d+_intensity|intensity_stats|[zt]_profile|rgb_histogram(_c\d+)?|spectral_windows|"
                      rf"emission_profile|{FLIM_IMAGE}flim_(lasx_(meantau|components|tauhist|fitqc)_ch\d+|"
                      r"lasx_(phasorplot|fitparams|mapstats)|fastflim_ch\d+|fit_ch\d+|fits|phasor(_ch\d+)?|summary))$")
# QA statuses that are not a failure of the combine step; every other status is counted as failed by lmproc.cli.
# 'not-verified' (conversion or analysis status not ok: nothing combined) is counted by the analyse step that
# recorded it; lmproc.cli counts it as a combine failure only for `--steps analyse --combine`, where no
# analysis runs.
COMBINE_OK = ("ok", "up-to-date", "no-inputs", "not-verified")
QA_COLUMNS = ["item", "out_folder", "analysis_dir", "n_inputs", "sum_input_pages", "combined_pages",
              "expected_pages", "status", "detail", "combined_pdf", "inputs"]


def group_of(kind: str) -> tuple[int, str]:
    for i, (label, rx) in enumerate(GROUPS):
        if rx.search(kind):
            return i, label
    return len(GROUPS), OTHER


def is_product(kind: str, beside=None) -> bool:
    """True for a kind of figure or table that `analyse` writes itself (PRODUCTS). beside: the names in the same folder (names_beside). A name before
    flim_ is that of a FLIM image only when its flim_summary.json, which `analyse` writes for each, is one of them; otherwise somebody put the file there."""
    m = PRODUCTS.match(kind)
    return bool(m) and (not m["image"] or beside is None or m["image"] + "flim_summary.json" in beside)


def names_beside(names, base: str) -> set:
    """The names of the files of one series, without <base>__ (for is_product)."""
    return {f[len(base) + 2:] for f in names if f.startswith(base + "__")}


def item_bases(analysis_dir: str) -> list[str]:
    """Item bases present in an analysis folder (from `<base>__analysis.json`)."""
    if not os.path.isdir(analysis_dir):
        return []
    return sorted(f[:-len("__analysis.json")] for f in os.listdir(analysis_dir)
                  if f.endswith("__analysis.json"))


def item_inputs(analysis_dir: str, base: str, all_bases: list[str] | None = None) -> list[dict]:
    """Ordered input PDFs of one item: [{'path', 'kind', 'group', 'group_index'}]."""
    all_bases = sorted(set((all_bases or []) + [base]))
    out = []
    if not os.path.isdir(analysis_dir):
        return out
    for f in os.listdir(analysis_dir):
        p = os.path.join(analysis_dir, f)
        if not (f.lower().endswith(".pdf") and os.path.isfile(p)) or f.endswith(ALL_SUFFIX):
            continue
        owners = [b for b in all_bases if f.startswith(b + "__")]
        if not owners or max(owners, key=len) != base:
            continue
        kind = f[len(base) + 2:-4]
        gi, gl = group_of(kind)
        out.append({"path": p, "file": f, "kind": kind, "group": gl, "group_index": gi})
    out.sort(key=lambda r: (r["group_index"], r["file"]))
    return out


def cover_text(meta: dict) -> str:
    """What the cover page says of the image (item_meta), as text for the PDF metadata. Without the path of the source file and
    without the versions: an archive that was moved, or read with a new version, needs no new PDFs for that."""
    def cell(v):
        return "" if v is None or str(v).strip() in ("", "nan", "None") else str(v)
    return json.dumps({k: cell(meta.get(k)) for k in ("out_folder", "source_series", "instrument", "organism", "construct",
                                                      "acquisition_date", "pixel_size")}, sort_keys=True)


def is_up_to_date(combined: str, inputs: list[dict], cover: str | None = None) -> bool:
    """True when the combined PDF exists, is newer than every input and lists exactly these inputs (recorded in its PDF
    metadata), and its cover page says of the image what it would say now (cover: cover_text; KNOWN_ISSUES 118). The PDF of
    1.3.1 or earlier does not record that, and its cover can be that of an earlier image (KNOWN_ISSUES 70): made again once."""
    if not os.path.exists(combined) or not inputs:
        return False
    t = os.path.getmtime(combined)
    if any(os.path.getmtime(r["path"]) >= t for r in inputs):
        return False
    try:
        from pypdf import PdfReader
        meta = PdfReader(combined).metadata or {}
        listed = json.loads(meta.get("/LmprocInputs", "[]"))
        if cover is not None and meta.get("/LmprocCover") != cover:
            return False
    except Exception:
        return False
    return listed == [r["file"] for r in inputs]


def _cover_pdf(path: str, meta: dict, toc: list[tuple[int, str, str]]) -> None:
    """One A4 portrait page (vector text) written with matplotlib."""
    import matplotlib
    matplotlib.rcdefaults()                              # not the settings of the computer (known issue 588)
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    fig = plt.figure(figsize=(8.27, 11.69))
    y = 0.955
    fig.text(0.07, y, "Analysis figures (combined)", fontsize=15, weight="bold", va="top")
    y -= 0.035
    fig.text(0.07, y, str(meta.get("item", "")), fontsize=10.5, family="monospace", va="top")
    y -= 0.03
    fields = [("Output folder", meta.get("out_folder")), ("Source (raw)", meta.get("source")),
              ("Source series", meta.get("source_series")), ("Instrument", meta.get("instrument")),
              ("Organism", meta.get("organism")), ("Construct", meta.get("construct")),
              ("Acquisition date", meta.get("acquisition_date")), ("Pixel size", meta.get("pixel_size")),
              ("Figures made by", meta.get("figures_code")), ("Combined by", meta.get("combine_code")),
              ("Credit", CREDIT)]   # no build time on the page (since 1.2.0): the run manifest holds it
    import textwrap
    for k, v in fields:
        v = "" if v is None else str(v)
        v = "not recorded" if v.strip() in ("", "nan", "None") else v
        # monospace 8 pt is ~0.067 in per character: 78 characters fit the 5.5 in column
        mono = k == "Source (raw)"
        lines = textwrap.wrap(v, 78 if mono else 92, break_on_hyphens=False) or [""]
        fig.text(0.07, y, k, fontsize=8, weight="bold", va="top")
        for j, ln in enumerate(lines):
            fig.text(0.27, y - j * 0.0145, ln, fontsize=8, va="top", family="monospace" if mono else None)
        y -= 0.0145 * len(lines) + 0.005
    y -= 0.01
    fig.text(0.07, y, "Contents", fontsize=11, weight="bold", va="top")
    y -= 0.022
    fig.text(0.07, y, "Pages after the cover are the individual analysis PDFs, copied verbatim (not re-rendered); "
             "each also exists as a separate file.", fontsize=7, va="top", style="italic")
    y -= 0.02
    n = len(toc)
    size = 7.5 if n <= 40 else 6.0
    step = 0.0135 if n <= 40 else 0.011
    for page, group, f in toc:
        fig.text(0.07, y, f"p. {page:>3d}", fontsize=size, family="monospace", va="top")
        fig.text(0.14, y, group, fontsize=size, va="top")
        fig.text(0.33, y, f, fontsize=size, family="monospace", va="top")
        y -= step
    # pdf_metadata: no creation date unless SOURCE_DATE_EPOCH is set (the same bytes in every run with --identical-bytes)
    with PdfPages(path, metadata=_prov.pdf_metadata({"Author": "Reilly Perovich, ORCID 0009-0002-2767-9060",
                                                    "Title": f"{meta.get('item', '')} analysis cover"})) as pp:
        pp.savefig(fig)
    plt.close(fig)


def combined_dir_of(analysis_dir: str, name: str | None = None) -> str:
    """<session>/<combined_dir>: sibling of the item's analysis folder. `name` must be a plain folder name (no
    path separator, not absolute, not '.' or '..'); the command line refuses any other value before a run."""
    name = name or DEFAULT_COMBINED_DIR
    if name.strip() != name or name in (".", "..") or any(c in name for c in "/\\:") or os.path.isabs(name):
        raise ValueError(f"combined_dir must be a plain folder name, got {name!r}")
    d = os.path.join(os.path.dirname(os.path.normpath(analysis_dir)), name)
    if os.path.normcase(os.path.normpath(d)) == os.path.normcase(os.path.normpath(analysis_dir)):
        raise ValueError("combined_dir must differ from the analysis folder")
    return d


def combine_item(analysis_dir: str, base: str, meta: dict | None = None, all_bases: list[str] | None = None,
                 force: bool = False, combine_code: str = "", out_dir: str | None = None,
                 listed: list | None = None) -> dict:
    """Build `<out_dir>/<base>__analysis_ALL.pdf` (default out_dir: the
    'analysis_ALL' sibling of `analysis_dir`) from the item's PDFs in
    `analysis_dir`. `listed` = the files that <base>__analysis.json lists: a figure of a kind that `analyse` makes
    (is_product) and that is not among them is of an earlier analysis (1.3.1 or before left those of a channel that
    was gone); it is left out and named in `detail`. Without `listed` nothing is left out. Returns one QA row."""
    import tempfile
    from pypdf import PdfReader, PdfWriter
    meta = dict(meta or {})
    out_dir = out_dir or combined_dir_of(analysis_dir)
    out = os.path.join(out_dir, base + ALL_SUFFIX)
    inputs = item_inputs(analysis_dir, base, all_bases if all_bases is not None else item_bases(analysis_dir))
    stems = None if listed is None else {os.path.splitext(f)[0] for f in listed}
    beside = names_beside(os.listdir(analysis_dir), base) if inputs else ()
    old = [r["file"] for r in inputs
           if stems is not None and is_product(r["kind"], beside) and os.path.splitext(r["file"])[0] not in stems]
    inputs = [r for r in inputs if r["file"] not in old]
    left_out = "" if not old else "not of the last analysis, left out: " + ", ".join(old)
    row = {"item": base, "out_folder": meta.get("out_folder", ""), "analysis_dir": analysis_dir,
           "n_inputs": len(inputs), "sum_input_pages": None, "combined_pages": None, "expected_pages": None,
           "status": "", "detail": "", "combined_pdf": out, "inputs": "; ".join(r["file"] for r in inputs)}
    if not inputs:
        row.update(status="no-inputs", detail="; ".join(filter(None, ["no individual analysis PDF for this item",
                                                                      left_out])))
        return row
    readers, bad = [], []
    for r in inputs:
        try:
            with open(r["path"], "rb") as fh:
                data = fh.read()
            import io
            rd = PdfReader(io.BytesIO(data))
            r["pages"] = len(rd.pages)
            readers.append((r, rd))
        except Exception as e:                      # locked, truncated, not a PDF ...
            bad.append(f"{r['file']}: {type(e).__name__}: {e}"[:300])
    if bad:
        row.update(status="input-unreadable", detail=" | ".join(bad))
        return row
    total = sum(r["pages"] for r in inputs)
    row.update(sum_input_pages=total, expected_pages=total + 1)
    if not force and is_up_to_date(out, inputs, cover_text(meta) if meta else None):
        try:
            row["combined_pages"] = len(PdfReader(out).pages)
        except Exception as e:
            row.update(status="combined-unreadable", detail=f"{type(e).__name__}: {e}"[:300])
            return row
        ok = row["combined_pages"] == total + 1
        row.update(status="up-to-date" if ok else "page-mismatch",
                   detail=left_out if ok else f"combined has {row['combined_pages']} pages, expected {total + 1}")
        if ok:
            _prov.note_kept(out)
        return row
    # table of contents: page numbers in the combined file (cover = 1)
    toc, page = [], 2
    for r in inputs:
        toc.append((page, r["group"], r["file"]))
        page += r["pages"]
    meta.setdefault("item", base)
    meta["combine_code"] = combine_code or meta.get("combine_code", "")
    os.makedirs(out_dir, exist_ok=True)
    fd_, tmp_cover = tempfile.mkstemp(suffix=".pdf", prefix="lmproc_cover_")   # outside the combined folder
    os.close(fd_)
    tmp_out = out + ".tmp"
    try:
        _cover_pdf(tmp_cover, meta, toc)
        w = PdfWriter()
        cov = PdfReader(tmp_cover)
        if len(cov.pages) != 1:
            raise RuntimeError(f"cover has {len(cov.pages)} pages")
        w.add_page(cov.pages[0])
        w.add_outline_item(title="Cover and contents", page_number=0)
        start = 1
        for r, rd in readers:
            for pg in rd.pages:
                w.add_page(pg)                       # page object copied as is (no re-rendering)
            w.add_outline_item(title=f"{r['group']}: {r['kind']}", page_number=start)
            start += r["pages"]
        w.add_metadata({"/Title": f"{base} - all analysis figures", "/Author": "Reilly Perovich, ORCID 0009-0002-2767-9060",
                        "/Subject": "lmproc combined analysis PDF", "/LmprocInputs": json.dumps([r["file"] for r in inputs]),
                        "/LmprocCover": cover_text(meta), "/LmprocCode": str(meta.get("combine_code", ""))})
        with open(tmp_out, "wb") as fh:
            w.write(fh)
        import io
        with open(tmp_out, "rb") as fh:           # read into memory: the file is not held open on Windows
            n_tmp = len(PdfReader(io.BytesIO(fh.read())).pages)
        if n_tmp != total + 1:                   # checked before the final file is replaced
            row.update(status="page-mismatch", combined_pages=n_tmp,
                       detail=f"new combined PDF has {n_tmp} pages, expected {total + 1}; earlier file kept")
            os.remove(tmp_out)                   # our own temporary file only
            return row
        if os.path.exists(out):
            from .convert import move_aside
            move_aside(out)                          # never overwrite
        _prov.embed_pdf(tmp_out, "lmproc", "analyse.combine", name=out)     # incremental update, pages untouched
        noted = _prov.note_finished([out], {out: tmp_out})   # before it has its name: the next run takes it as done from then on
        _prov.again(lambda: os.replace(tmp_out, out))
        _prov.note_named(noted)
    except Exception as e:
        hint = " (is it open in another program?)" if isinstance(e, PermissionError) else ""
        row.update(status="write-failed", detail=f"{type(e).__name__}: {e}"[:260] + hint)
        for p in (tmp_out,):
            if os.path.exists(p):
                try:
                    os.remove(p)                     # our own temporary file only
                except OSError:
                    pass
        return row
    finally:
        if os.path.exists(tmp_cover):
            try:
                os.remove(tmp_cover)                 # our own temporary file only
            except OSError:
                pass
    n = len(PdfReader(out).pages)
    row["combined_pages"] = n
    ok = n == total + 1
    row.update(status="ok" if ok else "page-mismatch",
               detail=left_out if ok else f"combined has {n} pages, expected {total + 1}")
    return row


def item_meta(row: dict, analysis_json: dict | None = None,
              tree_commits: dict | None = None, organism_names: dict | None = None) -> dict:
    """Cover-page fields from the catalogue row, the conversion record and the
    item's __analysis.json (every value as recorded; 'not recorded' if absent).
    Never from worked_up_images.csv: `report` runs after `analyse`, so that table
    is of the run before and can describe an earlier image of this name.
    `organism_names` = {code: display text} (config naming.organism_names); a code
    without an entry is shown as the code."""
    from .analysis import input_identity
    from .report import catalogue_pixel_size_x, instrument_text
    aj = analysis_json or {}
    tree_commits = tree_commits or {}
    folder = str(row.get("out_folder") or "")
    m = re.match(r"^\d{4}_\d{2}_\d{2}_([A-Za-z]{2})_", folder)
    org = (organism_names or {}).get(m.group(1), m.group(1)) if m else None
    size = (aj.get("inputs") or {}).get("pixel_size_um") or {}       # that of the OME-TIFF which the figures show
    if "x" not in size and isinstance(row.get("out_tif"), str):
        size = input_identity(row)["pixel_size_um"] or {}            # that which `convert` wrote
    px = size["x"] if "x" in size else catalogue_pixel_size_x(row)
    try:
        px = f"{float(px):.6g} um/px (OME PhysicalSizeX)" if float(px) > 0 else None      # NaN: an empty cell, uncalibrated
    except (TypeError, ValueError):
        px = None
    trees = sorted({str(aj.get("lmproc_git_tree") or "")} - {""})
    fig_code = "; ".join(f"lmproc tree {t[:12]}" + (f" = commit {tree_commits[t][:12]}" if t in tree_commits else "")
                         for t in trees) or None
    cons = row.get("construct")
    if cons in (None, "") or str(cons) == "nan":
        cons = row.get("construct_window")
    return {"item": row.get("out_base"), "out_folder": folder, "source": row.get("path"),
            "source_series": row.get("series"), "instrument": instrument_text(row),
            "organism": org, "construct": cons, "acquisition_date": row.get("acq_local_date"),
            "pixel_size": px, "figures_code": fig_code}


def _earlier_combined(path: str, failed: bool) -> str:
    """What becomes of the combined PDF of an earlier run when none can be made now, as the end of the line in run.log.
    failed: the conversion or the analysis of the series ended with an error, so its earlier figures are in
    _superseded/, and the PDF goes there too. Otherwise a next run can still find that it is a current one."""
    if not os.path.exists(path):
        return ""
    if failed:
        from .convert import move_aside
        try:
            move_aside(path)
            return ". The combined PDF of an earlier run is now in _superseded/"
        except OSError as e:                      # on Windows, a file that another program holds open
            return (f". WARNING: the combined PDF of an earlier run could not be moved to _superseded/ (is it open in another "
                    f"program?); do not use it: {path} ({type(e).__name__})")
    return f". The combined PDF of an earlier run stays, and nothing shows that it is still right: {path}"


def _conversion_status(row: dict):
    """Status of the conversion of this series (lmproc.convert.recorded_conversion): None without a record,
    'UNREADABLE' if not parsable, 'RECORD_OF_ANOTHER_SOURCE' for that of another source file or series."""
    from .convert import recorded_conversion
    return recorded_conversion(row)[0]


def run_combine(todo, wd: str, acfg: dict, versions: dict, force: bool = False, log=print,
                tree_commits: dict | None = None, organism_names: dict | None = None, known=None) -> list[dict]:
    """Combine every item of `todo` (catalogue rows) and update
    <wd>/reports/qa_combined_pdfs.csv (rows of other items are kept; `known`: the series of the catalogue,
    lmproc.cli.catalogue_keys). An item whose
    meta/<base>.conversion.json or <base>__analysis.json records a status other than 'ok' is not combined
    (status 'not-verified'). Returns the QA rows; lmproc.cli counts statuses outside COMBINE_OK as failed."""
    import pandas as pd
    from . import analysis as an
    rep = os.path.join(wd, "reports")
    os.makedirs(rep, exist_ok=True)
    tree = versions.get("git_tree_lmproc", "")
    code = f"lmproc.combine, lmproc tree {tree[:12]}" + (f" = commit {tree_commits[tree][:12]}"
                                                        if tree_commits and tree in tree_commits else "")
    rows, bases_cache = [], {}
    for r in todo.to_dict("records"):
        if not isinstance(r.get("out_tif"), str):
            continue
        adir = an.analysis_dir(r, acfg)
        if adir not in bases_cache:
            bases_cache[adir] = [*item_bases(adir), *an.bases_beside(r)]
        ast, aj, gone = an.analysis_status(r, acfg)
        cst = _conversion_status(r)
        again = ast in (an.STATUS_OF_ANOTHER_CONVERSION, an.STATUS_OF_A_CHANGED_FILE, an.STATUS_OF_AN_EARLIER_READING,
                        an.STATUS_IN_FALSE_COLOURS, an.STATUS_DRAWN_OTHERWISE, an.STATUS_FILES_MISSING)  # recorded: "ok"
        why = [f"{k} status {v}" for k, v in (("conversion", cst), ("analysis", None if again else ast))
               if v is not None and v != "ok"]
        if not why and again:
            steps = "steps convert and" if ast == an.STATUS_OF_A_CHANGED_FILE else "step"
            why = [f"analysis status {ast}{f' ({gone})' if gone else ''}, run the {steps} analyse"]
        # figures without the record of the conversion (a `convert` that was stopped: nothing says that they show the image
        # that is there now) or without that of the analysis, which `analyse` writes last (stopped: some may be missing)
        if not why and (cst is None or not aj) and any(is_product(p["kind"], names_beside(os.listdir(adir), r["out_base"])) for p in
                                                       item_inputs(adir, r["out_base"], bases_cache[adir])):
            why = ["conversion status NOT_CONVERTED (no conversion record), run the step convert" if cst is None else
                   f"analysis status NOT_ANALYSED (figures without {r['out_base']}__analysis.json), run the step analyse"]
        if why:                                  # stale figures of an unverified series are never combined
            q = {c: None for c in QA_COLUMNS}
            q.update(item=r["out_base"], out_folder=r.get("out_folder", ""), analysis_dir=adir, n_inputs=0,
                     status="not-verified", detail="; ".join(why) + ": not combined", combined_pdf="", inputs="")
            rows.append(q)
            old = os.path.join(combined_dir_of(adir, acfg.get("combined_dir") or DEFAULT_COMBINED_DIR),
                               r["out_base"] + ALL_SUFFIX)
            log(f"combine {r['out_base']}: not-verified ({'; '.join(why)}); not combined" + _earlier_combined(
                old, failed=cst not in (None, "ok") or ast in ("FAILED", "partial")))
            continue
        meta = item_meta(r, aj, tree_commits, organism_names)
        q = combine_item(adir, r["out_base"], meta, bases_cache[adir], force=force, combine_code=code,
                         out_dir=combined_dir_of(adir, acfg.get("combined_dir") or DEFAULT_COMBINED_DIR),
                         listed=an.listed_outputs(aj))
        rows.append(q)
        if "left out" in (q.get("detail") or ""):
            log(f"combine {r['out_base']}: {q['detail']}"[:1000])
        if q["status"] not in COMBINE_OK:
            log(f"combine {r['out_base']}: {q['status']} {q['detail']}"[:400])
    fp = os.path.join(rep, "qa_combined_pdfs.csv")
    new = pd.DataFrame(rows, columns=QA_COLUMNS)
    from .cli import rows_to_keep
    from .tables import save_table
    old = rows_to_keep(fp, "item", {(str(q.get("out_folder")), str(q["item"])) for q in rows}, known)
    if len(old):
        new = pd.concat([old, new], ignore_index=True)
    save_table(new, fp)
    st = pd.Series([q["status"] for q in rows]).value_counts().to_dict() if rows else {}
    log(f"combine: {len(rows)} items; status {st}; -> {fp}")
    return rows
