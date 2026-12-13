# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools.qa_full_run -- post-run QA for an lmproc run (read-only on sources and outputs;
writes only into <work_dir>/reports).

Purpose
    After `python -m lmproc ... --steps catalog,convert,render,analyse`, check that every series to
    convert was converted and analysed, that every PNG and every analysis figure with an image
    panel carries a scale bar, and summarise the FLIM fits.

How to run (repository root, conda env lmproc)
    python -m lmproc.tools.qa_full_run --config <pipeline.yaml>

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
                                 any FLIM acquisition gives the header only and FLIM counts of 0.
  reports/qa_scale_bars.csv      every PNG on disk under each converted series' png/ folder and
                                 every analysis figure (PNG/PDF): has_bar, reason if none.
  reports/qa_series_status.csv   every catalogue series to convert: conversion status, analysis
                                 status, reason for anything not 'ok'.
  reports/qa_summary.json        the counts above.
Parameters: --config; --identical-bytes is accepted, as on every command line of the toolkit, and changes
    nothing here (no record is embedded in the tables). Requires pandas, pyyaml.
Exit code 0 every series converted and analysed; 1 at least one is not; 2 work_dir inside the code
    repository, a wrong command line, or a value of IMPROC_IDENTICAL_BYTES other than 1, 0 or empty.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import glob
import json
import os
import re
import sys

import pandas as pd
import yaml

from improc import provenance as _prov

PLOT_RX = re.compile(r"plot \(no scale bar\)|no image panel|line plot|histograms only|it is a plot|"
                     r"plot, not a micrograph|wavelength diagram|not directly comparable", re.I)


