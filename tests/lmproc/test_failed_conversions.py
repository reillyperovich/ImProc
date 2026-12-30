# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Regression tests for five defects found by a run of lmproc on real LAS X tile scans. Each test fails on
the code before the correction. Synthetic values only.

  1. convert   an EMPTY channel name ("") read back from a correct OME-TIFF must not fail verification
               (it means "no name", like None), while a real name that differs must still fail;
  2. cli       config_dir is created before any step runs (catalog writes sessions.csv into it last);
  3. render    a series whose conversion failed verification gets NO PNG, and one png_skipped.csv row;
  4. analyse   the skip reason of such a series names the recorded status, not "not converted";
  5. qa        python -m lmproc.tools.qa_full_run ends with exit code 1 when a series is not ok.
Also: a conversion record counts for a catalogue row only when it names the row's source file, compared by
the path relative to the source root (an archive that was moved is not converted again).

Tests 2-5 need no Java. Test 1 converts a synthetic image with Bio-Formats and SKIPS cleanly without it.

    python -m unittest discover -s tests/lmproc -p test_failed_conversions.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import channels as ch  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import render as rd  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")
RENDER_CFG = {"max_png_px": 8192, "fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5],
              "merges": {"merge_all": {"colours": ["*", "TL"]}}, "single_channels": True}


def series_row(root, base="img_01", folder="2030_01_01_Ab_test"):
    """Catalogue row of one series whose outputs live under root/<folder>/{tif,png,meta,analysis}."""
    sess = os.path.join(root, folder)
    for d in ("tif", "meta"):
        os.makedirs(os.path.join(sess, d), exist_ok=True)
    return dict(series=0, out_base=base, out_folder=folder, path="source.lif", name="img",
                out_tif=os.path.join(sess, "tif", base + ".ome.tif"),
                out_png_dir=os.path.join(sess, "png"), enrich=float("nan"), construct="", catalog_version="1.4.1")


def write_record(row, status):
    """meta/<base>.conversion.json with the given status (text that is not JSON when status is None)."""
    p = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"] + ".conversion.json")
    with open(p, "w", encoding="utf8") as fh:
        fh.write("not json" if status is None else json.dumps({"status": status}))
    return p


def java_missing() -> str:
    """Reason when tifffile / JPype / Java / Bio-Formats are unavailable ('' when all are present)."""
    try:
        import jpype  # noqa: F401
        import tifffile  # noqa: F401
        from lmproc.bf import find_bioformats_jar, find_jvm
        find_bioformats_jar()
        jvm = find_jvm()
        return "" if jvm and os.path.exists(jvm) else "no JVM found"
    except Exception as e:  # noqa: BLE001 - any failure to locate Java = skip
        return f"Bio-Formats/JVM unavailable: {e}"


