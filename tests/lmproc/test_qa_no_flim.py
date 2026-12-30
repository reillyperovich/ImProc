# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Test of lmproc.tools.qa_full_run on a run WITHOUT any FLIM acquisition.

Why: a run that holds only TauContrast Stellaris files gets no FLIM analysis from lmproc. An
earlier version of the QA script then stopped with
"AttributeError: 'DataFrame' object has no attribute 'fit_type'" (empty FLIM table).
The test builds a minimal synthetic work folder (one converted and analysed series, one PNG
with a scale bar, one analysis figure, no FLIM rows), runs the script and checks that every
QA table is written and that every FLIM count is 0. Synthetic data only; no Java needed.

TestSameNameInTwoFolders and TestNoOwnFit (KNOWN_ISSUES 50): two output folders that hold a series of the same base
name are counted apart, by the tool and by the index tables of the step analyse; a run whose FLIM acquisitions have no
decay to fit ends with its tables instead of a traceback.

Run:  python -m unittest discover -s tests/lmproc -p test_qa_no_flim.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

import pandas as pd
import yaml

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_complete as tc  # noqa: E402


def write_some(path):
    """A stand-in for a picture: a file of 0 bytes counts as missing."""
    with open(path, "wb") as fh:
        fh.write(b"x")


class TestQaWithoutFlim(unittest.TestCase):
    def test_runs_and_reports_zero_flim(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            sess = os.path.join(out, "2030_01_01_Ab_test")
            wd = os.path.join(out, "_pipeline")
            for d in ("tif", "png", "meta", "analysis"):
                os.makedirs(os.path.join(sess, d))
            os.makedirs(os.path.join(wd, "reports"))
            base = "img_01"
            tif = os.path.join(sess, "tif", base + ".ome.tif")
            png = os.path.join(sess, "png", base + "__merge_all.png")
            fig = os.path.join(sess, "analysis", base + "__ch00_intensity.png")
            for f in (tif, png, fig):
                write_some(f)
            for name in (os.path.join(sess, "meta", base + ".conversion.json"),
                         os.path.join(sess, "analysis", base + "__analysis.json")):
                with open(name, "w", encoding="utf8") as fh:
                    json.dump({"status": "ok"}, fh)
            pd.DataFrame([dict(action="convert", out_folder="2030_01_01_Ab_test", out_base=base, out_tif=tif,
                               out_png_dir=os.path.join(sess, "png"), file_class="raw")]
                         ).to_csv(os.path.join(wd, "catalog_series.csv"), index=False)
            pd.DataFrame([dict(series=base, kind="intensity", file=fig, scale_bar_um=10.0, notes="")]
                         ).to_csv(os.path.join(wd, "reports", "analysis_index.csv"), index=False)
            pd.DataFrame([dict(png=png, bar_um=10.0)]).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
            cfg = os.path.join(tmp, "pipeline.yaml")
            with open(cfg, "w", encoding="utf8") as fh:
                yaml.safe_dump({"work_dir": wd, "output_root": out}, fh)

            r = subprocess.run([sys.executable, "-m", "lmproc.tools.qa_full_run", "--config", cfg], cwd=REPO,
                               capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            with open(os.path.join(wd, "improc_manifest.json"), encoding="utf8") as fh:       # for `python -m improc verify`
                self.assertEqual([e["path"] for e in json.load(fh)["files"]],
                                 [f"reports/{f}" for f in ("flim_fit_summary.csv", "qa_scale_bars.csv", "qa_series_status.csv",
                                                           "qa_summary.json")])

            rep = os.path.join(wd, "reports")
            with open(os.path.join(rep, "qa_summary.json"), encoding="utf8") as fh:
                s = json.load(fh)
            self.assertEqual(s["series_to_convert"], 1)
            self.assertEqual(s["conversion_ok"], 1)
            self.assertEqual(s["analysis_ok"], 1)
            self.assertEqual(s["png_files"], 1)
            self.assertEqual(s["png_with_bar"], 1)
            for key in ("flim_acquisitions_analysed", "flim_acquisitions_fitted", "flim_fit_rows", "flim_poor",
                        "flim_selected_sub_bin"):
                self.assertEqual(s[key], 0, key)
            self.assertEqual(s["flim_acquisitions_not_fitted"], [])
            for key in ("flim_chi2_red_range", "flim_chi2_red_median_selected_reconvolution",
                        "flim_chi2_red_median_selected_tail"):
                self.assertIsNone(s[key], key)
            # the FLIM table exists, with its header and no rows
            fs = pd.read_csv(os.path.join(rep, "flim_fit_summary.csv"))
            self.assertEqual(len(fs), 0)
            self.assertIn("fit_type", fs.columns)
            self.assertTrue(os.path.exists(os.path.join(rep, "qa_scale_bars.csv")))
            self.assertTrue(os.path.exists(os.path.join(rep, "qa_series_status.csv")))


class TwoFolders(unittest.TestCase):
    """Two folders of one run, each with a converted and analysed series `img_01`."""
    base = "img_01"

    def make(self, tmp, columns=("out_folder",), fits=("s1",)):
        out = os.path.join(tmp, "out")
        wd = os.path.join(out, "_pipeline")
        os.makedirs(os.path.join(wd, "reports"))
        rows, index, skipped, bars = [], [], [], []
        for folder, src in (("s1", "a/x.lif"), ("s2", "b/y.lif")):
            for d in ("tif", "png", "meta", "analysis"):
                os.makedirs(os.path.join(out, folder, d))

            def p(sub, name, folder=folder):
                return os.path.join(out, folder, sub, self.base + name)
            for name in (p("meta", ".conversion.json"), p("analysis", "__analysis.json")):
                with open(name, "w", encoding="utf8") as fh:
                    json.dump({"status": "ok"}, fh)
            for name in (p("tif", ".ome.tif"), p("png", "__merge_all.png"), p("analysis", "__ch00_intensity.png")):
                write_some(name)
            with open(p("analysis", "__flim_summary.json"), "w", encoding="utf8") as fh:
                json.dump({"image_path": "FLIM " + folder, "raw_format": "raw"}, fh)
            rows.append(dict(action="convert", path=src, name="I", series=0, out_folder=folder, out_base=self.base,
                             out_tif=p("tif", ".ome.tif"), out_png_dir=os.path.join(out, folder, "png"), file_class="raw"))
            bars.append(dict(png=p("png", "__merge_all.png"), bar_um=10.0))
            index += [dict(series=self.base, kind="intensity", file=p("analysis", "__ch00_intensity.png"),
                           scale_bar_um=10.0, notes="", out_folder=folder),
                      dict(series=self.base, kind="summary", file=p("analysis", "__flim_summary.json"), scale_bar_um="",
                           notes="", out_folder=folder)]
            if folder in fits:
                pd.DataFrame([dict(channel=1, fit_type="tail", selected=True, resolution_flag="ok", detector="HyD",
                                   model="1exp", irf_model="", n_exp=1, satellite=False, n_photons=10, chi2_red=1.5,
                                   quality="good", headline_lifetime="tau", headline_lifetime_ns=2.0,
                                   headline_lifetime_ns_se=0.1, headline_lifetime_ns_se_sys=0.1, tau_amp_ns=2.0,
                                   tau_int_ns=2.0, aic=1.0, bic=1.0)]).to_csv(p("analysis", "__flim_fits.csv"), index=False)
                index.append(dict(series=self.base, kind="fits", file=p("analysis", "__flim_fits.csv"), scale_bar_um="",
                                  notes="", out_folder=folder))
            skipped.append(dict(series=self.base, kind="spectral", channel="", reason="no " + folder, out_folder=folder))
        pd.DataFrame([dict(r, catalog_version="1.4.1") for r in rows]).to_csv(os.path.join(wd, "catalog_series.csv"), index=False)
        pd.DataFrame(bars).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
        drop = [c for c in ("out_folder",) if c not in columns]                 # tables of 1.3.1 or before
        for name, t in (("analysis_index.csv", index), ("analysis_skipped.csv", skipped)):
            pd.DataFrame(t).drop(columns=drop).to_csv(os.path.join(wd, "reports", name), index=False)
        cfg = os.path.join(tmp, "pipeline.yaml")
        with open(cfg, "w", encoding="utf8") as fh:
            yaml.safe_dump({"work_dir": wd, "output_root": out}, fh)
        return cfg, os.path.join(wd, "reports")

    def qa(self, cfg, rep, *extra, code=0):
        r = subprocess.run([sys.executable, "-m", "lmproc.tools.qa_full_run", "--config", cfg, *extra], cwd=REPO,
                           capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
        self.said = r.stderr
        self.assertEqual(r.returncode, code, r.stderr[-1500:])
        self.assertNotIn("Traceback", r.stderr)
        with open(os.path.join(rep, "qa_summary.json"), encoding="utf8") as fh:
            text = fh.read()
        self.assertNotIn("NaN", text)
        return json.loads(text), pd.read_csv(os.path.join(rep, "qa_series_status.csv")).set_index("out_folder")


class TestChannelWithoutAModel(TwoFolders):
    def test_a_channel_without_a_valid_model_has_a_row(self):
        """A tail fit, or another channel, hid that no model of a channel was valid (known issue 596)."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)                       # channel 1 of s1 has a tail fit and no reconvolution
            with open(os.path.join(tmp, "out", "s1", "analysis", self.base + "__flim_summary.json"), "w", encoding="utf8") as fh:
                json.dump({"image_path": "FLIM s1", "channels": {"0": {"fit_selection": "no model passed"}, "1": {"own_fit_skipped": "no decay"}}}, fh)
            s, _ = self.qa(cfg, rep)
            t = pd.read_csv(os.path.join(rep, "flim_fit_summary.csv")).query("out_folder == 's1'")
            self.assertEqual(t[["fit_type", "channel"]].values.tolist(), [["tail", 1], ["none", 1]])
            self.assertEqual(t.not_fitted_reason.tolist()[1], "no model passed")
            self.assertEqual((s["flim_acquisitions_fitted"], len(s["flim_acquisitions_not_fitted"]), [x["channel"] for x in s["flim_channels_not_fitted"]]), (1, 1, [1]))


class TestSameNameInTwoFolders(TwoFolders):
    def test_the_series_of_the_other_folder_is_not_counted(self):
        for columns in (("out_folder",), ()):
            with self.subTest(columns=columns), tempfile.TemporaryDirectory() as tmp:
                cfg, rep = self.make(tmp, columns)
                s, st = self.qa(cfg, rep, "--match", "y[.]lif$")                              # s2, the one without a fit
                self.assertEqual((s["series_to_convert"], s["analysis_figures"], s["flim_acquisitions_analysed"],
                                  s["flim_acquisitions_fitted"], s["flim_fit_rows"]), (1, 1, 1, 0, 0))
                self.assertEqual([x["flim_image"] for x in s["flim_acquisitions_not_fitted"]], ["FLIM s2"])
                self.assertEqual(int(st.n_analysis_outputs["s2"]), 2)
                qa = pd.read_csv(os.path.join(rep, "qa_scale_bars.csv"))
                self.assertFalse([f for f in qa.file if "s1" in f.replace(os.sep, "/").split("/")])
                if columns:                                 # without the column the two cannot be told apart
                    self.assertEqual(st.skipped_items["s2"], "spectral:no s2")

    def test_the_whole_run_counts_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, st = self.qa(*self.make(tmp))
            self.assertEqual((s["flim_acquisitions_analysed"], s["flim_acquisitions_fitted"], s["analysis_figures"]),
                             (2, 1, 2))
            self.assertEqual(st.n_analysis_outputs.to_dict(), {"s1": 3, "s2": 2})
            self.assertEqual(st.skipped_items.to_dict(), {"s1": "spectral:no s1", "s2": "spectral:no s2"})

    def test_a_new_analysis_of_one_keeps_the_rows_of_the_other(self):
        """run_analyse with --match: the index rows of the series of the same name in the other folder were lost."""
        import argparse
        from unittest import mock

        from lmproc import analysis as an
        from lmproc import cli
        for columns in (("out_folder",), ()):               # without the column the path of the file tells the folder
            with self.subTest(columns=columns), tempfile.TemporaryDirectory() as tmp:
                cfg, rep = self.make(tmp, columns)
                series = pd.read_csv(os.path.join(os.path.dirname(rep), "catalog_series.csv"))
                new = dict(index=[dict(series=self.base, file="new.png", kind="intensity", channel=0, scale_bar_um=1.0,
                                       notes="")], skipped=[], spectral_missing=[], status="ok", errors=[])
                with open(cfg, encoding="utf8") as fh:
                    conf = yaml.safe_load(fh)
                with mock.patch.object(an, "analyse_series", return_value=new):
                    failed = cli.run_analyse(argparse.Namespace(force=True), conf, conf["work_dir"], series,
                                             series[series.out_folder == "s2"], {}, lambda line: None)
                self.assertEqual(failed, 0)
                idx = pd.read_csv(os.path.join(rep, "analysis_index.csv"))
                self.assertEqual(sorted(idx.out_folder), ["s1", "s1", "s1", "s2"])
                self.assertEqual(idx[idx.out_folder == "s2"].file.tolist(), ["new.png"])

    def test_new_pngs_of_one_keep_the_rows_of_the_other(self):
        """The same for the tables of render: qa_full_run then found no scale bar for the PNGs of the other folder."""
        import argparse
        from unittest import mock

        from lmproc import cli
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            with open(cfg, encoding="utf8") as fh:
                conf = yaml.safe_load(fh)
            wd = conf["work_dir"]
            bars = pd.read_csv(os.path.join(wd, "scale_bars.csv")).assign(out_folder=["s1", "s2"], base=self.base)
            bars.to_csv(os.path.join(wd, "scale_bars.csv"), index=False)

            def render(row, cfg, versions, bars=None, bars_missing=None, display=None, made=None, other_channels=None):
                bars.append(dict(out_folder=row["out_folder"], base=row["out_base"], png="new.png", bar_um=5.0))
                return [], [dict(base=row["out_base"], variant="merge_x", reason="no x")]
            args = argparse.Namespace(force=False, match="y[.]lif$", match_base=None, limit=0, jobs=None)
            for _ in range(2):                                                      # twice: no row is doubled
                with mock.patch("lmproc.render.render_series", render), \
                        mock.patch("lmproc.render.EarlierPngs.set_aside", return_value=(0, [])):
                    failed = cli.run_steps(args, conf, wd, ["render"], {}, lambda *line: None)
                self.assertEqual(failed["render"], 0)
                got = pd.read_csv(os.path.join(wd, "scale_bars.csv"))
                self.assertEqual(got.out_folder.tolist(), ["s1", "s2"])
                self.assertEqual(got.png[1], "new.png")
                self.assertEqual(pd.read_csv(os.path.join(wd, "png_skipped.csv")).out_folder.tolist(), ["s2"])


class TestWhatIsNotThere(TwoFolders):
    """A file that is gone, a record that was cut short, a table without the row of a figure: the series was "ok" and its
    fits were left out of flim_fit_summary.csv, or the command ended in a traceback."""

    def listed(self, tmp, names=("__ch00_intensity.png", "__flim_summary.json", "__flim_fits.csv")):
        """s1 with a record that lists its files, as `analyse` writes it, and the PDF of its figure."""
        d = os.path.join(tmp, "out", "s1", "analysis")
        write_some(os.path.join(d, self.base + "__ch00_intensity.pdf"))
        with open(os.path.join(d, self.base + "__analysis.json"), "w", encoding="utf8") as fh:
            json.dump({"status": "ok", "outputs": [os.path.join(d, self.base + n) for n in names]}, fh)
        return d

    def test_a_file_that_is_gone(self):
        for name in ("__flim_fits.csv", "__ch00_intensity.pdf"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                cfg, rep = self.make(tmp)
                d = self.listed(tmp)
                self.assertEqual(self.qa(cfg, rep)[0]["analysis_ok"], 2)
                os.remove(os.path.join(d, self.base + name))
                s, st = self.qa(cfg, rep, code=1)
                self.assertEqual((s["analysis_ok"], st.analysis["s1"], st.analysis["s2"]), (1, "ANALYSIS_FILES_MISSING", "ok"))
                self.assertIn(self.base + name, st.reason["s1"])

    def test_a_file_beside_a_figure(self):
        """Known issue 333: the table and the side file of a figure were in no list, so the series was "ok" without them. An analysis of an
        earlier version has no such list: it stays "ok", and one line says what was not checked."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            d = self.listed(tmp)
            s = self.qa(cfg, rep)[0]
            self.assertEqual(s["analysis_of_an_earlier_version_without_file_list"], ["s1/img_01", "s2/img_01"])
            self.assertIn("the analyses of 2 image(s) were made by a version before 1.5.0", self.said)
            record, beside = os.path.join(d, self.base + "__analysis.json"), [self.base + "__ch00_intensity" + e for e in (".csv", ".json")]
            with open(record, encoding="utf8") as fh:
                rec = dict(json.load(fh), files_beside=beside)
            with open(record, "w", encoding="utf8") as fh:
                json.dump(rec, fh)
            for f in beside:
                write_some(os.path.join(d, f))
            self.assertEqual(self.qa(cfg, rep)[0]["analysis_of_an_earlier_version_without_file_list"], ["s2/img_01"])
            for f, lose in zip(beside, (os.remove, lambda p: open(p, "wb").close())):              # gone; empty
                lose(os.path.join(d, f))
                s, st = self.qa(cfg, rep, code=1)
                self.assertEqual((s["analysis_ok"], st.analysis["s1"]), (1, "ANALYSIS_FILES_MISSING"))
                self.assertIn(f, st.reason["s1"])
                write_some(os.path.join(d, f))

    def test_a_file_of_convert_a_combined_pdf_and_a_source_file(self):
        """Known issue 333: nothing was said of any of them. A source file that was moved away is no fault of the outputs: a line, and exit code 0."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            wd, out, src = os.path.dirname(rep), os.path.join(tmp, "out"), os.path.join(tmp, "a.czi")
            whole = tc.czi(2)
            with open(src, "wb") as fh:
                fh.write(whole)
            cat = os.path.join(wd, "catalog_series.csv")
            t = pd.read_csv(cat)
            t.loc[t.out_folder == "s1", "path"] = src
            t.to_csv(cat, index=False)

            def sha(path):
                with open(path, "rb") as fh:
                    return hashlib.sha256(fh.read()).hexdigest()
            meta = os.path.join(out, "s1", "meta", self.base)
            with open(meta + ".conversion.json", "w", encoding="utf8") as fh:
                json.dump({"status": "ok", "source": src, "source_used_files_sha256": {src: sha(src)},
                           "output_sha256": sha(os.path.join(out, "s1", "tif", self.base + ".ome.tif"))}, fh)
            os.makedirs(os.path.join(out, "s1", "analysis_ALL"))
            pdf = os.path.join(out, "s1", "analysis_ALL", self.base + "__analysis_ALL.pdf")
            pd.DataFrame([dict(item=self.base, out_folder="s1", status="ok", combined_pdf=pdf),
                          dict(item=self.base, out_folder="s2", status="not-verified", combined_pdf="")]
                         ).to_csv(os.path.join(rep, "qa_combined_pdfs.csv"), index=False)
            files = {meta + ".original_metadata.json": (1, "saved_metadata_missing", "no <base>.original_metadata.json"),
                     meta + ".proj.npz": (0, "projection_missing", "so run convert, which makes it again"),
                     pdf: (1, "combined_pdf_missing", "combined PDF(s) that --combine made are not there")}
            for f in files:
                write_some(f)
            s = self.qa(cfg, rep)[0]
            self.assertEqual([s[k] for _, k, _ in files.values()] + [s["source_files_not_there"]], [[]] * 4)
            for f, (code, key, words) in files.items():
                for lose in (os.remove, lambda p: open(p, "wb").close()):
                    with self.subTest(key):
                        lose(f)
                        s = self.qa(cfg, rep, code=code)[0]
                        self.assertEqual(len(s[key]), 1)
                        self.assertIn(words, self.said)
                        write_some(f)
            os.remove(src)
            s = self.qa(cfg, rep)[0]
            self.assertEqual(s["source_files_not_there"], [src])
            self.assertIn("note: 1 source file(s) are not where they were converted from", self.said)
            with open(src, "wb") as fh:
                fh.write(whole[:-40])
            s = self.qa(cfg, rep, code=1)[0]
            self.assertEqual((s["source_file_incomplete_now"], s["conversion_ok"]), (["s1/img_01"], 2))
            self.assertIn("the file is incomplete now", self.said)

    def test_a_picture_that_is_gone_and_a_size_that_nothing_confirmed(self):
        """The tool counted the PNGs on the disk and never asked which should be there, and it said nothing of a scale bar whose size was
        compared with nothing (since 1.4.1)."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            wd = os.path.dirname(rep)
            bars = pd.read_csv(os.path.join(wd, "scale_bars.csv"))
            bars.assign(out_folder=["s1", "s2"], base=self.base).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
            for folder in ("s1", "s2"):
                with open(os.path.join(tmp, "out", folder, "meta", self.base + ".conversion.json"), "w", encoding="utf8") as fh:
                    json.dump({"status": "ok", "physical_size_written": {"x": {"um": 0.5, "source": "bioformats"}}}, fh)
            s = self.qa(cfg, rep)[0]
            self.assertEqual((s["png_listed_and_not_there"], s["converted_series_without_png"]), ([], []))
            self.assertEqual(s["pixel_size_x_check"], {"NOT COMPARED": 2})
            self.assertEqual([x["image"] for x in s["pixel_size_x_not_confirmed"]], ["s1/img_01", "s2/img_01"])
            self.assertIn("2 image(s) not confirmed by a second reading", self.said)
            os.remove(bars.png[1])
            s = self.qa(cfg, rep, code=1)[0]
            self.assertEqual((s["png_listed_and_not_there"], s["converted_series_without_png"]), ([bars.png[1]], ["s2/img_01"]))
            self.assertIn("1 PNG(s) that `render` listed are not there", self.said)

    def test_a_figure_without_a_row_in_the_table(self):
        """`analyse` was stopped before it wrote the table."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            self.listed(tmp)
            f = os.path.join(rep, "analysis_index.csv")
            t = pd.read_csv(f)
            t[~((t.kind == "fits") & (t.out_folder == "s1"))].to_csv(f, index=False)
            s, st = self.qa(cfg, rep, code=1)
            self.assertEqual((s["analysis_ok"], st.analysis["s1"]), (1, "ANALYSIS_NOT_IN_INDEX"))
            self.assertIn(self.base + "__flim_fits.csv", st.reason["s1"])

    def test_a_record_that_was_cut_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            f = os.path.join(self.listed(tmp), self.base + "__analysis.json")
            with open(f, encoding="utf8") as fh:
                text = fh.read()
            with open(f, "w", encoding="utf8") as fh:
                fh.write(text[:40])
            s, st = self.qa(cfg, rep, code=1)
            self.assertEqual((s["analysis_ok"], st.analysis["s1"], st.analysis["s2"]), (1, "UNREADABLE", "ok"))

    def test_an_archive_that_was_moved(self):
        """catalog_series.csv has the present folders, analysis_index.csv still those before the move."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp, ())
            self.listed(tmp)
            f = os.path.join(rep, "analysis_index.csv")
            t = pd.read_csv(f)
            t["file"] = [x.replace(tmp, os.path.join(tmp, "earlier")) for x in t.file]
            t.to_csv(f, index=False)
            s, st = self.qa(cfg, rep)
            self.assertEqual((s["flim_acquisitions_analysed"], s["flim_fit_rows"]), (2, 1))
            fs = pd.read_csv(os.path.join(rep, "flim_fit_summary.csv"))
            self.assertTrue(os.path.isfile(fs[fs.fit_type != "none"].fits_csv.iloc[0]))


class TestNoOwnFit(TwoFolders):
    def test_no_acquisition_has_a_decay_to_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp, fits=())
            s, _ = self.qa(cfg, rep)                                    # AttributeError until 1.3.1
            self.assertEqual((s["flim_acquisitions_analysed"], s["flim_acquisitions_fitted"], s["flim_poor"],
                              s["flim_chi2_red_range"], s["flim_chi2_red_median_selected_tail"]), (2, 0, 0, None, None))
            fs = pd.read_csv(os.path.join(rep, "flim_fit_summary.csv"))
            self.assertEqual(fs.quality.tolist(), ["NOT FITTED", "NOT FITTED"])
            self.assertTrue(fs.not_fitted_reason.str.contains("LAS X stored no whole-image decay histogram").all())
            self.assertEqual(fs.columns[-1], "out_folder")              # docs/UPGRADING.md, entry 46

    def test_the_reason_is_that_of_the_analysis(self):
        """With `fit.source: ptu` the table said that LAS X stored no histogram, although it had."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp, fits=())
            f = os.path.join(tmp, "out", "s1", "analysis", self.base + "__flim_summary.json")
            with open(f, "w", encoding="utf8") as fh:
                json.dump({"image_path": "FLIM s1", "raw_format": "raw", "channels": {
                    "0": {"own_fit_skipped": "requires a PTU export"}, "1": {"own_fit_skipped": "requires a PTU export"},
                    "2": {}, "3": {"skipped": "channel type is not FLIM"}}}, fh)
            self.qa(cfg, rep)
            fs = pd.read_csv(os.path.join(rep, "flim_fit_summary.csv")).set_index("flim_image").not_fitted_reason
            self.assertEqual(fs["FLIM s1"], "requires a PTU export; channel type is not FLIM")
            self.assertIn("LAS X stored no whole-image decay histogram", fs["FLIM s2"])

    def test_a_decay_without_a_valid_model_was_there(self):
        """Known issue 445: the table said that LAS X stored no histogram, although it was fitted."""
        why = "no model is valid: the lowest AIC, 1-exp, refused because a lifetime is at its bound"
        self.assertEqual(__import__("lmproc.tools.qa_full_run", fromlist=["x"]).not_fitted_reason({"channels": {"0": {"fit_selection": why, "fit": {}}, "1": {"skipped": "not FLIM"}}}),
                         why + "; not FLIM")


class TestOtherRows(TwoFolders):
    def test_a_catalogue_with_series_that_are_not_converted(self):
        """A held or skipped series has no output paths (empty cells): a traceback in the version before."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg, rep = self.make(tmp)
            f = os.path.join(os.path.dirname(rep), "catalog_series.csv")
            t = pd.read_csv(f)
            more = [dict(action=a, path="c/z.lif", name="J", series=k, file_class="raw", out_base=b)
                    for k, (a, b) in enumerate((("hold:NODATE", None), ("skip:duplicate-series", self.base)))]
            pd.concat([t, pd.DataFrame(more)], ignore_index=True).to_csv(f, index=False)
            s, _ = self.qa(cfg, rep)
            self.assertEqual((s["series_to_convert"], s["analysis_ok"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
