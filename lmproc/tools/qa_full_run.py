# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.qa_full_run -- post-run QA for an lmproc run (read-only on sources and outputs;
writes only its tables into <work_dir>/reports, and the run manifest that lists them).

Purpose
    After `python -m lmproc ... --steps catalog,convert,render,analyse`, check that every series to
    convert was converted and analysed, that every PNG and every analysis figure with an image
    panel carries a scale bar, and summarise the FLIM fits.

How to run (repository root, conda env lmproc)
    python -m lmproc.tools.qa_full_run --config <pipeline.yaml>
    python -m lmproc.tools.qa_full_run --config <pipeline.yaml> --match "<regex>" [--match-base "<regex>"] [--limit N]

Scope
    Without --match, --match-base or --limit every series that the catalogue has to convert is checked, so after a
    run limited with these options the series it did not select are counted as not ok ("not run": no conversion
    record) and the exit code is 1. Give qa_full_run the same --match, --match-base and --limit as the run to check
    only the series the run selected: they choose the same series in the same way (lmproc.cli.select_todo, then the
    first N), from the same catalogue. The scope is written into qa_summary.json.
    A series is its output folder and base name (two folders can hold the same base name): figures, FLIM fits and
    skipped items are counted for the series in the scope only.

Inputs (from the configuration: work_dir)
    <work_dir>/catalog_series.csv, <work_dir>/scale_bars.csv, <work_dir>/scale_bar_missing.csv (optional),
    <work_dir>/reports/analysis_index.csv, <work_dir>/reports/analysis_skipped.csv (optional), and the
    files these tables name (conversion.json, __analysis.json, __flim_fits.csv, __flim_summary.json).
    __analysis.json is looked for where lmproc.analysis writes it (lmproc.analysis.analysis_dir: under
    analysis.output_root when that is set, else <session>/analysis).

Writes
  reports/flim_fit_summary.csv   one row per FLIM acquisition x channel x fit type (selected
                                 reconvolution fit and selected tail fit): model, IRF, n_exp,
                                 satellite, photons, chi2_red, quality ('poor' outside the
                                 configured chi2_red range), resolution flag (sub-bin), headline
                                 lifetime +- SE (statistical and systematics-aware), plus the
                                 number of candidate fits and of sub-bin candidates. A run without
                                 any FLIM acquisition gives the header only and FLIM counts of 0; an
                                 acquisition without an own fit has one row with the reason.
  reports/qa_scale_bars.csv      every PNG on disk under each converted series' png/ folder and
                                 every analysis figure (PNG/PDF): has_bar, reason if none.
  reports/qa_series_status.csv   every catalogue series to convert (in the scope given): conversion status
                                 (NOT_CONVERTED = no conversion record, the series was not run;
                                 RECORD_OF_ANOTHER_SOURCE = the record under the name is that of another source
                                 file or series; UNREADABLE), analysis status (NOT_ANALYSED; UNREADABLE;
                                 ANALYSIS_OF_ANOTHER_CONVERSION = the figures show an earlier image;
                                 ANALYSIS_OF_A_CHANGED_FILE = 1.3.1 or earlier can have made them of an OME-TIFF that
                                 was changed: convert has made it again since, or
                                 analyse found the changed one;
                                 ANALYSIS_OF_AN_EARLIER_READING = the bits per value or the laser lines that the source file
                                 states were not read for them (by 1.3.1 or earlier, or because the saved metadata could
                                 not be read; KNOWN_ISSUES 100, 102), or 1.3.1 or earlier fitted the decays of a .lif
                                 (KNOWN_ISSUES 108, 109): run the step analyse; without the .lif that was
                                 converted, the PTU export from which its decays were fitted, or the saved metadata of a
                                 .vsi, this cannot be done: 'ok', and the reason says it;
                                 ANALYSIS_PANEL_IN_FALSE_COLOURS = 1.4.0 or earlier drew the image panel of a figure
                                 without a scale bar in colours (KNOWN_ISSUES 139): run the step analyse;
                                 ANALYSIS_DRAWN_OTHERWISE = a time profile along the wavelengths of a .lif, a colour
                                 histogram that rises with the width of its bins, or an image panel on another display
                                 range than render uses now (KNOWN_ISSUES 185): run the step analyse;
                                 ANALYSIS_FILES_MISSING = a file that __analysis.json lists is gone (since 1.5.0 also a table
                                 or side file beside a figure; an analysis of an earlier version does not list
                                 these: a WARNING says so);
                                 ANALYSIS_NOT_IN_INDEX = analysis_index.csv has no row of one: run the step analyse;
                                 ANALYSIS_REFUSED = the last `analyse` refused the image, so its figures are of an earlier one),
                                 reason for anything not 'ok', with the names of those files.
  reports/qa_summary.json        the counts above, the scope (match, match_base, limit) and, beside
                                 series_to_convert (in the scope), series_in_catalogue_to_convert and
                                 conversion_not_run.
  improc_manifest.json           in <work_dir>, the run manifest, like that of `python -m lmproc`: it lists
                                 these tables for `python -m improc verify`; the manifest of the run before is kept in
                                 _superseded/ (docs/PROVENANCE.md).