class TestEmptyChannelName(unittest.TestCase):
    """1. A channel whose OME name is the empty string (every tile of a LAS X tile scan after the first)."""

    def test_no_name_is_one_value_and_real_names_are_untouched(self):
        from lmproc.convert import _no_name
        for missing in (None, "", "   ", "None"):
            self.assertIsNone(_no_name(missing), repr(missing))
        for real in ("GFP SD", " GFP SD", "none", "0"):
            self.assertEqual(_no_name(real), real)

    def test_empty_name_converts_verified_and_a_wrong_name_still_fails(self):
        why = java_missing()
        if why:
            self.skipTest(why)
        import tifffile
        from lmproc.bf import Source, start_jvm
        from lmproc.convert import convert_series, verify_with_bioformats
        start_jvm("512m")
        tmp = tempfile.mkdtemp(prefix="lmproc_test_")           # rule: nothing is deleted
        data = np.random.default_rng(1).integers(0, 255, size=(2, 32, 40), dtype=np.uint8)     # C Y X
        src_path = os.path.join(tmp, "empty_name_source.ome.tif")
        tifffile.imwrite(src_path, data, metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5,
                                                   "Channel": {"Name": ["", "GFP SD"]}})
        cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512,
                        "tile_above": 2048, "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}
        with Source(src_path) as src:
            info = src.series_info(0)
            self.assertEqual(info["ome_channel_names"], ["", "GFP SD"])      # the condition under test
            row = series_row(os.path.join(tmp, "out"), base="empty_name")
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=src_path)
            rep = convert_series(src, row, cfg, {}, {"lmproc": "test"})
        ver = rep["verification"]
        self.assertEqual(ver["bioformats_readback"]["checks"]["planes_identical"], [2, 2])
        self.assertEqual(rep["status"], "ok", json.dumps(ver, indent=1)[:2000])
        self.assertTrue(rep["output"].endswith("empty_name.ome.tif"))
        # the name check is not vacuous: same file, same plane hashes, one real name wrong -> not passed
        hashes, rows = rep["plane_sha256"], info["size_y"]
        self.assertTrue(verify_with_bioformats(rep["output"], info, hashes, rows, [None, "GFP SD"])["passed"])
        self.assertFalse(verify_with_bioformats(rep["output"], info, hashes, rows, ["", "RFP SD"])["passed"])
        self.assertFalse(verify_with_bioformats(rep["output"], info, hashes, rows, ["GFP SD", "GFP SD"])["passed"])


class TestConfigDirCreated(unittest.TestCase):
    """2. catalog writes sessions.csv into config_dir after probing every file: the folder must exist by then."""

    def test_missing_config_dir_is_created_before_the_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(TEMPLATE, encoding="utf8") as fh:
                c = yaml.safe_load(fh)
            cdir = os.path.join(tmp, "not", "yet", "there")
            c.update(sources=[os.path.join(tmp, "src")], output_root=os.path.join(tmp, "out"),
                     work_dir=os.path.join(tmp, "out", "_pipeline"), config_dir=cdir, timezone="Etc/GMT+8")
            cfg_path = os.path.join(tmp, "pipeline.yaml")
            with open(cfg_path, "w", encoding="utf8") as fh:
                yaml.safe_dump(c, fh)
            seen = {}

            def steps(*args, **kw):                 # stands in for the pipeline steps
                seen["config_dir_exists"] = os.path.isdir(cdir)
                return {}
            with mock.patch("lmproc.bf.start_jvm"), \
                    mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
                    mock.patch.object(cli, "run_steps", side_effect=steps), \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["--config", cfg_path, "--steps", "catalog"])
            self.assertEqual(code, 0)
            self.assertEqual(seen, {"config_dir_exists": True})


def ome_tiff_there(row):
    """An empty OME-TIFF: `render` asks whether it is there, and reads the projection only."""
    os.makedirs(os.path.dirname(row["out_tif"]), exist_ok=True)
    open(row["out_tif"], "ab").close()