def meta_dir(out_tif):
    return os.path.join(os.path.dirname(os.path.dirname(out_tif)), "meta")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lmproc.tools.qa_full_run",
                                 description="Post-run QA tables of an lmproc run (writes <work_dir>/reports only).")
    ap.add_argument("--config", required=True, help="run configuration used for the run (key work_dir is read)")
    _prov.add_identical_bytes_argument(ap, help=_prov.IDENTICAL_BYTES_NO_EFFECT_HELP)
    a = ap.parse_args(argv)
    try:                                                 # the switch of every command line (docs/PROVENANCE.md)
        _prov.identical_bytes_switch(a.identical_bytes)
    except ValueError as e:
        print(f"qa_full_run: {e}", file=sys.stderr)
        return 2
    cfg = yaml.safe_load(open(a.config, encoding="utf8"))
    wd = cfg["work_dir"]
    from lmproc.cli import _inside                       # the test the main command applies to its output folders
    if _inside(wd, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))):
        print(f"qa_full_run: work_dir ({wd}) is inside the code repository; nothing is written there",
              file=sys.stderr)
        return 2
    rd = os.path.join(wd, "reports")
    S = pd.read_csv(os.path.join(wd, "catalog_series.csv"), low_memory=False)
    T = S[S.action == "convert"]
    AI = pd.read_csv(os.path.join(rd, "analysis_index.csv"))
    ASk = pd.read_csv(os.path.join(rd, "analysis_skipped.csv")) if os.path.exists(os.path.join(rd, "analysis_skipped.csv")) else pd.DataFrame()
    SB = pd.read_csv(os.path.join(wd, "scale_bars.csv"))
    SBM_p = os.path.join(wd, "scale_bar_missing.csv")
    SBM = pd.read_csv(SBM_p) if os.path.exists(SBM_p) and os.path.getsize(SBM_p) > 2 else pd.DataFrame(columns=["png", "reason"])

    # ---- FLIM fit summary ----------------------------------------------------
    rows = []
    for f in AI[AI.kind == "fits"].file:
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
                                 n_candidates=len(g), n_candidates_sub_bin=n_sub, fits_csv=f))
    # FLIM acquisitions analysed (one __flim_summary.json each) without own fits: give the reason
    fitted = {r["series"] for r in rows}
    for sj in AI[AI.kind == "summary"].file:
        if not (isinstance(sj, str) and sj.endswith("__flim_summary.json") and os.path.exists(sj)):
            continue
        base = os.path.basename(sj).split("__flim")[0]
        if base in fitted:
            continue
        d = json.load(open(sj, encoding="utf8"))
        rows.append(dict(series=base, flim_image=d.get("image_path", ""), channel="", fit_type="none",
                         quality="NOT FITTED",
                         resolution_flag="",
                         not_fitted_reason=("LAS X stored no whole-image decay histogram for this acquisition "
                                            "(FlimData/LifetimeDecays empty) and raw photons ('%s') are not decodable: "
                                            "own decay fit and IRF-calibrated phasor not possible; LAS X maps and "
                                            "Fast FLIM are reported" % d.get("raw_format"))))
    FS = pd.DataFrame(rows)
    if not len(FS):
        # Run without any FLIM acquisition (e.g. only TauContrast acquisitions, for which no FLIM
        # analysis is written): keep the columns the summary below reads, so the table is written with
        # its header and every FLIM count is 0. With >= 1 row nothing changes.
        FS = pd.DataFrame(columns=["series", "flim_image", "channel", "fit_type", "quality", "resolution_flag",
                                   "poor", "sub_bin", "chi2_red"])
    FS["poor"] = FS.get("poor", False)
    FS.to_csv(os.path.join(rd, "flim_fit_summary.csv"), index=False)

    # ---- scale bars -------------------------------------------------------------
    qa = []
    bars = set(SB.png)
    miss = dict(zip(SBM.get("png", []), SBM.get("reason", [])))
    for r in T.itertuples():
        for p in glob.glob(os.path.join(r.out_png_dir, glob.escape(r.out_base) + "__*.png")):
            qa.append(dict(kind="png", series=r.out_base, file=p, has_bar=p in bars,
                           reason="" if p in bars else miss.get(p, "NOT IN scale_bars.csv / scale_bar_missing.csv")))
    for r in AI[AI.file.str.lower().str.endswith((".png", ".pdf"))].itertuples():
        has = isinstance(r.scale_bar_um, (int, float)) and r.scale_bar_um == r.scale_bar_um or \
            (isinstance(r.scale_bar_um, str) and r.scale_bar_um.strip() != "")
        # emission_profile: lmproc.spectral.emission_profile draws errorbar panels only (no imshow /
        # scale bar), so every figure of that kind is a plot (checked in the code, not per figure)
        plot = bool(PLOT_RX.search(str(r.notes))) or r.kind.startswith("emission_profile")
        qa.append(dict(kind="analysis:" + r.kind, series=r.series, file=r.file, has_bar=bool(has),
                       reason="" if has else ("plot (no image panel): " + str(r.notes)[:120] if plot
                                              else "IMAGE PANEL WITHOUT SCALE BAR")))
    QA = pd.DataFrame(qa)
    QA.to_csv(os.path.join(rd, "qa_scale_bars.csv"), index=False)

    # ---- series status ----------------------------------------------------------
    from lmproc import analysis as an
    acfg = an.settings(cfg, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    st = []
    an_done = set(AI.series)
    for r in T.itertuples():
        cj = os.path.join(meta_dir(r.out_tif), r.out_base + ".conversion.json")
        cs = json.load(open(cj, encoding="utf8")).get("status") if os.path.exists(cj) else "NOT_CONVERTED"
        # the folder lmproc.analysis writes to (analysis.output_root, else <session>/analysis)
        aj = os.path.join(an.analysis_dir(r._asdict(), acfg), r.out_base + "__analysis.json")
        ast = json.load(open(aj, encoding="utf8")).get("status") if os.path.exists(aj) else "NOT_ANALYSED"
        sk = ASk[ASk.series == r.out_base] if len(ASk) else ASk
        st.append(dict(out_folder=r.out_folder, series=r.out_base, file_class=r.file_class, conversion=cs, analysis=ast,
                       n_analysis_outputs=int((AI.series == r.out_base).sum()),
                       skipped_items="; ".join(f"{x.kind}:{x.reason}" for x in sk.itertuples())[:600] if len(sk) else "",
                       reason="" if cs == "ok" and ast == "ok" else f"conversion={cs}; analysis={ast}"))
    ST = pd.DataFrame(st)
    ST.to_csv(os.path.join(rd, "qa_series_status.csv"), index=False)

    summ = dict(series_to_convert=len(T), conversion_ok=int((ST.conversion == "ok").sum()),
                conversion_not_ok=ST[ST.conversion != "ok"][["series", "conversion"]].to_dict("records"),
                analysis_ok=int((ST.analysis == "ok").sum()),
                analysis_not_ok=ST[ST.analysis != "ok"][["series", "analysis"]].to_dict("records"),
                png_files=int((QA.kind == "png").sum()), png_with_bar=int(((QA.kind == "png") & QA.has_bar).sum()),
                png_without_bar=QA[(QA.kind == "png") & ~QA.has_bar][["file", "reason"]].to_dict("records"),
                analysis_figures=int(QA.kind.str.startswith("analysis").sum()),
                analysis_figures_with_bar=int((QA.kind.str.startswith("analysis") & QA.has_bar).sum()),
                analysis_image_panels_without_bar=QA[QA.reason == "IMAGE PANEL WITHOUT SCALE BAR"][["file"]].to_dict("records"),
                scale_bar_missing_csv_rows=len(SBM),
                flim_acquisitions_analysed=int(FS.series.nunique()) if len(FS) else 0,
                flim_acquisitions_fitted=int(FS[FS.fit_type != "none"].series.nunique()) if len(FS) else 0,
                flim_acquisitions_not_fitted=FS[FS.fit_type == "none"][["series", "flim_image"]].to_dict("records") if len(FS) else [],
                flim_fit_rows=int((FS.fit_type != "none").sum()), flim_poor=int((FS.poor == True).sum()),  # noqa: E712
                flim_selected_sub_bin=int((FS.get("sub_bin") == True).sum()),  # noqa: E712
                flim_chi2_red_range=[float(FS.chi2_red.min()), float(FS.chi2_red.max())] if len(FS) else None,
                flim_chi2_red_median_selected_reconvolution=(
                    float(FS[FS.fit_type == "reconvolution"].chi2_red.median()) if len(FS) else None),
                flim_chi2_red_median_selected_tail=(
                    float(FS[FS.fit_type == "tail"].chi2_red.median()) if len(FS) else None))
    json.dump(summ, open(os.path.join(rd, "qa_summary.json"), "w", encoding="utf8"), indent=1, default=str)
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in summ.items()}, default=str))
    # Exit code, as for the pipeline: 0 = every series converted and analysed with status ok,
    # 1 = at least one series is not (listed in qa_series_status.csv with the reason).
    n_bad = int(((ST.conversion != "ok") | (ST.analysis != "ok")).sum()) if len(ST) else 0
    if n_bad:
        print(f"qa_full_run: {n_bad} of {len(ST)} series NOT ok (conversion or analysis); "
              f"see {os.path.join(rd, 'qa_series_status.csv')}", file=sys.stderr)
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main())