Parameters: --config; --match, --match-base and --limit as on `python -m lmproc` (above, "Scope");
    --identical-bytes is accepted, as on every command line of the toolkit, and changes nothing here (no record is
    embedded in the tables). Requires pandas, pyyaml.
Exit code 0 every series in the scope converted and analysed (a source file or a .proj.npz that is not there now is
    named, and is no fault); 1 at least one is not, or a PNG, a combined PDF or an original_metadata.json is gone, or a source file is incomplete now, or the scope holds no series
    (nothing was checked), or a table of the run is not there (catalog_series.csv, scale_bars.csv or
    reports/analysis_index.csv: the message names the step that writes it; nothing is checked or written), or the run
    manifest could not be written;
    2 work_dir inside the code repository, a wrong command line (an invalid --match or
    --match-base, a negative --limit), or a value of IMPROC_IDENTICAL_BYTES other than 1, 0 or empty.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
import os
import re
import sys

import pandas as pd
import yaml

from improc import provenance as _prov

PLOT_RX = re.compile(r"plot \(no scale bar\)|no image panel|line plot|histograms only|it is a plot|"
                     r"plot, not a micrograph|wavelength diagram|not directly comparable", re.I)


NOT_IN_TABLE = "ANALYSIS_NOT_IN_INDEX"
ANALYSIS_REFUSED = "ANALYSIS_REFUSED"
EMPTY = "THE FILE IS EMPTY (0 bytes)"
IN_NO_TABLE = "NOT IN scale_bars.csv / scale_bar_missing.csv"


def is_empty(path) -> bool:
    try:
        return os.path.getsize(path) == 0
    except (OSError, TypeError):                         # not there: another check says so
        return False


def render_failures(path: str, scope: set) -> list:
    """The series of the scope for which png_skipped.csv says that `render` ended with an error, as <out_folder>/<name>."""
    try:
        t = pd.read_csv(path, dtype=str)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return []
    if not {"base", "out_folder", "reason"} <= set(t.columns):
        return []
    return list(dict.fromkeys(f"{f}/{b}" for f, b, why in zip(t.out_folder, t.base, t.reason)
                              if (str(f), str(b)) in scope and str(why).startswith("render failed")))


def steps_to_run(absent) -> str:
    """The --steps that write the tables of the steps `absent`: from the first of them to 'analyse', because every
    step needs the outputs of the steps before it. 'render' and 'analyse' read the converted files, and no table
    shows here that 'convert' ran, so it is named whenever the table of 'render' is not there."""
    order = ["catalog", "convert", "render", "analyse"]
    first = min(order.index(s) for s in absent)
    return ",".join(order[min(first, 1) if first == 2 else first:])


def read_png_table(path: str, columns: list) -> pd.DataFrame:
    """scale_bars.csv or scale_bar_missing.csv. A run without one PNG of the kind writes the table without a column
    name (or it is not there, or blank): then a table without a row that has `columns`."""
    try:
        t = pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame(columns=columns)
    return t if "png" in t.columns else pd.DataFrame(columns=columns)


def median_or_none(values: pd.Series):
    """The median; None without a value (json would write NaN, which is not JSON)."""
    return float(values.median()) if values.notna().any() else None


def rows_by_series(table, series: pd.DataFrame, analysis_dir_of) -> pd.DataFrame:
    """analysis_index.csv or analysis_skipped.csv with the output folder and the name of the series that each row is of
    (lmproc.naming.SeriesOfRows: 1.3.1 or before did not always write the folder, and could write the name 001 as 1), and
    with each file in the present analysis folder of the series: the archive can have been moved since. out_folder is None
    where nothing tells which one of several folders is meant (a skipped item of 1.3.1)."""
    from lmproc.naming import SeriesOfRows
    dirs = {(str(r["out_folder"]), str(r["out_base"])): analysis_dir_of(r) for r in series.to_dict("records")}
    series_of, out = SeriesOfRows(dirs), table.copy()
    blank = [""] * len(out)
    found = [series_of(*cells) for cells in zip(out["series"], out["out_folder"] if "out_folder" in out else blank,
                                                out["file"] if "file" in out else blank)]
    one = [next(iter(o)) if len(o) == 1 and next(iter(o))[0] else None for o in found]
    out["out_folder"] = pd.Series([o and o[0] for o in one], index=out.index, dtype=object)
    names = [{base for _, base in o} for o in found]         # one name, also where several folders hold it
    out["series"] = pd.Series([n.pop() if len(n) == 1 else x for n, x in zip(names, out["series"])], index=out.index,
                              dtype=object)
    if "file" in out:
        out["file"] = pd.Series([os.path.join(dirs[o], os.path.basename(f.replace("\\", "/")))
                                 if o in dirs and isinstance(f, str) else f for o, f in zip(one, out["file"])],
                                index=out.index, dtype=object)
    return out