class TestRenderRefusesFailedConversion(unittest.TestCase):
    """3. No PNG from a conversion that failed verification (its projection sidecar exists all the same)."""

    def test_status_is_read_from_the_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = series_row(tmp)
            self.assertIsNone(rd.conversion_status(row))                       # no record
            write_record(row, "ok")
            self.assertEqual(rd.conversion_status(row), "OUTPUT_MISSING")
            ome_tiff_there(row)
            for status, want in (("ok", "ok"), ("FAILED_VERIFICATION", "FAILED_VERIFICATION"), (None, "UNREADABLE")):
                write_record(row, status)
                self.assertEqual(rd.conversion_status(row), want)

    def test_failed_conversion_is_not_rendered(self):
        with tempfile.TemporaryDirectory() as tmp:
            for status in ("FAILED_VERIFICATION", None):
                row = series_row(tmp, base=f"img_{status}")
                write_record(row, status)
                meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
                chans = [dict(index=0, name="", role="UNKNOWN", colour="grey")]
                np.savez_compressed(os.path.join(meta, row["out_base"] + ".proj.npz"),      # as convert leaves it
                                    t0=np.ones((1, 64, 64), np.float32), bin=np.int32(1),
                                    meta=np.bytes_(json.dumps(dict(channels=chans, bin=1, size_t=1, size_z=1,
                                                                   physical_size_x_um=0.5, physical_size_y_um=0.5))))
                bars, miss = [], []
                pngs, skipped = rd.render_series(row, {"render": dict(RENDER_CFG, scale_bar={})}, {"lmproc": "t"},
                                                 bars=bars, bars_missing=miss)
                self.assertEqual((pngs, bars, miss), ([], [], []))
                self.assertEqual(len(skipped), 1)
                self.assertEqual(skipped[0]["variant"], rd.NOT_VERIFIED_VARIANT)
                self.assertIn("conversion not verified (status %s)" % (status or "UNREADABLE"), skipped[0]["reason"])
                self.assertFalse(os.path.exists(row["out_png_dir"]))            # nothing written at all

    def test_verified_conversion_is_rendered(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = series_row(tmp)
            ome_tiff_there(row)
            write_record(row, "ok")
            meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
            chans = [dict(index=0, name="GFP SD", role="FL", colour="green")]
            np.savez_compressed(os.path.join(meta, row["out_base"] + ".proj.npz"),
                                t0=np.random.default_rng(2).random((1, 300, 400)).astype(np.float32), bin=np.int32(1),
                                meta=np.bytes_(json.dumps(dict(channels=chans, bin=1, size_t=1, size_z=1,
                                                               physical_size_x_um=0.5, physical_size_y_um=0.5))))
            pngs, skipped = rd.render_series(row, {"render": dict(RENDER_CFG, scale_bar={})}, {"lmproc": "t"})
            self.assertGreaterEqual(len({x["png"] for x in pngs}), 1)
            self.assertTrue(all(os.path.exists(x["png"]) for x in pngs))
            self.assertFalse([x for x in skipped if x["variant"] == rd.NOT_VERIFIED_VARIANT])


class TestAnalyseSkipReason(unittest.TestCase):
    """4. analysis_skipped.csv says why: no record / status of the record / record ok but file missing."""

    def test_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = os.path.join(tmp, "_pipeline")
            rows = [series_row(tmp, base=b) for b in ("no_record", "failed", "ok_no_file")]
            write_record(rows[1], "FAILED_VERIFICATION")
            # as convert leaves a failed series: the OME-TIFF is in tif/_failed/, so out_tif itself does not exist
            os.makedirs(os.path.join(os.path.dirname(rows[1]["out_tif"]), "_failed"))
            open(os.path.join(os.path.dirname(rows[1]["out_tif"]), "_failed", "failed.ome.tif"), "wb").close()
            write_record(rows[2], "ok")
            todo = pd.DataFrame(rows)
            n_fail = cli.run_analyse(argparse.Namespace(force=False), {}, wd, todo, todo, {"lmproc": "t"},
                                     log=lambda *x: None)
            self.assertEqual(n_fail, 0)
            got = pd.read_csv(os.path.join(wd, "reports", "analysis_skipped.csv")).set_index("series").reason.to_dict()
            self.assertEqual(got, {"no_record": "not converted (no conversion.json)",
                                   "failed": "conversion not verified (status FAILED_VERIFICATION)",
                                   "ok_no_file": "conversion recorded as ok but the OME-TIFF is missing"})


class TestQaExitCode(unittest.TestCase):
    """5. The check of a finished run uses the exit codes of the run: 0 = every series ok, 1 = not."""

    def run_qa(self, tmp, conversion, analysis, with_tif=True):
        out = os.path.join(tmp, "out")
        row = series_row(out)
        sess, base = os.path.join(out, row["out_folder"]), row["out_base"]
        wd = os.path.join(out, "_pipeline")
        for d in (os.path.join(sess, "png"), os.path.join(sess, "analysis"), os.path.join(wd, "reports")):
            os.makedirs(d, exist_ok=True)
        fig = os.path.join(sess, "analysis", base + "__ch00_intensity.png")
        open(fig, "wb").close()
        write_record(row, conversion)
        os.makedirs(os.path.dirname(row["out_tif"]), exist_ok=True)
        if with_tif:
            open(row["out_tif"], "wb").close()
        if analysis:
            with open(os.path.join(sess, "analysis", base + "__analysis.json"), "w", encoding="utf8") as fh:
                json.dump({"status": analysis}, fh)
        pd.DataFrame([dict(action="convert", out_folder=row["out_folder"], out_base=base, out_tif=row["out_tif"],
                           out_png_dir=row["out_png_dir"], file_class="raw")]
                     ).to_csv(os.path.join(wd, "catalog_series.csv"), index=False)
        pd.DataFrame([dict(series=base, kind="intensity", file=fig, scale_bar_um=10.0, notes="")]
                     ).to_csv(os.path.join(wd, "reports", "analysis_index.csv"), index=False)
        pd.DataFrame([dict(png=os.path.join(sess, "png", "none.png"), bar_um=10.0)]
                     ).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
        cfg = os.path.join(tmp, "pipeline.yaml")
        with open(cfg, "w", encoding="utf8") as fh:
            yaml.safe_dump({"work_dir": wd, "output_root": out}, fh)
        r = subprocess.run([sys.executable, "-m", "lmproc.tools.qa_full_run", "--config", cfg], cwd=REPO,
                           capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
        status = pd.read_csv(os.path.join(wd, "reports", "qa_series_status.csv"))
        return r, status

    def test_all_ok_is_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, status = self.run_qa(tmp, "ok", "ok")
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            self.assertEqual(status.conversion.tolist(), ["ok"])

    def test_failed_conversion_is_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, status = self.run_qa(tmp, "FAILED_VERIFICATION", None)
            self.assertEqual(r.returncode, 1, r.stderr[-800:])
            self.assertIn("1 of 1 series NOT ok", r.stderr)
            self.assertEqual(status.reason.tolist(), ["conversion=FAILED_VERIFICATION; analysis=NOT_ANALYSED"])

    def test_a_missing_ome_tiff_is_1(self):
        """The record says ok and the file is gone: the words and the exit code of the step report."""
        with tempfile.TemporaryDirectory() as tmp:
            r, status = self.run_qa(tmp, "ok", "ok", with_tif=False)
            self.assertEqual((r.returncode, status.conversion.tolist()), (1, ["OUTPUT_MISSING"]), r.stderr[-800:])

    def test_missing_analysis_is_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, _ = self.run_qa(tmp, "ok", None)
            self.assertEqual(r.returncode, 1, r.stderr[-800:])


class TestQaScope(unittest.TestCase):
    """qa_full_run checks the series of a run limited with --match, --match-base or --limit when it is given the same
    options; without them every series to convert counts, and those never run are named as not run. Three series:
    two of source a/x.vsi converted and analysed (one with an all-digit base name, read as text), one of b/y.vsi
    never run (no conversion record)."""

    def make_run(self, tmp):
        out = os.path.join(tmp, "out")
        wd = os.path.join(out, "_pipeline")
        os.makedirs(os.path.join(wd, "reports"), exist_ok=True)
        rows, index = [], []
        for base, path, done in (("20301201", "a/x.vsi", True), ("x_2", "a/x.vsi", True), ("y_1", "b/y.vsi", False)):
            row = dict(series_row(out, base=base), path=path, action="convert", file_class="raw")
            sess = os.path.join(out, row["out_folder"])
            for d in ("png", "analysis"):
                os.makedirs(os.path.join(sess, d), exist_ok=True)
            if done:
                write_record(row, "ok")
                os.makedirs(os.path.dirname(row["out_tif"]), exist_ok=True)
                open(row["out_tif"], "wb").close()
                with open(os.path.join(sess, "analysis", base + "__analysis.json"), "w", encoding="utf8") as fh:
                    json.dump({"status": "ok"}, fh)
                fig = os.path.join(sess, "analysis", base + "__ch00_intensity.png")
                open(fig, "wb").close()
                index.append(dict(series=base, kind="intensity", file=fig, scale_bar_um=10.0, notes=""))
            rows.append(row)
        pd.DataFrame(rows).to_csv(os.path.join(wd, "catalog_series.csv"), index=False)
        pd.DataFrame(index).to_csv(os.path.join(wd, "reports", "analysis_index.csv"), index=False)
        pd.DataFrame(columns=["png", "bar_um"]).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
        cfg = os.path.join(tmp, "pipeline.yaml")
        with open(cfg, "w", encoding="utf8") as fh:
            yaml.safe_dump({"work_dir": wd, "output_root": out}, fh)
        return cfg, wd

    def qa(self, cfg, wd, *extra):
        r = subprocess.run([sys.executable, "-W", "always", "-m", "lmproc.tools.qa_full_run", "--config", cfg,
                            *extra], cwd=REPO, capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
        rep = os.path.join(wd, "reports")
        summary = status = None
        if os.path.exists(os.path.join(rep, "qa_summary.json")):
            with open(os.path.join(rep, "qa_summary.json"), encoding="utf8") as fh:
                summary = json.load(fh)
            status = pd.read_csv(os.path.join(rep, "qa_series_status.csv"), dtype={"series": str})
        return r, summary, status

    def test_without_scope_the_series_not_run_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, wd = self.make_run(tmp)
            r, s, status = self.qa(cfg, wd)
            self.assertEqual(r.returncode, 1, r.stderr[-800:])
            self.assertIn("1 of 3 series NOT ok (conversion or analysis) among the catalogue's series to convert, "
                          "1 of them not run (no conversion record)", r.stderr)
            self.assertIn("give qa_full_run the same options", r.stderr)
            self.assertEqual((s["series_in_catalogue_to_convert"], s["series_to_convert"], s["conversion_ok"],
                              s["conversion_not_run"]), (3, 3, 2, 1))
            self.assertEqual(s["scope"], {"match": None, "match_base": None, "limit": None})
            self.assertEqual(status.set_index("series").conversion.to_dict(),
                             {"20301201": "ok", "x_2": "ok", "y_1": "NOT_CONVERTED"})

    def test_the_run_s_match_checks_only_its_series(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, wd = self.make_run(tmp)
            # a group in the expression: no pandas UserWarning ("has match groups")
            r, s, status = self.qa(cfg, wd, "--match", r"(a|c)/x\.vsi$")
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            self.assertNotIn("UserWarning", r.stderr)
            self.assertEqual(status.series.tolist(), ["20301201", "x_2"])
            self.assertEqual((s["series_in_catalogue_to_convert"], s["series_to_convert"], s["conversion_ok"],
                              s["conversion_not_run"], s["analysis_ok"], s["analysis_figures"]), (3, 2, 2, 0, 2, 2))
            self.assertEqual(s["scope"], {"match": r"(a|c)/x\.vsi$", "match_base": None, "limit": None})

    def test_match_base_and_limit_as_in_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, wd = self.make_run(tmp)
            r, s, status = self.qa(cfg, wd, "--match-base", r"^(\d+|x_\d)$")
            self.assertEqual((r.returncode, status.series.tolist()), (0, ["20301201", "x_2"]), r.stderr[-800:])
            r, s, status = self.qa(cfg, wd, "--limit", "2")          # the first two of the catalogue
            self.assertEqual((r.returncode, status.series.tolist()), (0, ["20301201", "x_2"]), r.stderr[-800:])
            self.assertEqual(s["scope"]["limit"], 2)
            r, s, status = self.qa(cfg, wd, "--match", "y", "--limit", "5")
            self.assertEqual(r.returncode, 1, r.stderr[-800:])
            self.assertIn("1 of 1 series NOT ok (conversion or analysis) among the series selected by "
                          "--match/--match-base/--limit, 1 of them not run", r.stderr)
            self.assertNotIn("give qa_full_run the same options", r.stderr)

    def test_a_scope_without_series_checks_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, wd = self.make_run(tmp)
            r, s, status = self.qa(cfg, wd, "--match", "nothing_matches")
            self.assertEqual(r.returncode, 1, r.stderr[-800:])
            self.assertIn("NOT VERIFIED: --match/--match-base/--limit selected none of the 3 series to convert",
                          r.stderr)
            self.assertEqual((s["series_to_convert"], len(status)), (0, 0))

    def test_wrong_selection_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, wd = self.make_run(tmp)
            for extra in (["--match", "("], ["--match-base", "[a-"], ["--limit", "-1"]):
                r, _, _ = self.qa(cfg, wd, *extra)
                self.assertEqual(r.returncode, 2, (extra, r.stderr[-800:]))
                self.assertFalse(os.path.exists(os.path.join(wd, "reports", "qa_summary.json")), extra)


class TestAlreadyDoneAfterMove(unittest.TestCase):
    """A conversion record is the record of a catalogue row when it names the row's source file. The file is
    compared by its path relative to the source root, so moving the archive does not convert everything again."""

    def record(self, row, source, series=0):
        meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
        with open(row["out_tif"], "wb") as fh:
            fh.write(b"0123456789")
        with open(os.path.join(meta, row["out_base"] + ".conversion.json"), "w", encoding="utf8") as fh:
            json.dump({"status": "ok", "output_bytes": 10, "source": source, "source_series": series,
                       "output_sha256": hashlib.sha256(b"0123456789").hexdigest()}, fh)

    def test_same_relative_path_under_another_root_is_done(self):
        from lmproc.convert import already_done
        with tempfile.TemporaryDirectory() as tmp:
            row = series_row(tmp)
            rel = os.path.join("s1", "a.vsi")
            self.record(row, os.path.join(tmp, "old_root", rel))
            moved = dict(row, path=os.path.join(tmp, "new_root", rel), rel=rel)
            self.assertTrue(already_done(moved))                                           # archive moved
            self.assertFalse(already_done(dict(moved, rel=os.path.join("s1", "b.vsi"))))   # another file
            self.assertFalse(already_done(dict(moved, rel=os.path.join("1", "a.vsi"))))    # not a whole folder name
            self.assertFalse(already_done(dict(moved, series=1)))                          # another series
            self.assertFalse(already_done(dict(row, path=os.path.join(tmp, "new_root", rel))))   # no rel: full path


class TestToolsRefuseTheRepository(unittest.TestCase):
    """The two run-level tools write nothing inside the code repository (exit code 2), like the pipeline."""

    def test_qa_full_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "pipeline.yaml")
            with open(cfg, "w", encoding="utf8") as fh:
                yaml.safe_dump({"work_dir": os.path.join(REPO, "tests", "_never_written")}, fh)
            r = subprocess.run([sys.executable, "-m", "lmproc.tools.qa_full_run", "--config", cfg], cwd=REPO,
                               capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
            self.assertEqual(r.returncode, 2, r.stderr[-800:])
            self.assertIn("inside the code repository", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(REPO, "tests", "_never_written")))

    def test_crosscheck_lif(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat = os.path.join(tmp, "catalog_series.csv")
            pd.DataFrame([dict(ext=".lif", action="convert", path="x.lif", series=0)]).to_csv(cat, index=False)
            out = os.path.join(REPO, "tests", "_never_written.csv")
            r = subprocess.run([sys.executable, "-m", "lmproc.tools.crosscheck_lif", "--catalog", cat, "--out", out],
                               cwd=REPO, capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
            self.assertEqual(r.returncode, 2, r.stderr[-800:])
            self.assertIn("inside the code repository", r.stderr)
            self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