def channels_without_a_model(summary: dict, fitted: set) -> dict:
    """{number of the channel: the reason} for the channels with a decay of which no reconvolution model is valid (known issue 596). fitted: the numbers of
    those that have one."""
    return {int(k) + 1: str(c["fit_selection"]) for k, c in (summary.get("channels") or {}).items()
            if isinstance(c, dict) and c.get("fit_selection") and int(k) + 1 not in fitted}


def not_fitted_reason(summary: dict) -> str:
    """Why an analysed FLIM acquisition has no own fit: what lmproc.flim wrote for its channels (own_fit_skipped; e.g.
    fit.source is ptu and there is no .ptu file; or skipped, for a channel that was not analysed at all), each reason
    once. A summary without one (an early version) gets the general reason."""
    channels = [c for c in (summary.get("channels") or {}).values() if isinstance(c, dict)]
    # fit_selection: a decay was fitted, and no model is valid (known issue 445)
    said = dict.fromkeys(str(c.get("own_fit_skipped") or c.get("skipped") or c.get("fit_selection")) for c in channels
                         if c.get("own_fit_skipped") or c.get("skipped") or c.get("fit_selection"))
    return "; ".join(said) or (
        "LAS X stored no whole-image decay histogram for this acquisition (FlimData/LifetimeDecays empty) and raw photons "
        f"('{summary.get('raw_format')}') are not decodable: own decay fit and IRF-calibrated phasor not possible; "
        "LAS X maps and Fast FLIM are reported")


def meta_file_missing(row: dict, which: int) -> bool:
    """Whether a file that `convert` writes for every image is gone or empty beside its conversion record. which: its place in
    lmproc.convert.series_records, 1 = <base>.original_metadata.json (`analyse` reads bits, bands and laser lines from it), 2 = <base>.proj.npz
    (`analyse` computes it from the OME-TIFF when it is not there; `render` needs it, and `convert` makes it again)."""
    from lmproc.convert import recorded_output_sha256, series_records
    from lmproc.naming import lp
    from lmproc.analysis import meta_dir_of
    path = lp(series_records(meta_dir_of(row), str(row["out_base"]))[which])
    return bool(recorded_output_sha256(row)) and (is_empty(path) or not os.path.exists(path))


def combined_not_there(table: str, rows: list, acfg: dict) -> list:
    """The combined PDFs that reports/qa_combined_pdfs.csv (`--combine`) says are made, for the series of `rows`, and that are gone or empty now."""
    from lmproc import analysis as an
    from lmproc.combine import ALL_SUFFIX, COMBINE_OK, DEFAULT_COMBINED_DIR, combined_dir_of
    try:
        t = pd.read_csv(table, dtype=str).fillna("")
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return []
    if not {"item", "out_folder", "status", "combined_pdf"} <= set(t.columns):
        return []
    made = {(x.out_folder, x.item) for x in t.itertuples() if x.status in COMBINE_OK and x.combined_pdf}
    name = acfg.get("combined_dir") or DEFAULT_COMBINED_DIR
    paths = [os.path.join(combined_dir_of(an.analysis_dir(r, acfg), name), str(r["out_base"]) + ALL_SUFFIX) for r in rows
             if (str(r["out_folder"]), str(r["out_base"])) in made]
    return [p for p in paths if is_empty(p) or not os.path.exists(p)]


def sources_not_there(rows: list) -> list:
    """The source files of the converted series, each once, that are not there now, with the further files of an image (.ets, .czi of several parts)."""
    from lmproc.convert import recorded_output_sha256, recorded_sources
    paths = dict.fromkeys(p for r in rows if recorded_output_sha256(r) for p in (recorded_sources(r) or [str(r.get("path"))]))
    return [p for p in paths if not os.path.exists(p)]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.tools.qa_full_run",
                                 description="Post-run QA tables of an lmproc run (writes <work_dir>/reports and the run "
                                             "manifest only).")
    ap.add_argument("--config", required=True, help="run configuration used for the run (key work_dir is read)")
    ap.add_argument("--match", default=None,
                    help="the --match of the run: check only the series whose source path matches (regex)")
    ap.add_argument("--match-base", default=None,
                    help="the --match-base of the run: check only the series whose output base name matches (regex)")
    ap.add_argument("--limit", type=int, default=None,
                    help="the --limit of the run: check only the first N series selected (0 = no limit)")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"qa_full_run: {e}", file=sys.stderr)
        return 2
    # the selection of the main command: the same checks (exit code 2) and the same rows
    from lmproc.cli import ConfigError, _inside, _why_not_read, check_selection, select_todo
    try:
        check_selection(a)
    except ConfigError as e:
        print(f"qa_full_run: {e}", file=sys.stderr)
        return 2
    try:                                                 # refused, not a Python error (since 1.4.1, KNOWN_ISSUES 183)
        with open(a.config, encoding="utf8") as fh:
            cfg = yaml.safe_load(fh)
        if not isinstance(cfg, dict) or not isinstance(cfg.get("work_dir"), str):
            raise ConfigError("it has no work_dir")
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ConfigError) as e:
        print(f"qa_full_run: cannot use the configuration {a.config}: {_why_not_read(e)}", file=sys.stderr)
        return 2
    wd = cfg["work_dir"]
    if _inside(wd, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))):
        print(f"qa_full_run: work_dir ({wd}) is inside the code repository; nothing is written there",
              file=sys.stderr)
        return 2
    from lmproc.naming import files_by_base
    from lmproc.report import read_catalog_csv           # text columns stay text (all-digit names), as in the run
    rd = os.path.join(wd, "reports")
    # the tables of the steps that must have run; without one of them nothing can be checked (exit code 1)
    needed = (("catalog", os.path.join(wd, "catalog_series.csv")), ("render", os.path.join(wd, "scale_bars.csv")),
              ("analyse", os.path.join(rd, "analysis_index.csv")))
    absent = [(step, p) for step, p in needed if not os.path.isfile(p)]
    if absent:
        print("qa_full_run: NOT VERIFIED: " + "; ".join(
            f"{p} is not there (written by the step '{step}')" for step, p in absent)
            + f". Run `python -m lmproc --config {a.config} --steps {steps_to_run(step for step, _ in absent)}` "
            "first ('convert' leaves out the series that are already converted); nothing was checked and no table was "
            "written",
            file=sys.stderr)
        return 1
    try:
        S = read_catalog_csv(os.path.join(wd, "catalog_series.csv"))
        if S.empty or "action" not in S.columns:         # written without a row: it has no column either
            raise pd.errors.EmptyDataError
    except pd.errors.EmptyDataError:                     # a catalogue without any image series
        print(f"qa_full_run: NOT VERIFIED: {os.path.join(wd, 'catalog_series.csv')} holds no series (the catalogue "
              "found no image that could be read; see catalog_files.csv, column reason); nothing was checked",
              file=sys.stderr)
        return 1
    _prov.start_run(a.config)
    before = _prov.snapshot_roots([wd])
    T_all = S[S.action == "convert"]
    T = select_todo(T_all, a.match, a.match_base)
    if a.limit:                                          # --limit 0 (or none) = no limit, as in the run
        T = T.head(a.limit)
    from lmproc.cli import place_outside
    place = place_outside(T, cfg["output_root"]) if cfg.get("output_root") else ""
    if place:                                            # a copy of an archive: the files of the original would be checked
        print(f"qa_full_run: NOT VERIFIED: the catalogue in {wd} gives {place} as the place of converted images, and that is not in "
              f"output_root ({cfg['output_root']}): the archive was copied or moved, or output_root was changed, since catalog ran. "
              "Nothing was checked, because the files of that other folder would be. `python -m improc verify <folder>` compares every "
              "file of a copy with the manifests that lie in it", file=sys.stderr)
        return 1
    from lmproc.source_change import mark, replaced_sources
    cut_short = []                                       # images whose source file is an incomplete one now (KNOWN_ISSUES 280)
    T = mark(T, replaced_sources(T.to_dict("records"), wd, incomplete=cut_short))       # an image of an earlier state of its source file is not verified
    scope = {"match": a.match, "match_base": a.match_base, "limit": a.limit or None}
    scoped = any(scope.values())
    from lmproc import analysis as an
    acfg = an.settings(cfg, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    text = {"series": str, "out_folder": str}
    AI = pd.read_csv(os.path.join(rd, "analysis_index.csv"), dtype=text)
    ASk = pd.read_csv(os.path.join(rd, "analysis_skipped.csv"), dtype=text) \
        if os.path.exists(os.path.join(rd, "analysis_skipped.csv")) else pd.DataFrame()
    if not len(ASk):
        ASk = pd.DataFrame(columns=["series", "kind", "channel", "reason"])
    # T_all, not S: a series that is held or skipped has no output paths, and no row in these tables
    AI, ASk = (rows_by_series(t, T_all, lambda r: an.analysis_dir(r, acfg)) for t in (AI, ASk))
    if scoped:                                           # the analysis outputs of the series in the scope only
        in_scope = set(zip(T.out_folder.astype(str), T.out_base.astype(str)))
        bases = {b for _, b in in_scope}                 # a mask is a Series: an empty list would select no column
        AI = AI[pd.Series([k in in_scope for k in zip(AI.out_folder, AI.series)], index=AI.index, dtype=bool)]
        ASk = ASk[pd.Series([k in in_scope or (k[0] is None and k[1] in bases)
                             for k in zip(ASk.out_folder, ASk.series)], index=ASk.index, dtype=bool)]
    SB = read_png_table(os.path.join(wd, "scale_bars.csv"), ["png"])
    SBM = read_png_table(os.path.join(wd, "scale_bar_missing.csv"), ["png", "reason"])

    # ---- FLIM fit summary ----------------------------------------------------
    rows = []
    for f, folder in AI[AI.kind == "fits"][["file", "out_folder"]].itertuples(index=False):
        if not os.path.exists(f):
            continue
        F = pd.read_csv(f)
        base = os.path.basename(f).split("__flim")[0]
        sj = f.replace("__flim_fits.csv", "__flim_summary.json")
        img = ""
        if os.path.exists(sj):
            img = json.load(open(sj, encoding="utf8")).get("image_path", "")
        for (ch, ft), g in F.groupby(["channel", "fit_type"]):
            sel = g[g.selected == True]  # noqa: E712
            n_sub = int(g.resolution_flag.astype(str).str.startswith("unresolved").sum())
            for r in sel.itertuples():
                rows.append(dict(series=base, flim_image=img, channel=ch, detector=r.detector, fit_type=ft,
                                 model=r.model, irf_model=r.irf_model, n_exp=r.n_exp, satellite=r.satellite,
                                 n_photons=r.n_photons, chi2_red=r.chi2_red,
                                 poor=str(r.quality).startswith("poor"), quality=r.quality,
                                 sub_bin=str(r.resolution_flag).startswith("unresolved"), resolution_flag=r.resolution_flag,
                                 headline=r.headline_lifetime, headline_ns=r.headline_lifetime_ns,
                                 headline_se_ns=r.headline_lifetime_ns_se, headline_se_sys_ns=r.headline_lifetime_ns_se_sys,
                                 tau_amp_ns=r.tau_amp_ns, tau_int_ns=r.tau_int_ns, aic=r.aic, bic=r.bic,
                                 n_candidates=len(g), n_candidates_sub_bin=n_sub, fits_csv=f, out_folder=folder))
    # FLIM acquisitions analysed (one __flim_summary.json each) without own fits: give the reason
    fitted = {(r["out_folder"], r["series"]) for r in rows}
    with_model = {(r["out_folder"], r["series"], int(r["channel"])) for r in rows if r["fit_type"] == "reconvolution"}
    for sj, folder in AI[AI.kind == "summary"][["file", "out_folder"]].itertuples(index=False):
        if not (isinstance(sj, str) and sj.endswith("__flim_summary.json") and os.path.exists(sj)):
            continue
        base = os.path.basename(sj).split("__flim")[0]
        d = json.load(open(sj, encoding="utf8"))
        if (folder, base) in fitted:                      # a channel of its own can be without a valid model
            for ch, why in channels_without_a_model(d, {c for f, b, c in with_model if (f, b) == (folder, base)}).items():
                rows.append(dict(series=base, flim_image=d.get("image_path", ""), channel=ch, fit_type="none", quality="NOT FITTED", resolution_flag="",
                                 out_folder=folder, not_fitted_reason=why))
            continue
        rows.append(dict(series=base, flim_image=d.get("image_path", ""), channel="", fit_type="none",
                         quality="NOT FITTED",
                         resolution_flag="", out_folder=folder,
                         not_fitted_reason=not_fitted_reason(d)))
    # The columns that the summary below reads are there without any FLIM acquisition (header only, every count 0; e.g.
    # only TauContrast acquisitions, for which no FLIM analysis is written) and when no acquisition has an own fit.
    FS = pd.DataFrame(rows)
    for c in ["series", "flim_image", "channel", "fit_type", "quality", "resolution_flag", "poor", "sub_bin", "chi2_red",
              "out_folder"]:
        if c not in FS.columns:
            FS[c] = pd.Series(dtype=float if c == "chi2_red" else object)
    FS = FS[[*(c for c in FS.columns if c != "out_folder"), "out_folder"]]               # the last column, as elsewhere
    FS.to_csv(os.path.join(rd, "flim_fit_summary.csv"), index=False)

    # ---- scale bars -------------------------------------------------------------
    qa = []
    def key(p):                                          # <out_folder>/png/<name>: the archive can have been moved since
        return "/".join(str(p).replace("\\", "/").split("/")[-3:])
    bars = set(map(key, SB.png))
    miss = dict(zip(map(key, SBM.get("png", [])), SBM.get("reason", [])))
    pngs = {d: files_by_base(d, g.out_base, ".png") for d, g in T_all.groupby("out_png_dir")}
    for r in T.itertuples():
        for p in (os.path.join(r.out_png_dir, f) for f in pngs[r.out_png_dir].get(r.out_base, ())):
            k, empty = key(p), is_empty(p)
            qa.append(dict(kind="png", series=r.out_base, file=p, has_bar=k in bars and not empty,
                           reason=EMPTY if empty else "" if k in bars else miss.get(k, IN_NO_TABLE)))
    mine_, lost = set(zip(T.out_folder.astype(str), T.out_base.astype(str))), [x["file"] for x in qa if x["reason"] == EMPTY]
    there = {key(x["file"]) for x in qa}
    for t in (SB, SBM):                                  # a PNG that `render` listed and that is not there now
        if {"out_folder", "base"} <= set(t.columns):
            lost += [str(p) for f, b, p in zip(t.out_folder, t.base, t.png) if (str(f), str(b)) in mine_ and key(p) not in there]
    for r in AI[AI.file.str.lower().str.endswith((".png", ".pdf"))].itertuples():
        has = isinstance(r.scale_bar_um, (int, float)) and r.scale_bar_um == r.scale_bar_um or \
            (isinstance(r.scale_bar_um, str) and r.scale_bar_um.strip() != "")
        # emission_profile: lmproc.spectral.emission_profile draws errorbar panels only (no imshow /
        # scale bar), so every figure of that kind is a plot (checked in the code, not per figure)
        plot, empty = bool(PLOT_RX.search(str(r.notes))) or r.kind.startswith("emission_profile"), is_empty(r.file)
        qa.append(dict(kind="analysis:" + r.kind, series=r.series, file=r.file, has_bar=bool(has) and not empty,
                       reason=EMPTY if empty else "" if has else ("plot (no image panel): " + str(r.notes)[:120] if plot
                                                                  else "IMAGE PANEL WITHOUT SCALE BAR")))
    QA = pd.DataFrame(qa, columns=["kind", "series", "file", "has_bar", "reason"])
    QA.to_csv(os.path.join(rd, "qa_scale_bars.csv"), index=False)

    # ---- series status ----------------------------------------------------------
    from lmproc.report import conversion_status          # the same words as conversion_log.csv
    st, in_table, unlisted = [], {}, []
    for x in AI[AI.file.notna()].itertuples():
        in_table.setdefault((x.out_folder, x.series), set()).add(os.path.basename(x.file))
    for r in T.itertuples():
        cs = conversion_status(r._asdict())[0] or "NOT_CONVERTED"
        # in the folder lmproc.analysis writes to (analysis.output_root, else <session>/analysis); "ok" only when the
        # figures show the image of the OME-TIFF as it is now, and are there and in the table
        ast, rec, gone = an.analysis_status(r._asdict(), acfg)
        ast = ast if rec or ast else "NOT_ANALYSED"
        if ast == "ok" and an.BESIDE not in rec:
            unlisted.append(f"{r.out_folder}/{r.out_base}")
        if ast == "ok":
            gone = ", ".join(sorted(set(an.listed_outputs(rec) or []) - in_table.get((str(r.out_folder), r.out_base), set())))
            ast = NOT_IN_TABLE if gone else ast
        early = ast == "ok" and an.of_an_earlier_reading(r._asdict(), acfg, rec)     # known, and kept: KEPT_WHY
        drawn = an.drawn_otherwise(r._asdict(), acfg, rec) if ast == "ok" else ""       # as above: cli.run_analyse names it
        sk = ASk[(ASk.series == r.out_base) & ((ASk.out_folder == str(r.out_folder)) | ASk.out_folder.isna())]
        refused = "; ".join(str(x.reason) for x in sk.itertuples() if x.kind == "all")
        if ast == "ok" and refused:                      # `analyse` refused the image after it had made these figures
            ast, gone = ANALYSIS_REFUSED, refused
        st.append(dict(out_folder=r.out_folder, series=r.out_base, file_class=r.file_class, conversion=cs, analysis=ast,
                       n_analysis_outputs=int(((AI.series == r.out_base) & (AI.out_folder == str(r.out_folder))).sum()),
                       skipped_items="; ".join(f"{x.kind}:{x.reason}" for x in sk.itertuples())[:600] if len(sk) else "",
                       reason=f"{an.KEPT_WHY[an.file_type(r._asdict())][0]}; so it keeps {an.KEPT}" + (f"; and {drawn} (KNOWN_ISSUES 185)" if drawn else "") if early else
                       f"{drawn} (KNOWN_ISSUES 185); it cannot be analysed again now" if drawn else
                       "" if cs == "ok" and ast == "ok" else
                       f"conversion={cs}; analysis={ast}" + (f" ({gone})"[:600] if gone else "")))
    ST = pd.DataFrame(st, columns=["out_folder", "series", "file_class", "conversion", "analysis",
                                   "n_analysis_outputs", "skipped_items", "reason"])
    ST.to_csv(os.path.join(rd, "qa_series_status.csv"), index=False)

    n_not_run = int((ST.conversion == "NOT_CONVERTED").sum())
    summ = dict(scope=scope, series_in_catalogue_to_convert=len(T_all),
                series_to_convert=len(T), conversion_ok=int((ST.conversion == "ok").sum()),
                conversion_not_run=n_not_run,
                conversion_not_ok=ST[ST.conversion != "ok"][["out_folder", "series", "conversion"]].to_dict("records"),
                analysis_ok=int((ST.analysis == "ok").sum()),
                analysis_not_ok=ST[ST.analysis != "ok"][["out_folder", "series", "analysis"]].to_dict("records"),
                png_files=int((QA.kind == "png").sum()), png_with_bar=int(((QA.kind == "png") & QA.has_bar).sum()),
                png_without_bar=QA[(QA.kind == "png") & ~QA.has_bar & ~QA.reason.isin([EMPTY, IN_NO_TABLE])][["file", "reason"]].to_dict("records"),
                analysis_figures=int(QA.kind.str.startswith("analysis").sum()),
                analysis_figures_with_bar=int((QA.kind.str.startswith("analysis") & QA.has_bar).sum()),
                analysis_image_panels_without_bar=QA[QA.reason == "IMAGE PANEL WITHOUT SCALE BAR"][["file"]].to_dict("records"),
                scale_bar_missing_csv_rows=len(SBM),
                flim_acquisitions_analysed=len(set(zip(FS.out_folder, FS.series))),
                flim_acquisitions_fitted=len(fitted),
                flim_acquisitions_not_fitted=FS[(FS.fit_type == "none") & (FS.channel == "")][["out_folder", "series", "flim_image"]].to_dict("records"),
                flim_channels_not_fitted=FS[(FS.fit_type == "none") & (FS.channel != "")][["out_folder", "series", "flim_image", "channel"]].to_dict("records"),
                flim_fit_rows=int((FS.fit_type != "none").sum()), flim_poor=int((FS.poor == True).sum()),  # noqa: E712
                flim_selected_sub_bin=int((FS.get("sub_bin") == True).sum()),  # noqa: E712
                flim_chi2_red_range=(
                    [float(FS.chi2_red.min()), float(FS.chi2_red.max())] if FS.chi2_red.notna().any() else None),
                flim_chi2_red_median_selected_reconvolution=median_or_none(FS[FS.fit_type == "reconvolution"].chi2_red),
                flim_chi2_red_median_selected_tail=median_or_none(FS[FS.fit_type == "tail"].chi2_red))
    from lmproc.convert import SIZE_CONFIRMED, SIZE_NONE, recorded_bar_size_check
    sizes = {}                                           # what a second reading of the source says of the size behind each scale bar
    for r in T.to_dict("records"):
        said = recorded_bar_size_check(r)
        if said:
            sizes.setdefault(said[0], []).append(f"{r['out_folder']}/{r['out_base']}")
    with_png = {str(x["file"]).replace("\\", "/").split("/")[-3] + "/" + str(x["series"]) for x in qa if x["kind"] == "png"
                and x["reason"] not in (EMPTY, IN_NO_TABLE)}
    summ["pixel_size_x_check"] = {k: len(v) for k, v in sizes.items()}
    summ["pixel_size_x_not_confirmed"] = [dict(image=n, check=k) for k, v in sizes.items() if k not in (SIZE_CONFIRMED, SIZE_NONE) for n in v]
    summ["png_listed_and_not_there"] = lost
    summ["png_in_no_table"] = [x["file"] for x in qa if x["reason"] == IN_NO_TABLE]
    summ["render_failed"] = undrawn = render_failures(os.path.join(wd, "png_skipped.csv"), mine_)
    summ["converted_series_without_png"] = [n for n in (f"{r.out_folder}/{r.series}" for r in ST[ST.conversion == "ok"].itertuples()) if n not in with_png]
    summ["saved_metadata_missing"] = no_metadata = [f"{r['out_folder']}/{r['out_base']}" for r in T.to_dict("records") if meta_file_missing(r, 1)]
    summ["combined_pdf_missing"] = no_pdf = combined_not_there(os.path.join(rd, "qa_combined_pdfs.csv"), T.to_dict("records"), acfg)
    summ["projection_missing"] = no_proj = [f"{r['out_folder']}/{r['out_base']}" for r in T.to_dict("records") if meta_file_missing(r, 2)]
    summ["source_file_incomplete_now"] = cut_short
    summ["source_files_not_there"] = no_source = sources_not_there(T.to_dict("records"))
    summ["analysis_of_an_earlier_version_without_file_list"] = unlisted
    with open(os.path.join(rd, "qa_summary.json"), "w", encoding="utf8") as fh:
        json.dump(summ, fh, indent=1, default=str)
    mine = ("reports/flim_fit_summary.csv", "reports/qa_scale_bars.csv", "reports/qa_series_status.csv", "reports/qa_summary.json")
    no_manifest = bool(_prov.write_run_manifests([wd], before, "lmproc", "qa_full_run", lambda rel, _: rel not in mine).failed)
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in summ.items()}, default=str))
    # Exit code, as for the pipeline: 0 = every series in the scope converted and analysed with status ok,
    # 1 = at least one series is not (listed in qa_series_status.csv with the reason), or the scope holds no series
    # ('nothing to check' is not a success, as for `python -m lmproc`).
    status_csv = os.path.join(rd, "qa_series_status.csv")
    if ST.empty:
        print("qa_full_run: NOT VERIFIED: " + (
            f"--match/--match-base/--limit selected none of the {len(T_all)} series to convert" if scoped and len(T_all)
            else "the catalogue has no series to convert") + "; nothing was checked", file=sys.stderr)
        return 1
    n_bad = int(((ST.conversion != "ok") | (ST.analysis != "ok")).sum())
    if n_bad:
        where = ("among the series selected by --match/--match-base/--limit" if scoped
                 else "among the catalogue's series to convert")
        hint = ("" if scoped or not n_not_run else
                "; after a run limited with --match, --match-base or --limit, give qa_full_run the same options "
                "to check only the series the run selected")
        print(f"qa_full_run: {n_bad} of {len(ST)} series NOT ok (conversion or analysis) {where}, "
              f"{n_not_run} of them not run (no conversion record){hint}; see {status_csv}", file=sys.stderr)
    for k, v in sizes.items():
        if k not in (SIZE_CONFIRMED, SIZE_NONE):
            print(f"qa_full_run: WARNING: pixel size of {len(v)} image(s) not confirmed by a second reading of the source ({k}): "
                  + ", ".join(v[:20]) + (f", and {len(v) - 20} more" if len(v) > 20 else "")
                  + ". After an earlier version, run --steps catalog,convert with this one", file=sys.stderr)
    for what, names in (("PNG(s) that `render` listed are not there, or are empty (0 bytes)", lost),
                        ("series whose pictures `render` could not make (png_skipped.csv says why): run the step render", undrawn),
                        ("PNG(s) in png/ that no table of `render` names, such as one that could not be replaced because it was open: do not use them", summ["png_in_no_table"]),
                        ("converted image(s) have no <base>.original_metadata.json in meta/ any more, or an empty one. Put it back from a copy, or run "
                         "convert with --match-base and --force, then the steps after it", no_metadata),
                        ("combined PDF(s) that --combine made are not there, or are empty: run the step analyse with --combine", no_pdf),
                        ("image(s) were converted from a whole source file, and the file is incomplete now. The image is good; put the source file "
                         "back from a copy", cut_short),
                        ("converted image(s) have no PNG (run.log and png_skipped.csv say why)", summ["converted_series_without_png"])):
        if names:
            print(f"qa_full_run: WARNING: {len(names)} {what}: " + ", ".join(names[:20]), file=sys.stderr)
    # no faults of the outputs, so they do not change the exit code
    if no_source:
        print(f"qa_full_run: note: {len(no_source)} source file(s) are not where they were converted from (moved away, or a drive that is not "
              "connected). What was made of them was checked; whether the files are still the same was not: " + ", ".join(no_source[:20])
              + (f", and {len(no_source) - 20} more" if len(no_source) > 20 else ""), file=sys.stderr)
    if no_proj:
        print(f"qa_full_run: note: the .proj.npz in meta/ of {len(no_proj)} image(s) is not there, or is empty. `analyse` computes the projection from "
              "the OME-TIFF; `render` cannot, so run convert, which makes it again from the source file, before render: " + ", ".join(no_proj[:20]) + (f", and {len(no_proj) - 20} more" if len(no_proj) > 20 else ""), file=sys.stderr)
    if unlisted:
        print(f"qa_full_run: WARNING: the analyses of {len(unlisted)} image(s) were made by a version before 1.5.0, which did not list the tables and "
              "side files beside the figures (such as <base>__ch00_intensity.csv). Whether one of these is gone was not checked; "
              "`python -m improc verify <output_root>` compares every file with the manifests: " + ", ".join(unlisted[:20])
              + (f", and {len(unlisted) - 20} more" if len(unlisted) > 20 else ""), file=sys.stderr)
    return 1 if n_bad or no_manifest or lost or undrawn or summ["png_in_no_table"] or no_metadata or no_pdf or cut_short else 0


if __name__ == "__main__":
    sys.exit(main())
