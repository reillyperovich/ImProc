# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Regression tests: failures and unverified results of the lmproc pipeline and its two tools must never be
reported as success (exit code 0 or status 'ok'). Each test fails on the code before its correction.

  A1   catalog   output names unique case-insensitively; already_done() only for the series' own record
  A2   analyse   a spectral or FLIM track that raised: status not 'ok', counted, logged FAILED, retried
  A3   crosscheck_lif  exit 1 on MISMATCH / no match / ERROR / nothing to check; one bad file does not stop it
  B3   convert   a failed --force re-conversion leaves no older file under the good name
  B4   render    a missing file of a series recorded as converted is a failure
  B5   combine   failures reach the exit code; unverified series are not combined; page count before replace
  B6   catalog   unreadable vendor files and source folders reach the exit code
  B7   cli       empty selection exits 1; invalid regular expression and negative --limit exit 2
  B8   report    methods text states failed / not-run counts; worked_up_images.csv holds verified images only
  B9   qa_full_run  finds __analysis.json under analysis.output_root
  B11  bf        a length in pixel / reference-frame units is uncalibrated (None)
  C3   cli       the run cannot start (JVM): exit 2 with one line
  C4   cli       --steps report exits 1 when the report counts failed series
  G4   cli       a configuration that is not valid YAML: exit 2 with one line naming the file
  G5   convert   module header names the writer and what gates 'passed'
  C5   cli       the missing-template hint clones the release of the installed code
  M1   cli       a run manifest (improc_manifest.json) that cannot be written: exit code 1, also when every
                 step succeeded (since 1.2.0; until 1.1.0 the run ended with exit code 0)
  P1   catalog   output paths over 250 characters: the series concerned are held and listed, the others are converted,
                 exit code 1; when every series is concerned, OutputPathTooLong (a ValueError) with the longest
                 length, the characters to cut from output_root and the series, without a traceback

Synthetic data only, generated here; no network. One test (B11, Bio-Formats units) needs Java and skips cleanly
without it; every other test runs without Java (Bio-Formats objects are replaced by small stand-ins).

    python -m unittest discover -s tests/lmproc -p test_core_failure_reporting.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
import types
import unittest
import warnings
from unittest import mock

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

import lmproc  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import spectral as spx  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")
VERSIONS = {"lmproc": "test", "git_commit": None, "git_tree_lmproc": "test"}
RENDER_CFG = {"max_png_px": 8192, "fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5],
              "merges": {"merge_all": {"colours": ["*", "TL"]}}, "single_channels": True}


def template_cfg(tmp):
    """The configuration template with its placeholders filled by paths under tmp."""
    with open(TEMPLATE, encoding="utf8") as fh:
        c = yaml.safe_load(fh)
    c.update(sources=[os.path.join(tmp, "src")], output_root=os.path.join(tmp, "out"),
             work_dir=os.path.join(tmp, "out", "_pipeline"), config_dir=os.path.join(tmp, "cfg"),
             timezone="Etc/GMT+8")
    return c


def write_cfg(tmp, c=None):
    p = os.path.join(tmp, "pipeline.yaml")
    with open(p, "w", encoding="utf8") as fh:
        yaml.safe_dump(c or template_cfg(tmp), fh)
    return p


def run_main(argv, start_jvm=None, steps_result=None):
    """cli.main with Java and the steps replaced; returns (code, run_steps mock, stderr text). start_jvm, steps_result: an
    exception is raised."""
    err = io.StringIO()
    with mock.patch("lmproc.bf.start_jvm", side_effect=start_jvm), \
            mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
            mock.patch.object(cli, "run_steps", return_value=steps_result or {},
                              side_effect=steps_result if isinstance(steps_result, BaseException) else None) as rs, \
            contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(argv)
    return code, rs, err.getvalue()


def ns(**kw):
    """The argparse namespace run_steps reads."""
    d = dict(match=None, match_base=None, limit=None, force=False, combine=False)
    d.update(kw)
    return argparse.Namespace(**d)


def converted_row(root, base="img_01", folder="2030_01_01_Ab_test", path="source.vsi", series=0):
    """Catalogue row of one series to convert, with its tif/ and meta/ folders created."""
    sess = os.path.join(root, folder)
    for d in ("tif", "meta"):
        os.makedirs(os.path.join(sess, d), exist_ok=True)
    return dict(action="convert", series=series, out_base=base, out_folder=folder, path=path, name="img",
                file_class="raw", out_tif=os.path.join(sess, "tif", base + ".ome.tif"),
                out_png_dir=os.path.join(sess, "png"), construct="")


def write_record(row, **rec):
    p = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", row["out_base"] + ".conversion.json")
    with open(p, "w", encoding="utf8") as fh:
        json.dump(rec, fh)
    return p


def stand_in(row, size=100):
    """An OME-TIFF with the number of bytes that its record says: `report` takes another size for another file."""
    with open(row["out_tif"], "wb") as fh:
        fh.truncate(size)


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def write_catalog(wd, rows):
    os.makedirs(wd, exist_ok=True)
    # the column of 1.4.1 and later: without it `render` and `analyse` stop (cli.earlier_catalogue, tested in test_confirmed_pixel_sizes.py)
    pd.DataFrame([{"catalog_version": "1.4.1", **r} for r in rows]).to_csv(os.path.join(wd, "catalog_series.csv"), index=False)


def java_missing() -> str:
    """Reason when JPype / Java / Bio-Formats are unavailable ('' when all are present)."""
    try:
        import jpype  # noqa: F401
        from lmproc.bf import find_bioformats_jar, find_jvm
        find_bioformats_jar()
        jvm = find_jvm()
        return "" if jvm and os.path.exists(jvm) else "no JVM found"
    except Exception as e:  # noqa: BLE001 - any failure to locate Java = skip
        return f"Bio-Formats/JVM unavailable: {e}"


# ---------------------------------------------------------------------------------------------------------------
class TestOutputNames(unittest.TestCase):
    """A1. Two series never share one output file; names that did not clash are unchanged."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_names_")
        with open(TEMPLATE, encoding="utf8") as fh:
            self.cfg = yaml.safe_load(fh)
        # output_root only builds path strings; a short one keeps the MAX_PATH guard quiet
        self.cfg.update(timezone="Etc/GMT+8", config_dir=self.tmp, work_dir=os.path.join(self.tmp, "wd"),
                        output_root=os.path.splitdrive(self.tmp)[0] + os.sep + "o")

    @staticmethod
    def row(root, rel, **kw):
        sess = rel.split("/")[0]
        f = rel.split("/")[-1]
        r = dict(series=0, name="img", size_x=64, size_y=64, size_z=1, size_c=1, size_t=1, channels="[]",
                 enrich="{}", action="convert", series_class="", derived_rule="", parent_acquisition="",
                 acquisition_date="2030-01-05T20:00:00", path=root + "/" + rel, rel=rel.replace("/", os.sep),
                 root=root, session=sess, file_class="raw", stem=os.path.splitext(f)[0], ext=".vsi", payload_bytes=1)
        r.update(kw)
        return r

    def names(self, rows):
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=sorted({r["session"] for r in rows}))
        return s[s.action == "convert"]

    def test_clashing_names_get_distinct_files(self):
        sess = "2030_01_05_assay"
        rows = [self.row("R", f"{sess}/cell 1.vsi"), self.row("R", f"{sess}/cell_1.vsi"),     # punctuation
                self.row("R", f"{sess}/Cell2.vsi"), self.row("R", f"{sess}/cell2.vsi"),       # case only
                self.row("D/Microscopy", f"{sess}/a.vsi"), self.row("E/Microscopy", f"{sess}/a.vsi"),   # two roots
                self.row("R", f"{sess}/other.vsi")]
        conv = self.names(rows)
        keys = [p.casefold() for p in conv.out_tif]
        self.assertEqual(len(set(keys)), len(rows), conv.out_tif.tolist())
        self.assertEqual(conv[conv.stem == "other"].out_base.tolist(), ["other"])         # unchanged
        again = self.names(rows)                                                          # deterministic
        self.assertEqual(again.out_base.tolist(), conv.out_base.tolist())

    def test_unresolvable_clash_stops_before_conversion(self):
        r = dict(action="convert", out_folder="f", out_base="x", path="p.vsi", series=0)
        with self.assertRaisesRegex(ValueError, "not unique"):
            cat.unique_out_bases(pd.DataFrame([r, dict(r)]))

    def test_already_done_needs_the_record_of_this_series(self):
        from lmproc.convert import already_done
        with tempfile.TemporaryDirectory() as tmp:
            row = converted_row(tmp, path="a.vsi")
            with open(row["out_tif"], "wb") as fh:
                fh.write(b"x" * 10)
            write_record(row, status="ok", output_bytes=10, output_sha256=hashlib.sha256(b"x" * 10).hexdigest(),
                         source="a.vsi", source_series=0)
            self.assertFalse(already_done(row))                               # the projection that `render` draws from is not there (known issue 530)
            open(os.path.join(tmp, row["out_folder"], "meta", row["out_base"] + ".proj.npz"), "wb").close()
            self.assertTrue(already_done(row))
            self.assertTrue(already_done(dict(row, series=np.int64(0))))
            self.assertFalse(already_done(dict(row, path="b.vsi")))           # another file's record
            self.assertFalse(already_done(dict(row, series=1)))               # another series' record


# ---------------------------------------------------------------------------------------------------------------
@contextlib.contextmanager
def flim_module(fn):
    """lmproc.flim replaced by a module whose analyse_lif_flim is fn (None: the import fails)."""
    saved = sys.modules.pop("lmproc.flim", None)
    had = hasattr(lmproc, "flim")
    saved_attr = getattr(lmproc, "flim", None)
    if had:
        delattr(lmproc, "flim")
    try:
        if fn is None:
            sys.modules["lmproc.flim"] = None                    # import -> ImportError
        else:
            fake = types.ModuleType("lmproc.flim")
            fake.analyse_lif_flim = fn
            sys.modules["lmproc.flim"] = fake
            lmproc.flim = fake
        yield
    finally:
        sys.modules.pop("lmproc.flim", None)
        if hasattr(lmproc, "flim"):
            delattr(lmproc, "flim")
        if saved is not None:
            sys.modules["lmproc.flim"] = saved
        if had:
            lmproc.flim = saved_attr


NO_SPECTRAL = {"index": [], "skipped": [], "missing": []}


class TestOutputPathTooLong(unittest.TestCase):
    """P1. Series whose output paths would pass the Windows limit are held, and the others are converted; a catalogue
    in which every series would pass it stops with a message that says what to do, without a traceback."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_longpath_")
        with open(TEMPLATE, encoding="utf8") as fh:
            self.cfg = yaml.safe_load(fh)
        self.cfg.update(timezone="Etc/GMT+8", config_dir=self.tmp, work_dir=os.path.join(self.tmp, "wd"))
        sess = "2030_01_05_assay"
        self.rows = [TestOutputNames.row("R", f"{sess}/{name}.vsi") for name in ("short", "a" * 90, "b" * 95)]
        self.short_root = os.path.splitdrive(self.tmp)[0] + os.sep + "o"

    def names(self, root):
        self.cfg["output_root"] = root
        return cat.assign_dates_and_names(pd.DataFrame(self.rows), self.cfg, all_sessions=["2030_01_05_assay"])

    def lengths(self):
        """{output base name: longest path} with a short output_root, where nothing is too long."""
        ok = self.names(self.short_root)
        self.assertEqual(set(ok.action), {"convert"})
        return dict(zip(ok.out_base, ok.max_path_len))

    def test_only_the_series_that_are_too_long_are_held(self):
        lengths = self.lengths()
        long_root = self.short_root + os.sep + "x" * (nm.MAX_OUTPUT_PATH - max(lengths.values()) + 20)
        grow = len(long_root) - len(self.short_root)         # every path grows by the root's extra characters
        over = sorted(b for b, n in lengths.items() if n + grow > nm.MAX_OUTPUT_PATH)
        self.assertEqual(len(over), 2, lengths)              # the two long names pass the limit, "short" does not
        s = self.names(long_root)
        held = s[s.action == cat.PATH_TOO_LONG]
        self.assertEqual(sorted(held.out_base), over)
        self.assertEqual(set(held.out_tif) | set(held.out_png_dir), {""})             # no file is made for them
        self.assertEqual(s.out_base[s.action == "convert"].tolist(), ["short"])
        t = cat.path_too_long_table(s)
        self.assertEqual(sorted(t.out_base), over)
        self.assertEqual(int(t.characters_too_many.max()), max(lengths.values()) + grow - nm.MAX_OUTPUT_PATH)
        cut = long_root[:len(long_root) - int(t.characters_too_many.max())]
        self.assertEqual(set(self.names(cut).action), {"convert"})                    # cut by exactly that much
        self.assertEqual(len(cat.path_too_long_table(self.names(cut))), 0)

    def test_when_every_series_is_too_long_the_message_gives_the_longest_path_and_the_characters_to_cut(self):
        lengths = self.lengths()
        long_root = self.short_root + os.sep + "x" * (nm.MAX_OUTPUT_PATH - min(lengths.values()) + 20)
        longest = max(lengths.values()) + len(long_root) - len(self.short_root)
        with self.assertRaises(nm.OutputPathTooLong) as cm:
            self.names(long_root)
        self.assertIsInstance(cm.exception, ValueError)      # callers that caught ValueError still do
        msg = str(cm.exception)
        self.assertIn(f"3 series would write output paths longer than {nm.MAX_OUTPUT_PATH} characters", msg)
        self.assertIn(f"the longest is {longest} characters, with an output_root of {len(long_root)} characters", msg)
        self.assertIn(f"Shorten output_root by at least {longest - nm.MAX_OUTPUT_PATH} characters", msg)
        self.assertEqual(sorted(msg.split("Output base names of these series:\n")[1].splitlines()), sorted(lengths))

    def test_the_length_is_that_of_the_names_that_can_be_written(self):
        """Up to 1.3.1 each image counted as a time series with a channel name of 30 characters."""
        chans = json.dumps([dict(index=0, name="GFP", role="FL", colour="green")])
        row = dict(out_folder="F", out_base="b", channels=chans, file_class="raw", size_t=1)
        length = lambda **kw: cat.longest_output(types.SimpleNamespace(**{**row, **kw}), "R", ("merge_all",))   # noqa: E731
        name = lambda *p: len(os.path.join("R", "F", *p))                                                 # noqa: E731
        self.assertEqual(length(), name("analysis", "b__flim_lasx_components_ch00.json"))
        long = json.dumps([dict(index=1, name="Alexa Fluor 647 antibody no. 12345", role="FL", colour="magenta")])
        self.assertEqual(length(channels=long), name("png", "b__ch01_Alexa_Fluor_647_antibody_no._1_magenta.png"))
        self.assertEqual(length(channels=long, size_t=5), length(channels=long) + len("__Tmax"))
        unknown = name("png", "b__ch00_" + "x" * 30 + "_magenta.png")
        for kw in (dict(channels="[]"), dict(channels=None), dict(file_class="cs_projection")):
            self.assertEqual(length(**kw), unknown, kw)      # the names are known only at the conversion

    def test_a_run_converts_the_others_and_says_so(self):
        """In every run, also without the step catalog; --match selects among the held series too."""
        with tempfile.TemporaryDirectory() as tmp:
            wd = os.path.join(tmp, "_pipeline")
            held = dict(converted_row(tmp), action=cat.PATH_TOO_LONG, out_base="long_name", out_tif="", out_png_dir="",
                        path="/src/long.vsi", max_path_len=263, channels="[]", size_t=1)
            as_row = lambda: types.SimpleNamespace(**held)                                                # noqa: E731
            held["out_folder"] = "F" * (263 - cat.longest_output(types.SimpleNamespace(**dict(held, out_folder="F")),
                                                                 os.path.abspath(tmp)) + 1)
            self.assertEqual(cat.longest_output(as_row(), os.path.abspath(tmp)), 263)
            write_catalog(wd, [converted_row(tmp), held])
            for opts, n in (({}, 1), (dict(match_base="long_name"), 1), (dict(match="no-such-source"), 0)):
                logs = []
                failed = cli.run_steps(ns(**opts), dict(template_cfg(tmp), output_root=tmp), wd, ["render"], VERSIONS,
                                       lambda *x: logs.append(" ".join(map(str, x))))
                said = [x for x in logs if x.startswith("NOT CONVERTED: 1 series would write output paths longer than 250")]
                self.assertEqual((failed.get("path_too_long", 0), len(said)), (n, n), opts)
                if n:
                    self.assertIn("Shorten output_root by at least 13 characters", said[0])
                    self.assertIn("that are converted already", said[0])     # they get a new folder too
                    self.assertIn("long_name", said[0])
                self.assertEqual(failed.get("nothing_selected", 0), 1 if opts else 0)
            write_catalog(wd, [converted_row(tmp), dict(held, out_folder="F")])      # a configuration that was changed since
            logs = []
            cli.run_steps(ns(), dict(template_cfg(tmp), output_root=tmp), wd, ["render"], VERSIONS,
                          lambda *x: logs.append(" ".join(map(str, x))))
            self.assertIn("their paths are short enough: run the catalog step again", [x for x in logs if "NOT CONV" in x][0])

    def test_cli_ends_with_exit_code_1_and_the_message_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            os.makedirs(cfg["sources"][0])
            stop = nm.OutputPathTooLong("2 series would write output paths longer than 250 characters; TEST")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch("lmproc.bf.start_jvm"), \
                    mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
                    mock.patch.object(cli, "run_steps", side_effect=stop), \
                    mock.patch.object(cli._prov, "write_run_manifests", return_value=[]) as manifests, \
                    contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = cli.main(["--config", write_cfg(tmp, cfg), "--steps", "catalog"])
            self.assertEqual(code, 1)
            manifests.assert_called_once()
            with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
                log = fh.read()
            self.assertIn("catalog stopped: 2 series would write output paths longer than 250 characters; TEST", log)
            self.assertIn("exit code 1: catalog_files.csv and catalog_series.csv were not written", log)
            for text in (log, out.getvalue(), err.getvalue()):
                self.assertNotIn("Traceback", text)
            other = RuntimeError("an unexpected fault")      # any other exception still ends with its traceback
            with mock.patch("lmproc.bf.start_jvm"), \
                    mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
                    mock.patch.object(cli, "run_steps", side_effect=other), \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    cli.main(["--config", write_cfg(tmp, cfg), "--steps", "catalog"])


class TestAnalysisStatus(unittest.TestCase):
    """A2. A track that raised makes the series not 'ok'; skips by design keep it 'ok'."""

    def setUp(self):
        import tifffile
        self.tmp = tempfile.mkdtemp(prefix="lmproc_an_")
        with open(TEMPLATE, encoding="utf8") as fh:
            self.cfg = yaml.safe_load(fh)
        self.cfg.update(output_root=self.tmp, work_dir=os.path.join(self.tmp, "_pipeline"))
        self.acfg = an.settings(self.cfg, REPO)
        self.wd = self.cfg["work_dir"]
        os.makedirs(self.wd, exist_ok=True)

        def make(base, path):
            r = converted_row(self.tmp, base=base, path=path)
            r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]),
                     series_class="raw")
            d = np.zeros((2, 1, 24, 32), np.uint16) + 100
            d[:, 0, 4:12, 4:20] = 900
            tifffile.imwrite(r["out_tif"], d, ome=True, metadata={"axes": "ZCYX", "PhysicalSizeX": 0.5,
                                                                   "PhysicalSizeY": 0.5, "PhysicalSizeZ": 1.0})
            write_record(r, status="ok", plane_sha256=["a", "b"])
            return r
        self.vsi = make("v1", "raw/img.vsi")
        self.lif = make("l1", "raw/proj.lif")

    def status_of(self, row):
        with open(os.path.join(an.analysis_dir(row, self.acfg), row["out_base"] + "__analysis.json"),
                  encoding="utf8") as fh:
            return json.load(fh)["status"]

    def test_spectral_error_is_failed_logged_and_retried(self):
        series = pd.DataFrame([self.vsi])
        logs = []
        with mock.patch.object(spx, "analyse_spectral", side_effect=RuntimeError("malformed spectral block")):
            res = an.analyse_series(self.vsi, self.cfg, VERSIONS, self.acfg)
            self.assertNotEqual(res["status"], "ok")
            self.assertTrue(res["errors"])
            n_fail = cli.run_analyse(ns(), self.cfg, self.wd, series, series, VERSIONS, logs.append)
        self.assertEqual(n_fail, 1)
        self.assertNotEqual(self.status_of(self.vsi), "ok")
        self.assertFalse([x for x in logs if x.startswith("analyse OK")])
        self.assertTrue([x for x in logs if x.startswith("analyse FAILED")])
        self.assertFalse(an.already_analysed(self.vsi, self.acfg))                 # retried next time
        logs.clear()
        self.assertEqual(cli.run_analyse(ns(), self.cfg, self.wd, series, series, VERSIONS, logs.append), 0)
        self.assertEqual(self.status_of(self.vsi), "ok")
        self.assertTrue([x for x in logs if x.startswith("analyse OK")])

    def run_flim(self, images, fn):
        with mock.patch.object(spx, "analyse_spectral", return_value=NO_SPECTRAL), \
                mock.patch.object(an, "flim_images_of", **images), flim_module(fn):
            return an.analyse_series(self.lif, self.cfg, VERSIONS, self.acfg, log=lambda *x: None)

    def test_flim_failures_are_not_ok(self):
        def raises(*a, **k):
            raise RuntimeError("fit diverged")
        for name, images, fn in (("LIF structure unreadable", dict(side_effect=OSError("truncated")), raises),
                                 ("FLIM module unavailable", dict(return_value=["img/FLIM"]), None),
                                 ("FLIM image raised", dict(return_value=["img/FLIM"]), raises)):
            res = self.run_flim(images, fn)
            self.assertNotEqual(res["status"], "ok", name)
            self.assertNotEqual(self.status_of(self.lif), "ok", name)

    def test_flim_skips_by_design_stay_ok(self):
        def skipped(*a, **k):
            return [dict(file="", kind="flim_decay_fit+phasor", channel=1, skipped="no decay histogram stored")]
        for name, images in (("not a FLIM acquisition", dict(return_value=[])),
                             ("product not makeable", dict(return_value=["img/FLIM"]))):
            res = self.run_flim(images, skipped)
            self.assertEqual(res["status"], "ok", name)
            self.assertEqual(self.status_of(self.lif), "ok", name)


# ---------------------------------------------------------------------------------------------------------------
class FakeLifImage:
    def __init__(self, name, planes):
        self.name, self.path, self.dims, self.uuid = name, name, ("Z", "Y", "X"), None
        self._planes = planes
        self.shape, self.dtype = planes.shape, planes.dtype

    def asarray(self):
        return self._planes

    def frame(self, Z=0):                    # liffile.LifImage.frame: one plane (lmproc.verify.second_decode_lif)
        return self._planes[Z]


class FakeLifFile:
    """liffile.LifFile stand-in: images per file name; 'bad*.lif' cannot be opened."""
    FILES = {}

    def __init__(self, path):
        if os.path.basename(path).startswith("bad"):
            raise OSError(f"truncated LIF: {path}")
        self.images = FakeLifFile.FILES[os.path.basename(path)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSource:
    """lmproc.bf.Source stand-in: one series per catalogue row; 'mismatch.lif' decodes plane 1 differently."""
    series_count = 1                         # lmproc.verify.lif_series_occurrence counts the series of a name

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def series_info(self, s):
        name = "absent" if os.path.basename(self.path).startswith("nomatch") else "img"
        return {"name": name, "image_count": 2, "size_z": 2, "size_c": 1, "size_t": 1, "size_y": 4, "size_x": 5,
                "rgb_channel_count": 1, "pixel_type": "uint16"}

    def zct(self, s, i):
        return (i, 0, 0)

    def read_plane(self, s, i):
        p = PLANES[i].copy()
        if os.path.basename(self.path).startswith("mismatch") and i == 1:
            p[0, 0] += 1
        return p


PLANES = np.arange(2 * 4 * 5, dtype=np.uint16).reshape(2, 4, 5)


class TestCrosscheckLif(unittest.TestCase):
    """A3. Exit code 1 for anything that is not 'identical'; one unreadable file is a row, not a crash."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_xc_")
        FakeLifFile.FILES = {n: [FakeLifImage("img", PLANES)] for n in ("good.lif", "mismatch.lif", "nomatch.lif")}
        self.fake_liffile = types.ModuleType("liffile")
        self.fake_liffile.LifFile = FakeLifFile
        self.versions = {}

    def catalog(self, names, ext=".lif"):
        rows = []
        for n in names:
            for s in ((0, 1) if n.startswith("bad") else (0,)):
                rows.append(dict(path=os.path.join(self.tmp, n), ext=ext, action="convert", series=s))
        p = os.path.join(self.tmp, "catalog_series.csv")
        pd.DataFrame(rows).to_csv(p, index=False)
        return p

    def run_tool(self, names, ext=".lif"):
        from lmproc.tools import crosscheck_lif as cc
        out = os.path.join(self.tmp, "reports", "lif_crosscheck.csv")
        buf = io.StringIO()
        self.said = io.StringIO()
        with mock.patch.object(cc, "start_jvm"), mock.patch.object(cc, "Source", FakeSource), \
                mock.patch.object(cc, "bf_version", return_value=self.versions), \
                mock.patch.dict(sys.modules, {"liffile": self.fake_liffile}), contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(self.said):
            code = cc.main(["--catalog", self.catalog(names, ext), "--out", out])
        return code, pd.read_csv(out), buf.getvalue()

    def test_identical_is_0(self):
        code, df, text = self.run_tool(["good.lif"])
        self.assertEqual(code, 0)
        self.assertEqual(df.status.tolist(), ["identical"])
        self.assertIn("ALL IDENTICAL", text)
        self.assertEqual(self.said.getvalue(), "")
        self.versions = {"bioformats": "8.0.0", "bioformats_jar": "x.jar", "bioformats_jar_sha256": "0" * 64}
        self.run_tool(["good.lif"])                                      # it judges a decoder: it says which one
        self.assertIn("crosscheck_lif: WARNING: this run reads the files with Bio-Formats 8.0.0 (x.jar)", self.said.getvalue())

    def test_without_java_it_says_so_and_ends_with_2(self):
        """Known issue 263: a traceback and exit code 1, which stands for images that are not identical."""
        from lmproc.tools import crosscheck_lif as cc
        out, said = os.path.join(self.tmp, "x.csv"), io.StringIO()
        with mock.patch.object(cc, "start_jvm", side_effect=FileNotFoundError("no Java here")), mock.patch.dict(sys.modules, {"liffile": self.fake_liffile}), \
                contextlib.redirect_stderr(said):
            self.assertEqual(cc.main(["--catalog", self.catalog(["good.lif"]), "--out", out]), 2)
        self.assertEqual(said.getvalue(), "crosscheck_lif: no Java here\n")
        self.assertFalse(os.path.exists(out))

    def test_every_other_status_is_1_and_every_file_is_checked(self):
        code, df, text = self.run_tool(["bad.lif", "good.lif", "mismatch.lif", "nomatch.lif"])
        self.assertEqual(code, 1)
        self.assertEqual(sorted(df.status), sorted(["ERROR", "ERROR", "identical", "MISMATCH", "no liffile match"]))
        self.assertEqual(sorted(df[df.status == "ERROR"].series), [0, 1])          # both series of bad.lif
        self.assertIn("SEE MISMATCHES", text)

    def test_nothing_to_check_is_1_not_verified(self):
        code, df, text = self.run_tool(["x.vsi"], ext=".vsi")
        self.assertEqual(code, 1)
        self.assertEqual(len(df), 0)
        self.assertIn("NOT VERIFIED", text)

    def test_module_exit_code(self):
        p = self.catalog(["mismatch.lif"])
        argv = ["crosscheck_lif", "--catalog", p, "--out", os.path.join(self.tmp, "o.csv")]
        with mock.patch("lmproc.bf.start_jvm"), mock.patch("lmproc.bf.Source", FakeSource), \
                mock.patch("lmproc.bf.bf_version", return_value={}), \
                mock.patch.dict(sys.modules, {"liffile": self.fake_liffile}), mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # module already imported by another test
            with self.assertRaises(SystemExit) as cm:
                runpy.run_module("lmproc.tools.crosscheck_lif", run_name="__main__")
        self.assertEqual(cm.exception.code, 1)


# ---------------------------------------------------------------------------------------------------------------
class FakeVendorSource:
    """lmproc.bf.Source stand-in for convert_series: 2 channels of 16 x 20 uint8 pixels."""
    DATA = np.random.default_rng(3).integers(0, 255, size=(2, 16, 20), dtype=np.uint8)

    def series_info(self, s):
        return dict(size_x=20, size_y=16, size_z=1, size_c=2, size_t=1, rgb_channel_count=1, image_count=2,
                    pixel_type="uint8", physical_size_x_um=0.5, physical_size_y_um=0.5, physical_size_z_um=None,
                    dimension_order="XYCZT", name="img", ome_channel_names=["a", "b"])

    def zct(self, s, i):
        return (0, i, 0)

    def read_plane(self, s, i, *a):
        return self.DATA[i]

    def global_metadata(self):
        return {}

    def series_metadata(self, s):
        return {}


CONVERT_CFG = {"tiff": {"zlib_level": 6, "threads": 1, "tile": 512, "tile_above": 2048, "bigtiff_above_gb": 3.5},
               "render": {"max_png_px": 8192}}


@contextlib.contextmanager
def bioformats_replaced(bf_passes=True):
    """lmproc.convert with its Bio-Formats parts replaced, so convert_series runs without Java."""
    from lmproc import convert as cv
    prov = types.SimpleNamespace(embed_ome_xml=lambda xml, rec, validate=None: xml, record=lambda *a, **k: {})
    with mock.patch.object(cv, "single_image_metadata", return_value=(None, None)), \
            mock.patch.object(cv, "enrich_metadata", return_value={}), \
            mock.patch.object(cv, "ome_xml_with_tiffdata", return_value=(b"<OME/>", True)), \
            mock.patch.object(cv, "_prov", prov), mock.patch.object(cv, "final_names", return_value=["a", "b"]), \
            mock.patch.object(cv, "verify_with_tifffile", return_value={"passed": True, "checks": {}}), \
            mock.patch.object(cv, "verify_with_bioformats", return_value={"passed": bf_passes, "checks": {}}), \
            mock.patch("lmproc.csmip.inherit_names", side_effect=lambda row, info, fn, chans, cfg: (chans, None)):
        yield cv


def fake_convert(row, bf_passes=True):
    """convert_series on FakeVendorSource, without Java."""
    with bioformats_replaced(bf_passes) as cv:
        return cv.convert_series(FakeVendorSource(), row, CONVERT_CFG, {}, VERSIONS)


def two_channel_row(tmp, base="img"):
    row = converted_row(tmp, base=base)
    row.update(channels=json.dumps([dict(index=0, name="a"), dict(index=1, name="b")]), enrich="{}")
    return row


class TestFailedReconversion(unittest.TestCase):
    """B3. After a --force re-conversion that fails verification, the good name holds no file."""

    def convert(self, row, bf_passes):
        return fake_convert(row, bf_passes)

    def test_failed_reconversion_moves_the_good_file_aside(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = converted_row(tmp, base="img")
            row.update(channels=json.dumps([dict(index=0, name="a"), dict(index=1, name="b")]), enrich="{}")
            rep = self.convert(row, bf_passes=True)
            self.assertEqual(rep["status"], "ok")
            good = read_bytes(row["out_tif"])
            rep = self.convert(row, bf_passes=False)                     # the --force re-run fails
            self.assertEqual(rep["status"], "FAILED_VERIFICATION")
            self.assertFalse(os.path.exists(row["out_tif"]))
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(row["out_tif"]), "_failed", "img.ome.tif")))
            sup = os.path.join(os.path.dirname(row["out_tif"]), "_superseded")
            kept = [f for f in os.listdir(sup) if f.endswith("__img.ome.tif")]
            self.assertEqual(len(kept), 1)                               # moved aside, never deleted
            self.assertEqual(read_bytes(os.path.join(sup, kept[0])), good)


class TestTwoSourceFilesOfOneName(unittest.TestCase):
    """Known issue 29: a .vsi with several stack folders has one frame_t_0.ets in each. The record in the OME-TIFF lists
    every file, and a change in any of them changes the conversion identifier."""

    def test_both_files_are_listed_and_both_count(self):
        ids = []
        for digest in ("d" * 64, "e" * 64):
            with tempfile.TemporaryDirectory() as tmp:
                used = {os.path.join(tmp, "img.vsi"): "a" * 64,
                        os.path.join(tmp, "_img_", "stack1", "frame_t_0.ets"): digest,
                        os.path.join(tmp, "_img_", "stack2", "frame_t_0.ets"): "f" * 64}
                row = two_channel_row(tmp)
                with bioformats_replaced(True) as cv:
                    rep = cv.convert_series(FakeVendorSource(), row, CONVERT_CFG, used, VERSIONS)
                    embedded = cv.enrich_metadata.call_args[0][4]            # the record that goes into the OME-TIFF
                self.assertEqual(rep["status"], "ok")
                self.assertEqual(rep["source_used_files_sha256"], used)
                self.assertEqual(embedded["source_sha256"], {
                    "img.vsi": "a" * 64, "_img_/stack1/frame_t_0.ets": digest, "_img_/stack2/frame_t_0.ets": "f" * 64})
                ids.append(rep["conversion_id"])
        self.assertNotEqual(*ids)


# ---------------------------------------------------------------------------------------------------------------
class TestResumeChecksTheOutput(unittest.TestCase):
    """A re-run takes a series as done only while its output is the file that was verified: same size AND same
    SHA-256 as the conversion record holds. A record without the digest is not taken as done."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.row = two_channel_row(self.tmp)
        self.rep = fake_convert(self.row)
        self.record_path = os.path.join(self.tmp, self.row["out_folder"], "meta", "img.conversion.json")

    def flip_one_byte(self):
        data = bytearray(read_bytes(self.row["out_tif"]))
        data[len(data) // 2] ^= 0x01
        with open(self.row["out_tif"], "wb") as fh:
            fh.write(data)
        return bytes(data)

    def test_record_holds_the_digest_of_the_output(self):
        want = hashlib.sha256(read_bytes(self.row["out_tif"])).hexdigest()
        self.assertEqual(self.rep["output_sha256"], want)
        with open(self.record_path, encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["output_sha256"], want)

    def test_unchanged_output_is_done(self):
        from lmproc.convert import already_done, resume_state
        self.assertTrue(already_done(self.row))
        self.assertEqual(resume_state(self.row)[0], True)

    def test_run_manifest_takes_the_digest_of_the_conversion_and_does_not_read_the_output_again(self):
        """Up to here the OME-TIFF was hashed for the record and again for the manifest of the same run."""
        from improc import provenance as pv
        read = []
        real = pv.file_sha256

        def counting(path, *a, **k):
            read.append(os.path.basename(str(path)))
            return real(path, *a, **k)

        with mock.patch.object(pv, "file_sha256", counting):
            m = pv.write_run_manifests([self.tmp], {}, "lmproc", "convert")
        self.assertEqual(m.failed, [])
        self.assertNotIn("img.ome.tif", read)
        self.assertIn("img.conversion.json", read)                       # every other file is hashed as before
        with open(m[0], encoding="utf8") as fh:
            files = {os.path.basename(e["path"]): e for e in json.load(fh)["files"]}
        want = hashlib.sha256(read_bytes(self.row["out_tif"])).hexdigest()
        self.assertEqual(files["img.ome.tif"]["sha256"], want)
        self.assertEqual(files["img.ome.tif"]["size"], os.path.getsize(self.row["out_tif"]))
        self.assertEqual(pv.verify_manifest(m[0]), [])

    def test_run_manifest_reads_an_output_that_changed_after_the_conversion(self):
        from improc import provenance as pv
        st = os.stat(self.row["out_tif"])
        self.flip_one_byte()
        # a later modification time, as any write after one tick of the file system's clock gives
        os.utime(self.row["out_tif"], ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        m = pv.write_run_manifests([self.tmp], {}, "lmproc", "convert")
        with open(m[0], encoding="utf8") as fh:
            files = {os.path.basename(e["path"]): e for e in json.load(fh)["files"]}
        self.assertEqual(files["img.ome.tif"]["sha256"], hashlib.sha256(read_bytes(self.row["out_tif"])).hexdigest())
        with open(self.record_path, encoding="utf8") as fh:
            self.assertNotEqual(files["img.ome.tif"]["sha256"], json.load(fh).get("output_sha256"))

    def test_the_digest_of_the_resume_check_is_that_of_the_file_as_it_is(self):
        """A manifest that lists an image of a run that was stopped does not read it again (KNOWN_ISSUES 75), unless it was
        changed after the check."""
        from improc import provenance as pv
        from lmproc.convert import resume_state
        pv.start_run(None)                                               # a later run
        self.assertTrue(resume_state(self.row, self.tmp)[0])
        tif, want = self.row["out_tif"], hashlib.sha256(read_bytes(self.row["out_tif"])).hexdigest()
        with mock.patch.object(pv, "file_sha256", side_effect=AssertionError("read again")):
            self.assertEqual(pv._sha256_for_manifest(tif), (os.path.getsize(tif), want))
        st = os.stat(tif)
        self.flip_one_byte()
        os.utime(tif, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.assertEqual(pv._sha256_for_manifest(tif)[1], hashlib.sha256(read_bytes(tif)).hexdigest())
        self.assertNotEqual(pv._sha256_for_manifest(tif)[1], want)

    def test_one_changed_byte_of_the_same_size_is_not_done(self):
        from lmproc.convert import RESUME_CHANGED, already_done, resume_state
        size = os.path.getsize(self.row["out_tif"])
        self.flip_one_byte()
        self.assertEqual(os.path.getsize(self.row["out_tif"]), size)
        self.assertFalse(already_done(self.row))
        done, why = resume_state(self.row)
        self.assertFalse(done)
        self.assertTrue(why.startswith(RESUME_CHANGED), why)
        self.assertIn("SHA-256", why)

    def test_another_size_is_not_done(self):
        from lmproc.convert import RESUME_CHANGED, resume_state
        with open(self.row["out_tif"], "ab") as fh:
            fh.write(b"\0")
        done, why = resume_state(self.row)
        self.assertFalse(done)
        self.assertTrue(why.startswith(RESUME_CHANGED), why)

    def test_record_without_a_digest_is_not_done(self):
        from lmproc.convert import RESUME_NO_HASH, already_done, resume_state
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        for bad in ("absent", None, "", "abc", 12):
            with self.subTest(output_sha256=bad):
                old = {k: v for k, v in rec.items() if k != "output_sha256"}
                if bad != "absent":
                    old["output_sha256"] = bad
                with open(self.record_path, "w", encoding="utf8") as fh:
                    json.dump(old, fh)
                self.assertFalse(already_done(self.row))            # the file itself is untouched
                self.assertEqual(resume_state(self.row), (False, RESUME_NO_HASH))

    def test_failed_record_is_not_done(self):
        from lmproc.convert import already_done
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        rec["status"] = "FAILED_VERIFICATION"
        with open(self.record_path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        self.assertFalse(already_done(self.row))

    def run_convert_step(self, force=False, cfg=CONVERT_CFG):
        """The convert step of the command line on this one row; convert_series is the real one (fake source)."""
        wd = os.path.join(self.tmp, "_pipeline")
        write_catalog(wd, [dict(self.row, size_x=20, size_y=16, size_z=1, size_c=2, size_t=1)])

        class Src(FakeVendorSource):
            def __init__(self, path):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def used_files(self):
                return []

        logs = []
        with bioformats_replaced() as cv, mock.patch("lmproc.bf.Source", Src), \
                mock.patch.object(cv, "convert_series", wraps=cv.convert_series) as conv:
            failed = cli.run_steps(ns(force=force), cfg, wd, ["convert"], VERSIONS, logs.append)
        return failed, logs, [c.args[1]["out_base"] for c in conv.call_args_list]

    def test_rerun_skips_an_unchanged_output_without_a_message(self):
        before = read_bytes(self.row["out_tif"])
        failed, logs, calls = self.run_convert_step()
        self.assertEqual(calls, [])
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if "already done 1" in x], logs)
        self.assertFalse([x for x in logs if "NOT ACCEPTED" in x], logs)
        self.assertEqual(read_bytes(self.row["out_tif"]), before)

    def test_rerun_converts_a_changed_output_again_and_says_so(self):
        good = read_bytes(self.row["out_tif"])
        changed = self.flip_one_byte()
        failed, logs, calls = self.run_convert_step()
        self.assertEqual(calls, ["img"])
        self.assertTrue([x for x in logs if "already done 0" in x and "ok 1" in x], logs)
        said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertIn("img", said[0])
        self.assertIn("not the file that was verified", said[0])
        self.assertEqual(read_bytes(self.row["out_tif"]), good)          # converted again: the verified bytes
        sup = os.path.join(os.path.dirname(self.row["out_tif"]), "_superseded")
        kept = [f for f in os.listdir(sup) if f.endswith("__img.ome.tif")]
        self.assertEqual([read_bytes(os.path.join(sup, f)) for f in kept], [changed])   # moved aside, not deleted

    def test_rerun_converts_a_record_without_a_digest_again_and_says_so(self):
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        del rec["output_sha256"]
        with open(self.record_path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        failed, logs, calls = self.run_convert_step()
        self.assertEqual(calls, ["img"])
        said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertIn("no SHA-256", said[0])


# ---------------------------------------------------------------------------------------------------------------
class TestSecondDecodeCounted(unittest.TestCase):
    """A series with no independent second decode ("not compared") passes when every other check passes. The
    convert step and the report count such series apart from those that a second decoder compared and found
    equal; which series pass, and the exit code, are as before."""

    run_convert_step = TestResumeChecksTheOutput.run_convert_step

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.row = two_channel_row(self.tmp)
        self.row.update(path="source.scn")                               # no second decoder reads it
        self.rep = fake_convert(self.row)
        self.record_path = os.path.join(self.tmp, self.row["out_folder"], "meta", "img.conversion.json")

    def counts(self, logs):
        said = [x for x in logs if x.startswith("convert: second decode")]
        self.assertEqual(len(said), 1, logs)
        return said[0]

    def set_second_decoder(self, value):
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        if value is None:
            del rec["verification"]["second_decoder"]
        else:
            rec["verification"]["second_decoder"]["status"] = value
        with open(self.record_path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)

    def test_status_and_counts(self):
        from lmproc import convert as cv
        self.assertEqual(self.rep["status"], "ok")                       # passes, as before
        self.assertEqual(cv.second_decode_status(self.rep), "not compared")
        self.assertEqual(cv.recorded_second_decode(self.row), "not compared")
        for rec in ({}, None, {"verification": {}}, {"verification": {"second_decoder": {"status": "other"}}}):
            self.assertEqual(cv.second_decode_status(rec), cv.SECOND_DECODE_NOT_RECORDED)
        self.assertEqual(cv.second_decode_counts(["identical", "not compared", "identical"]),
                         "compared and equal 2, not compared 1")
        self.assertEqual(cv.second_decode_counts([cv.SECOND_DECODE_NOT_RECORDED, "not compared"]),
                         "compared and equal 0, not compared 1, not recorded 1")
        self.assertEqual(cv.second_decode_counts([]), "compared and equal 0, not compared 0")

    def test_converted_series_without_a_second_decode_is_counted_as_not_compared(self):
        failed, logs, calls = self.run_convert_step(force=True)
        self.assertEqual(calls, ["img"])
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 1, failed 0, already done 0")], logs)
        self.assertEqual(self.counts(logs), "convert: second decode of the 1 series ok or already done: "
                                            "compared and equal 0, not compared 1")

    def test_series_already_done_is_counted_from_its_record(self):
        for status, want in (("not compared", "compared and equal 0, not compared 1"),
                             ("identical", "compared and equal 1, not compared 0"),
                             (None, "compared and equal 0, not compared 0, not recorded 1")):
            with self.subTest(status=status):
                self.set_second_decoder(status)
                failed, logs, calls = self.run_convert_step()
                self.assertEqual(calls, [])
                self.assertEqual(failed["convert"], 0)
                self.assertTrue([x for x in logs if "already done 1" in x], logs)
                self.assertTrue(self.counts(logs).endswith(": " + want), logs)

    def test_the_run_names_the_images_that_were_not_compared(self):
        """Known issue 184: up to 1.4.0 the log gave only the number of the images that rest on Bio-Formats alone."""
        def said(logs):
            return [x for x in logs if x.startswith("WARNING convert:") and "decoded by Bio-Formats alone" in x]
        self.assertEqual(said(self.run_convert_step(force=True)[1]), [])          # a .scn: there is no second decoder for it
        self.row.update(path="source.nd2", ext=".nd2")
        with mock.patch("lmproc.verify._open_nd2", side_effect=OSError("not an nd2 file")):
            runs = [self.run_convert_step(force=True), self.run_convert_step()]   # converted now, and already done
        self.assertEqual([calls for _, _, calls in runs], [["img"], []])
        for failed, logs, _ in runs:
            self.assertEqual(failed["convert"], 0, logs)
            self.assertEqual(len(said(logs)), 1, logs)
            self.assertIn("WARNING convert: 1 image(s) were decoded by Bio-Formats alone", said(logs)[0])
            self.assertTrue(said(logs)[0].endswith(f": {self.row['out_folder']}/img"), said(logs))
        self.set_second_decoder("identical")
        self.assertEqual(said(self.run_convert_step()[1]), [])

    def test_failed_series_is_in_neither_count(self):
        wd = os.path.join(self.tmp, "_pipeline")
        write_catalog(wd, [dict(self.row, size_x=20, size_y=16, size_z=1, size_c=2, size_t=1)])

        class Src(FakeVendorSource):
            def __init__(self, path):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def used_files(self):
                return []

        logs = []
        with bioformats_replaced(False), mock.patch("lmproc.bf.Source", Src):
            failed = cli.run_steps(ns(force=True), CONVERT_CFG, wd, ["convert"], VERSIONS, logs.append)
        self.assertEqual(failed["convert"], 1)
        self.assertTrue(self.counts(logs).endswith("of the 0 series ok or already done: "
                                                   "compared and equal 0, not compared 0"), logs)


# ---------------------------------------------------------------------------------------------------------------
class TestRecordWithoutDigestAndRunManifest(TestResumeChecksTheOutput):
    """A record of 1.2.0 (no output_sha256) is taken as done only on the evidence of the manifest of the run that
    converted the series: the manifest lists the record as it is now and the OME-TIFF with the size and SHA-256
    that the file has now. Size alone is never enough, and the manifest of a later run is no evidence."""

    def setUp(self):
        super().setUp()
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        del rec["output_sha256"]                                         # as 1.2.0 wrote it
        self.converted = dt.datetime.fromisoformat(rec["converted_utc"])
        with open(self.record_path, "w", encoding="utf8") as fh:
            json.dump(rec, fh, indent=1)
        self.old_record = read_bytes(self.record_path)
        self.tif_sha = hashlib.sha256(read_bytes(self.row["out_tif"])).hexdigest()

    def entry(self, path, sha=None):
        data = read_bytes(path)
        return dict(path=os.path.relpath(path, self.tmp).replace(os.sep, "/"), size=len(data),
                    sha256=sha or hashlib.sha256(data).hexdigest(), embedded=None)

    def write_manifest(self, started_before_conversion=True, where="improc_manifest.json", files=None, run_id="run-1",
                       seconds=None):
        start = self.converted + dt.timedelta(
            seconds=(-5 if started_before_conversion else 5) if seconds is None else seconds)
        m = dict(manifest_schema="improc-manifest/2", hash_algorithm="sha256",
                 run=dict(run_id=run_id, created_utc=start.isoformat(timespec="seconds")),
                 files=[self.entry(self.record_path), self.entry(self.row["out_tif"])] if files is None else files)
        p = os.path.join(self.tmp, where)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf8") as fh:
            json.dump(m, fh)
        return p

    def state(self):
        from lmproc.convert import resume_state
        return resume_state(self.row, self.tmp)

    # the tests of the base class use the record with its digest; here it has none, so they are not repeated
    test_record_holds_the_digest_of_the_output = test_unchanged_output_is_done = None
    test_one_changed_byte_of_the_same_size_is_not_done = test_another_size_is_not_done = None
    test_record_without_a_digest_is_not_done = test_failed_record_is_not_done = None
    test_rerun_skips_an_unchanged_output_without_a_message = None
    test_rerun_converts_a_changed_output_again_and_says_so = None
    test_rerun_converts_a_record_without_a_digest_again_and_says_so = None
    test_the_digest_of_the_resume_check_is_that_of_the_file_as_it_is = None

    def test_unchanged_output_listed_by_the_manifest_of_its_run_is_done_and_the_digest_recorded(self):
        from lmproc.convert import RESUME_ADOPTED, resume_state
        self.write_manifest()
        done, why = self.state()
        self.assertTrue(done, why)
        self.assertTrue(why.startswith(RESUME_ADOPTED), why)
        self.assertIn("improc_manifest.json", why)
        with open(self.record_path, encoding="utf8") as fh:
            rec = json.load(fh)
        self.assertEqual(rec["output_sha256"], self.tif_sha)
        self.assertEqual(list(rec)[list(rec).index("output_bytes") + 1], "output_sha256")
        self.assertEqual(rec["output_sha256_from"]["manifest"], "improc_manifest.json")
        self.assertEqual(rec["output_sha256_from"]["run_id"], "run-1")
        was = json.loads(self.old_record)                               # nothing else of the record changed
        self.assertEqual({k: v for k, v in rec.items() if not k.startswith("output_sha256")}, was)
        sup = os.path.join(os.path.dirname(self.record_path), "_superseded")
        kept = [f for f in os.listdir(sup) if f.endswith("__img.conversion.json")]
        self.assertEqual([read_bytes(os.path.join(sup, f)) for f in kept], [self.old_record])   # kept as written
        # from now on the record itself is the evidence, with or without the manifest
        self.assertEqual(resume_state(self.row)[0], True)
        self.assertFalse(resume_state(self.row)[1].startswith(RESUME_ADOPTED))

    def test_an_output_that_this_version_calls_wrong_is_not_done_in_the_first_run_either(self):
        """KNOWN_ISSUES 267: up to 1.4.1 the first run took it as done, and only the second one asked these questions."""
        self.write_manifest()
        for question, answer in (("projection_of_an_earlier_version", "why"), ("lif_not_compared_and_in_doubt", "why"),
                                 ("nd2_not_compared_and_in_doubt", "why"), ("values_not_compared_and_in_doubt", "why"),
                                 ("names_of_another_lif_image", True), ("lsm_date_was_late", True), ("czi_has_no_times", True)):
            with self.subTest(question=question), mock.patch("lmproc.convert." + question, return_value=answer):
                with open(self.record_path, "wb") as fh:                 # as 1.2.0 wrote it: each time a first run
                    fh.write(self.old_record)
                first, second = self.state(), self.state()
                self.assertFalse(first[0], first)
                self.assertEqual(first, second)
        with open(self.record_path, "wb") as fh:
            fh.write(self.old_record)
        self.assertTrue(self.state()[0])                                 # no question says no: done

    def test_without_the_output_root_or_without_a_manifest_it_is_not_done(self):
        from lmproc.convert import RESUME_NO_HASH, resume_state
        self.assertEqual(self.state(), (False, RESUME_NO_HASH))          # no manifest
        self.write_manifest()
        self.assertEqual(resume_state(self.row), (False, RESUME_NO_HASH))   # the root is not given
        self.assertEqual(read_bytes(self.record_path), self.old_record)

    def test_one_changed_byte_is_not_done_although_the_size_is_the_same(self):
        from lmproc.convert import RESUME_CHANGED
        self.write_manifest()
        self.flip_one_byte()
        done, why = self.state()
        self.assertFalse(done)
        self.assertTrue(why.startswith(RESUME_CHANGED), why)
        self.assertIn("run manifest", why)
        self.assertEqual(read_bytes(self.record_path), self.old_record)  # nothing is written into the record

    def test_manifest_of_a_later_run_is_no_evidence(self):
        """1.2.0 took a series as done by size, so the manifest of a later run can list a file that had changed."""
        from lmproc.convert import RESUME_NO_HASH
        self.flip_one_byte()
        self.write_manifest(started_before_conversion=False)             # lists the changed file: it would match
        self.assertEqual(self.state(), (False, RESUME_NO_HASH))

    def test_a_run_that_started_in_the_second_of_the_conversion_is_no_evidence(self):
        """KNOWN_ISSUES 51: whole seconds cannot tell a run that started just after the conversion from its own."""
        from lmproc.convert import RESUME_NO_HASH
        self.flip_one_byte()
        self.write_manifest(seconds=0)
        self.assertEqual(self.state(), (False, RESUME_NO_HASH))
        self.write_manifest(seconds=-1)                                   # the second before: evidence, and it matches
        self.assertTrue(self.state()[0])

    def test_a_manifest_of_1_1_0_is_evidence_too(self):
        """KNOWN_ISSUES 49: 1.0.0 to 1.1.0 wrote the start of the run into "record", so their series were converted again."""
        from lmproc.convert import RESUME_ADOPTED, RESUME_NO_HASH
        p = self.write_manifest(started_before_conversion=False)
        for seconds, done in ((5, False), (-5, True)):
            with open(p, encoding="utf8") as fh:
                m = json.load(fh)
            start = (self.converted + dt.timedelta(seconds=seconds)).isoformat(timespec="seconds")
            m.pop("run", None)
            m["record"] = dict(tool="ImProc", version="1.1.0", run_id="run-0", created_utc=start)
            with open(p, "w", encoding="utf8") as fh:
                json.dump(m, fh)
            got, why = self.state()
            self.assertEqual((got, why.startswith(RESUME_ADOPTED if done else RESUME_NO_HASH)), (done, True), why)
        with open(self.record_path, encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["output_sha256_from"]["run_id"], "run-0")

    def test_the_manifest_of_the_converting_run_is_found_in_superseded(self):
        from lmproc.convert import RESUME_ADOPTED
        first = self.write_manifest(where=os.path.join("_superseded", "20300101T000000Z_abcdef__improc_manifest.json"))
        self.write_manifest(started_before_conversion=False, run_id="run-2")
        done, why = self.state()
        self.assertTrue(done and why.startswith(RESUME_ADOPTED), why)
        self.assertIn("_superseded/20300101T000000Z_abcdef__improc_manifest.json", why)
        self.assertTrue(os.path.exists(first))

    def test_a_file_changed_before_the_later_run_is_not_done(self):
        from lmproc.convert import RESUME_CHANGED
        self.write_manifest(where=os.path.join("_superseded", "20300101T000000Z", "improc_manifest.json"))
        self.flip_one_byte()
        self.write_manifest(started_before_conversion=False, run_id="run-2")     # the later run lists the changed file
        done, why = self.state()
        self.assertFalse(done)
        self.assertTrue(why.startswith(RESUME_CHANGED), why)

    def test_a_manifest_that_lists_another_record_or_no_digest_is_no_evidence(self):
        from lmproc.convert import RESUME_NO_HASH
        tif, rec = self.entry(self.row["out_tif"]), self.entry(self.record_path)
        cases = dict(record_changed=[dict(rec, sha256="0" * 64), tif], record_absent=[tif], output_absent=[rec],
                     no_digest=[rec, dict(tif, sha256=None)], short_digest=[rec, dict(tif, sha256="abc")],
                     no_size=[rec, {k: v for k, v in tif.items() if k != "size"}])
        for name, files in cases.items():
            with self.subTest(name):
                self.write_manifest(files=files)
                self.assertEqual(self.state(), (False, RESUME_NO_HASH))
        with open(os.path.join(self.tmp, "improc_manifest.json"), "w", encoding="utf8") as fh:
            fh.write("{ not json")
        self.assertEqual(self.state(), (False, RESUME_NO_HASH))
        self.assertEqual(read_bytes(self.record_path), self.old_record)

    def test_rerun_takes_it_as_done_and_says_so(self):
        self.write_manifest()
        before = read_bytes(self.row["out_tif"])
        failed, logs, calls = self.run_convert_step(cfg=dict(CONVERT_CFG, output_root=self.tmp))
        self.assertEqual(calls, [])
        self.assertEqual(failed["convert"], 0)
        self.assertTrue([x for x in logs if "already done 1" in x], logs)
        said = [x for x in logs if "ACCEPTED AS DONE" in x]
        self.assertEqual(len(said), 1, logs)
        self.assertNotIn("NOT ACCEPTED", said[0])
        self.assertIn("img", said[0])
        self.assertIn("run manifest", said[0])
        self.assertEqual(read_bytes(self.row["out_tif"]), before)
        failed, logs, calls = self.run_convert_step(cfg=dict(CONVERT_CFG, output_root=self.tmp))
        self.assertEqual(calls, [])
        self.assertFalse([x for x in logs if "ACCEPTED AS DONE" in x], logs)     # said once, when it was recorded

    def test_after_the_rerun_improc_verify_still_checks_the_output(self):
        """The re-run rewrites the record only, so its manifest lists no OME-TIFF; the manifest of the converting
        run is moved to _superseded. `python -m improc verify <output_root>` checks the OME-TIFF against it."""
        from improc import cli as improc_cli
        from improc import provenance as pv

        def verify():
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = improc_cli.main(["verify", self.tmp])
            return code, out.getvalue()

        self.write_manifest()
        pv.start_run(None)
        before = pv.snapshot_roots([self.tmp])
        failed, logs, calls = self.run_convert_step(cfg=dict(CONVERT_CFG, output_root=self.tmp))
        self.assertEqual((calls, failed["convert"]), ([], 0))
        self.assertTrue([x for x in logs if "ACCEPTED AS DONE" in x], logs)
        written = pv.write_run_manifests([self.tmp], before, "lmproc", "convert")
        self.assertEqual(written.failed, [])
        with open(os.path.join(self.tmp, "improc_manifest.json"), encoding="utf8") as fh:
            listed = [e["path"] for e in json.load(fh)["files"]]
        self.assertIn(os.path.relpath(self.record_path, self.tmp).replace(os.sep, "/"), listed)
        self.assertFalse([x for x in listed if x.endswith(".ome.tif")], listed)   # the new manifest: no OME-TIFF
        code, said = verify()
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"manifest _superseded/\S+__improc_manifest\.json: 1 of 2 files checked "
                               r"\(listed in no newer manifest\) \(1 data, 0 run-record\)")
        self.assertIn("; 1 file(s) checked against an earlier run's manifest", said)
        self.assertNotIn("CHANGED", said)
        self.flip_one_byte()                                             # in place, the size is the same
        code, said = verify()
        self.assertEqual(code, 1, said)
        changed = [ln for ln in said.splitlines() if ln.strip().startswith(("CHANGED", "MISSING"))]
        self.assertEqual(len(changed), 1, said)
        self.assertRegex(changed[0], r"CHANGED\s+data\s+\S*img\.ome\.tif$")

    def test_rerun_converts_a_changed_output_again(self):
        self.write_manifest()
        self.flip_one_byte()
        failed, logs, calls = self.run_convert_step(cfg=dict(CONVERT_CFG, output_root=self.tmp))
        self.assertEqual(calls, ["img"])
        self.assertEqual(len([x for x in logs if "NOT ACCEPTED AS DONE" in x]), 1, logs)


# ---------------------------------------------------------------------------------------------------------------
class TestRecordWrittenWhole(unittest.TestCase):
    """conversion.json is whole or absent, and the record of an earlier conversion never describes a newer
    OME-TIFF: it is moved aside before the new file takes the name."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.row = two_channel_row(self.tmp)
        self.meta = os.path.join(self.tmp, self.row["out_folder"], "meta")
        self.record_path = os.path.join(self.meta, "img.conversion.json")

    def test_a_write_that_stops_half_way_leaves_no_part_of_a_record(self):
        from lmproc import convert as cv
        real = json.dump

        def half(obj, fh, **kw):
            if isinstance(obj, dict) and "conversion_id" in obj:        # the conversion record
                fh.write('{"status": "ok", "output_bytes": 1')          # a part, then the write stops
                fh.flush()
                raise OSError("disk full")
            return real(obj, fh, **kw)

        with mock.patch.object(cv.json, "dump", half), self.assertRaises(OSError):
            fake_convert(self.row)
        self.assertFalse(os.path.exists(self.record_path))              # no truncated record under the name
        self.assertEqual([f for f in os.listdir(self.meta) if f.endswith(".tmp")], [])
        from lmproc.convert import resume_state
        self.assertEqual(resume_state(self.row), (False, "no conversion record"))

    def test_record_bytes_are_those_of_a_plain_dump(self):
        rep = fake_convert(self.row)
        with open(self.record_path, encoding="utf8") as fh:
            self.assertEqual(fh.read(), json.dumps(rep, indent=1, default=str))
        self.assertEqual([f for f in os.listdir(self.meta) if f.endswith(".tmp")], [])

    def test_a_stop_after_the_new_file_took_its_name_leaves_no_old_record_beside_it(self):
        from lmproc import convert as cv
        from lmproc.convert import resume_state
        fake_convert(self.row)
        self.assertTrue(resume_state(self.row)[0])
        real = os.replace

        def stop_after(src, dst):
            real(src, dst)
            if os.path.normcase(dst) == os.path.normcase(self.row["out_tif"]):
                raise KeyboardInterrupt("stopped here")

        with mock.patch.object(cv.os, "replace", stop_after), self.assertRaises(KeyboardInterrupt):
            fake_convert(self.row)                                       # a --force re-conversion that is stopped
        self.assertTrue(os.path.exists(self.row["out_tif"]))            # the new file has the name
        self.assertFalse(os.path.exists(self.record_path))              # and the old record does not describe it
        self.assertEqual(resume_state(self.row), (False, "no conversion record"))
        kept = [f for f in os.listdir(os.path.join(self.meta, "_superseded")) if f.endswith("__img.conversion.json")]
        self.assertEqual(len(kept), 1)                                   # moved aside, never deleted


# ---------------------------------------------------------------------------------------------------------------
class TestProjectionWrittenDuringTheChecks(unittest.TestCase):
    """proj.npz is written in a thread of its own while the OME-TIFF is checked. The file is the one a direct
    call writes, and a save that fails still stops the series."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name
        self.row = two_channel_row(self.tmp)
        self.meta = os.path.join(self.tmp, self.row["out_folder"], "meta")
        self.proj = os.path.join(self.meta, "img.proj.npz")

    def test_same_bytes_as_a_direct_save_and_written_before_the_checks_end(self):
        import threading
        from lmproc import convert as cv
        real, seen, saved = cv.Projector.save, {}, threading.Event()

        def save(proj, path, meta):
            seen.update(proj=proj, meta=meta, thread=threading.current_thread())
            real(proj, path, meta)
            saved.set()

        def check(*a, **k):                         # the first check waits for the file: it is being written
            seen["in_time"] = saved.wait(30)        # while the checks run, not after them
            seen["final_then"] = os.path.exists(self.proj)
            return {"passed": True, "checks": {}}

        with bioformats_replaced() as cvp, mock.patch.object(cv.Projector, "save", save), \
                mock.patch.object(cvp, "verify_with_tifffile", side_effect=check):
            rep = cvp.convert_series(FakeVendorSource(), self.row, CONVERT_CFG, {}, VERSIONS)
        self.assertEqual(rep["status"], "ok")
        self.assertTrue(seen["in_time"])
        self.assertFalse(seen["final_then"])                             # in place only after the checks
        self.assertIsNot(seen["thread"], threading.main_thread())
        self.assertFalse(seen["thread"].is_alive())
        direct = os.path.join(self.tmp, "direct.npz")
        real(seen["proj"], direct, seen["meta"])
        self.assertEqual(read_bytes(self.proj), read_bytes(direct))
        self.assertEqual(rep["projection"]["file"], self.proj)
        stage = os.path.join(os.path.dirname(self.row["out_tif"]), "_staging")
        self.assertEqual(os.listdir(stage), [])
        with np.load(self.proj) as z:
            np.testing.assert_array_equal(z["t0"], FakeVendorSource.DATA.astype(np.float32))
            self.assertEqual(json.loads(bytes(z["meta"]))["physical_size_x_um"], 0.5)

    def test_failed_save_stops_the_series(self):
        from lmproc import convert as cv

        def save(proj, path, meta):
            raise OSError("no space left on device")

        with bioformats_replaced() as cvp, mock.patch.object(cv.Projector, "save", save):
            with self.assertRaisesRegex(OSError, "no space left"):
                cvp.convert_series(FakeVendorSource(), self.row, CONVERT_CFG, {}, VERSIONS)
        self.assertFalse(os.path.exists(self.proj))
        self.assertFalse(os.path.exists(os.path.join(self.meta, "img.conversion.json")))
        self.assertFalse(os.path.exists(self.row["out_tif"]))            # nothing under the good name
        self.assertFalse(cv.already_done(self.row))

    def test_failed_save_leaves_an_earlier_conversion_as_it_was(self):
        from lmproc import convert as cv
        fake_convert(self.row)
        record = os.path.join(self.meta, "img.conversion.json")
        before = {p: read_bytes(p) for p in (self.row["out_tif"], self.proj, record)}

        def save(proj, path, meta):
            with open(path, "wb") as fh:
                fh.write(b"half a file")
            raise OSError("no space left on device")

        with bioformats_replaced() as cvp, mock.patch.object(cv.Projector, "save", save):
            with self.assertRaises(OSError):
                cvp.convert_series(FakeVendorSource(), self.row, CONVERT_CFG, {}, VERSIONS)
        self.assertEqual({p: read_bytes(p) for p in before}, before)
        self.assertTrue(cv.already_done(self.row))
        rep = fake_convert(self.row)                                     # the next conversion is not in the way of
        self.assertEqual(rep["status"], "ok")                            # the half-written file, which is kept
        sup = os.path.join(os.path.dirname(self.row["out_tif"]), "_staging", "_superseded")
        kept = [f for f in os.listdir(sup) if f.endswith("img.proj.npz")]
        self.assertEqual([read_bytes(os.path.join(sup, f)) for f in kept], [b"half a file"])

    def test_error_of_a_check_leaves_no_thread_writing(self):
        import threading
        from lmproc import convert as cv
        real, seen, go = cv.Projector.save, {}, threading.Event()

        def save(proj, path, meta):
            seen["thread"] = threading.current_thread()
            go.wait(30)
            time.sleep(0.2)
            real(proj, path, meta)
            seen["done"] = True

        def check(*a, **k):
            go.set()
            raise RuntimeError("the check stopped")

        with bioformats_replaced() as cvp, mock.patch.object(cv.Projector, "save", save), \
                mock.patch.object(cvp, "verify_with_tifffile", side_effect=check):
            with self.assertRaisesRegex(RuntimeError, "the check stopped"):
                cvp.convert_series(FakeVendorSource(), self.row, CONVERT_CFG, {}, VERSIONS)
            self.assertTrue(seen.get("done"))                            # waited for, not left behind
            self.assertFalse(seen["thread"].is_alive())
        self.assertFalse(os.path.exists(self.proj))


# ---------------------------------------------------------------------------------------------------------------
class _Pixels:
    def __init__(self):
        self.metadata_only, self.bindata = "MetadataOnly", ["b0"]

    def setMetadataOnly(self, v):
        self.metadata_only = v

    def copyBinDataList(self):
        return list(self.bindata)

    def removeBinData(self, b):
        self.bindata.remove(b)


class _Image:
    def __init__(self, name):
        self.name, self.pixels = name, _Pixels()

    def getPixels(self):
        return self.pixels


class _Root:
    def __init__(self, names):
        self.images = [_Image(n) for n in names]

    def copyImageList(self):
        return list(self.images)

    def removeImage(self, img):
        self.images.remove(img)

    def getImage(self, i):
        return self.images[i]


class _ParsedXml:
    def __init__(self, xml):
        self.xml, self.root = xml, _Root(xml.split(","))

    def getRoot(self):
        return self.root

    def setRoot(self, root):
        self.root = root


class _OmeXmlService:
    """OMEXMLService stand-in: the 'XML' of a store is the comma-joined names of its images."""

    def __init__(self):
        self.serialised, self.parsed = [], []

    def getOMEXML(self, store):
        self.serialised.append(store)
        return ",".join(store)

    def createOMEXMLMetadata(self, xml):
        self.parsed.append(_ParsedXml(xml))
        return self.parsed[-1]


class TestSourceOmeXmlSerialisedOnce(unittest.TestCase):
    """The OME-XML of the reader is serialised once per open file; every series still gets a copy of its own."""

    def setUp(self):
        self.service = service = _OmeXmlService()
        factory = types.SimpleNamespace(getInstance=lambda cls: service)
        mods = {"loci": types.ModuleType("loci"), "loci.common": types.ModuleType("loci.common"),
                "loci.formats": types.ModuleType("loci.formats"),
                "loci.common.services": types.SimpleNamespace(ServiceFactory=lambda: factory),
                "loci.formats.services": types.SimpleNamespace(OMEXMLService=object)}
        patcher = mock.patch.dict(sys.modules, mods)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_serialisation_for_all_series_and_one_copy_each(self):
        from lmproc.convert import single_image_metadata
        src = types.SimpleNamespace(meta=["i0", "i1", "i2"])
        metas = [single_image_metadata(src, s)[1] for s in (0, 1, 2, 1)]
        self.assertEqual(len(self.service.serialised), 1)
        self.assertEqual(len(self.service.parsed), 4)                    # a fresh copy for every call
        self.assertEqual(len({id(m) for m in metas}), 4)
        self.assertEqual({m.xml for m in metas}, {"i0,i1,i2"})           # all from the same text
        self.assertEqual([[i.name for i in m.getRoot().images] for m in metas], [["i0"], ["i1"], ["i2"], ["i1"]])
        for m in metas:                                                  # as before: no MetadataOnly, no BinData
            pix = m.getRoot().getImage(0).getPixels()
            self.assertIsNone(pix.metadata_only)
            self.assertEqual(pix.bindata, [])

    def test_another_file_and_another_store_are_serialised_again(self):
        from lmproc.convert import single_image_metadata
        a, b = types.SimpleNamespace(meta=["a0", "a1"]), types.SimpleNamespace(meta=["b0"])
        self.assertEqual(single_image_metadata(a, 1)[1].xml, "a0,a1")
        self.assertEqual(single_image_metadata(b, 0)[1].xml, "b0")
        self.assertEqual(single_image_metadata(a, 0)[1].xml, "a0,a1")
        self.assertEqual(len(self.service.serialised), 2)                # one per open file
        a.meta = ["c0"]                                                  # the kept text belongs to one store
        self.assertEqual(single_image_metadata(a, 0)[1].xml, "c0")
        self.assertEqual(len(self.service.serialised), 3)


# ---------------------------------------------------------------------------------------------------------------
class TestRenderMissingFile(unittest.TestCase):
    """B4. A converted series (record 'ok') without its projection is a render failure."""

    def test_without_a_catalogue(self):
        """A step after `catalog` in a new work_dir: one line that says what to run, and no Python error."""
        with tempfile.TemporaryDirectory() as wd:
            for step in ("convert", "render", "analyse", "report"):
                logs = []
                failed = cli.run_steps(ns(), dict(template_cfg(wd), work_dir=wd, output_root=wd), wd, [step], VERSIONS, lambda *x, at=None: logs.append(str(x[0])))
                self.assertEqual(failed, {"no_catalogue": 1}, step)
                self.assertTrue(logs[-1].startswith("STOPPED: there is no catalogue"), logs)

    def test_missing_projection_of_a_converted_series_is_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = os.path.join(tmp, "_pipeline")
            ok = converted_row(tmp, base="converted")
            write_record(ok, status="ok")                                # recorded ok, no meta/<base>.proj.npz
            never = converted_row(tmp, base="never_converted")           # no record at all
            write_catalog(wd, [ok, never])
            logs = []
            failed = cli.run_steps(ns(), {"render": dict(RENDER_CFG, scale_bar={})}, wd, ["render"], VERSIONS,
                                   logs.append)
            self.assertEqual(failed["render"], 1)
            sk = pd.read_csv(os.path.join(wd, "png_skipped.csv"))
            self.assertEqual(sk.base.tolist(), ["converted"])
            self.assertIn("render failed", sk.reason.iloc[0])
            self.assertTrue([x for x in logs if "never_converted (not converted: it has no conversion record)" in x])


# ---------------------------------------------------------------------------------------------------------------
def tiny_pdf(path, n_pages=1):
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(n_pages):
        w.add_blank_page(width=72, height=72)
    with open(path, "wb") as fh:
        w.write(fh)


class TestCombine(unittest.TestCase):
    """B5. combine failures reach the exit code; unverified series are not combined; page count before replace."""

    def test_combine_failure_reaches_the_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            wd = cfg["work_dir"]
            write_catalog(wd, [converted_row(cfg["output_root"])])
            rows = [{"item": "img_01", "status": "write-failed"}]
            with mock.patch("lmproc.combine.run_combine", return_value=rows):
                failed = cli.run_steps(ns(combine=True), cfg, wd, ["analyse"], VERSIONS, lambda *x: None)
            self.assertEqual(failed.get("combine"), 1)

    def test_unverified_series_are_not_combined(self):
        from lmproc import combine as cb
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            acfg = an.settings(cfg, REPO)
            rows = {b: converted_row(tmp, base=b) for b in ("conv_failed", "ana_partial", "good")}
            write_record(rows["conv_failed"], status="FAILED_VERIFICATION")
            for b, st in (("ana_partial", "partial"), ("good", "ok")):
                write_record(rows[b], status="ok")
                d = an.analysis_dir(rows[b], acfg)
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, b + "__analysis.json"), "w", encoding="utf8") as fh:
                    json.dump({"status": st}, fh)
            calls = []

            def fake_item(adir, base, *a, **k):
                calls.append(base)
                return {"item": base, "status": "ok"}
            with mock.patch.object(cb, "combine_item", side_effect=fake_item):
                q = cb.run_combine(pd.DataFrame(list(rows.values())), cfg["work_dir"], acfg, VERSIONS,
                                   log=lambda *x: None)
            self.assertEqual(calls, ["good"])
            self.assertEqual({r["item"]: r["status"] for r in q},
                             {"conv_failed": "not-verified", "ana_partial": "not-verified", "good": "ok"})

    def test_page_mismatch_keeps_the_earlier_combined_pdf(self):
        import pypdf
        from lmproc import combine as cb
        with tempfile.TemporaryDirectory() as tmp:
            adir = os.path.join(tmp, "analysis")
            os.makedirs(adir)
            tiny_pdf(os.path.join(adir, "b__ch00_intensity.pdf"), 2)
            out_dir = os.path.join(tmp, "analysis_ALL")
            os.makedirs(out_dir)
            earlier = os.path.join(out_dir, "b" + cb.ALL_SUFFIX)
            tiny_pdf(earlier, 3)
            before = read_bytes(earlier)
            real_add = pypdf.PdfWriter.add_page

            class OnePageTooMany(pypdf.PdfWriter):
                """Writes the cover twice: the combined file has one page more than expected."""
                def add_page(self, page, *a, **k):
                    if not getattr(self, "_doubled", False):
                        self._doubled = True
                        real_add(self, page)
                    return real_add(self, page, *a, **k)
            with mock.patch("pypdf.PdfWriter", OnePageTooMany):
                row = cb.combine_item(adir, "b", {}, ["b"], force=True, out_dir=out_dir)
            self.assertEqual(row["status"], "page-mismatch")
            self.assertEqual(read_bytes(earlier), before)                        # not replaced
            self.assertFalse(os.path.exists(earlier + ".tmp"))


# ---------------------------------------------------------------------------------------------------------------
class TestCatalogFailures(unittest.TestCase):
    """B6. Unreadable vendor files and source folders are failures of 'catalog' (documented stubs are not)."""

    def test_build_catalog_counts_unreadable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            files = pd.DataFrame([dict(root="R", path=os.path.join("R", n), rel=n, name=n,
                                       ext=os.path.splitext(n)[1], bytes=b, payload_bytes=p, session="",
                                       session_container="", rel_in_session=n, file_class="raw", reason="", canonical_copy="", duplicate_relation="")
                                  for n, b, p in (("bad.lif", 900, 900), ("stub.lif", 1000, 1000),
                                                  ("header.vsi", 50, 50))])

            def walk(*a, denied=None, **k):
                denied.append(dict(path="R/locked", error="PermissionError: Access is denied", winerror=5, errno=13))
                return files

            def probe(r, cfg):
                if r["name"] == "stub.lif":
                    raise RuntimeError("FormatException: No images found")      # documented: empty LAS X stub
                raise RuntimeError("Unexpected end of file")                    # bad.lif; header.vsi: header_only
            same = lambda s, *a, **k: s                                         # noqa: E731
            empty = lambda *a, **k: pd.DataFrame()                              # noqa: E731
            with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "walk_sources", side_effect=walk), \
                    mock.patch.object(cat, "classify_files", return_value=files), \
                    mock.patch.object(cat, "probe_file", side_effect=probe), \
                    mock.patch.object(cat, "lif_series_duplicates", side_effect=same), \
                    mock.patch.object(cat, "decoded_series_duplicates", side_effect=same), \
                    mock.patch.object(cat, "missing_pixel_table", side_effect=empty), \
                    mock.patch.object(cat, "duplicates_csv", side_effect=empty), \
                    mock.patch.object(cat, "duplicate_series_csv", side_effect=empty):
                res = cat.build_catalog(cfg, log=lambda *x: None)
            cls = res["files"].set_index("name").file_class.to_dict()
            self.assertEqual(cls, {"bad.lif": "unreadable", "stub.lif": "unreadable", "header.vsi": "header_only"})
            self.assertEqual(res["n_unreadable"], 1)
            self.assertEqual(len(res["denied"]), 1)

    def test_a_file_that_was_cut_short_is_called_incomplete_and_an_oif_without_its_folder_header_only(self):
        """The reason in catalog_files.csv comes from the file itself first (KNOWN_ISSUES 54, 57)."""
        from test_complete import czi, ets, lif
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(template_cfg(tmp), sources=[os.path.join(tmp, "src")])
            stack = os.path.join(cfg["sources"][0], "_slide_", "stack1")
            os.makedirs(stack)
            os.makedirs(cfg["work_dir"])
            os.makedirs(cfg["config_dir"])
            for name, data in (("cut.lif", lif()[:-10]), ("zeros.czi", czi()[:-1] + bytes(9000)), ("odd.oib", b"x" * 99),
                               ("lone.oif", b"[FileInformation]" * 9), ("slide.vsi", b"II*\0" + bytes(60)),
                               (os.path.join("_slide_", "stack1", "frame_t_0.ets"), ets()[:-40])):
                with open(os.path.join(cfg["sources"][0], name), "wb") as fh:
                    fh.write(data)
            logs = []
            with mock.patch.object(cat, "start_jvm"), \
                    mock.patch.object(cat, "probe_file", side_effect=RuntimeError("java.io.EOFException")):
                res = cat.build_catalog(cfg, log=lambda *x: logs.append(" ".join(map(str, x))))
            f = res["files"].set_index("name")
            self.assertEqual(f.file_class.to_dict(), {"cut.lif": "unreadable", "zeros.czi": "unreadable",
                                                      "odd.oib": "unreadable", "lone.oif": "header_only",
                                                      "slide.vsi": "unreadable", "frame_t_0.ets": "sidecar"})
            self.assertEqual(res["n_unreadable"], 4)
            for name in ("cut.lif", "slide.vsi"):            # of a .vsi, one of its .ets files was cut short
                self.assertRegex(f.reason[name], r"^the source file is incomplete: .+; Bio-Formats: .*EOFException")
            self.assertEqual(f.reason["odd.oib"], "RuntimeError('java.io.EOFException')")
            self.assertTrue(f.reason["lone.oif"].startswith("no .oif.files companion folder; Bio-Formats: "))
            for name in ("cut.lif", "slide.vsi"):
                self.assertEqual(len([x for x in logs if x.startswith("INCOMPLETE ") and name in x]), 1, logs)
            lost = pd.read_csv(os.path.join(cfg["work_dir"], "missing_pixel_data.csv"))
            self.assertEqual([os.path.basename(p) for p in lost.path], ["lone.oif"])
            self.assertEqual(len([x for x in logs if "WARNING: 1 .vsi or .oif file(s) hold no pixels" in x and "lone.oif" in x]), 1, logs)      # known issue 474

    def test_catalog_failures_reach_the_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            wd = cfg["work_dir"]
            write_catalog(wd, [dict(converted_row(cfg["output_root"]), action="skip:duplicate")])
            os.makedirs(cfg["config_dir"])
            pd.DataFrame([dict(session="s", date="2030-01-01", organism_confirmed="Ab")]).to_csv(
                os.path.join(cfg["config_dir"], "sessions.csv"), index=False)
            res = dict(files=pd.DataFrame(dict(file_class=["unreadable", "raw"])),
                       series=pd.DataFrame(columns=["action", "series_class"]),
                       denied=[dict(path="R/locked")], n_unreadable=1)
            logs = []

            def log(*x):
                logs.append(" ".join(map(str, x)))
            with mock.patch("lmproc.catalog.build_catalog", return_value=res):
                failed = cli.run_steps(ns(), cfg, wd, ["catalog"], VERSIONS, log)
            self.assertEqual(failed.get("catalog"), 2)
            self.assertTrue([x for x in logs if x.startswith("catalog FAILED")])


# ---------------------------------------------------------------------------------------------------------------
class TestSelection(unittest.TestCase):
    """B7. Nothing selected is exit code 1; invalid selection options are refused with 2 before anything starts."""

    def test_invalid_options_are_2_and_nothing_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_cfg(tmp)
            for extra in (["--match", "("], ["--match-base", "[a-"], ["--limit", "-1"]):
                code, rs, err = run_main(["--config", p] + extra)
                self.assertEqual(code, 2, extra)
                rs.assert_not_called()
                self.assertIn(extra[0], err)
            code, rs, _ = run_main(["--config", p, "--limit", "0"])         # kept: 0 = no limit
            self.assertEqual(code, 0)
            self.assertEqual(rs.call_args[0][0].limit, 0)

    def test_nothing_selected_is_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = os.path.join(tmp, "_pipeline")
            for name, rows, opts in (("no match", [converted_row(tmp)], dict(match="no-such-source")),
                                     ("no match-base", [converted_row(tmp)], dict(match_base="^zzz$")),
                                     ("nothing to convert", [dict(converted_row(tmp), action="skip:duplicate")], {}),
                                     ("empty catalogue", None, {})):
                if rows is None:
                    open(os.path.join(wd, "catalog_series.csv"), "w").close()
                else:
                    write_catalog(wd, rows)
                logs = []
                failed = cli.run_steps(ns(**opts), {}, wd, ["convert", "render", "analyse"], VERSIONS, logs.append)
                self.assertEqual(failed, {"nothing_selected": 1}, name)
                self.assertEqual(len([x for x in logs if x.startswith("NOT VERIFIED")]), 1, name)


# ---------------------------------------------------------------------------------------------------------------
class TestReport(unittest.TestCase):
    """B8. Failed / not-run series are counted in the methods text and are not listed as processed images."""

    def test_failed_and_not_run_series(self):
        from lmproc import report as rp
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            wd = cfg["work_dir"]
            out = cfg["output_root"]
            rows = []
            for b in ("ok_img", "failed_img", "not_run_img"):
                r = converted_row(out, base=b, path=os.path.join("R", "s", b + ".vsi"))
                r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]), enrich="{}",
                         physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                         date_source="metadata", rel=os.path.join("s", b + ".vsi"), root="R", session="s",
                         construct_window="", naming_status="CONFIRMED", size_x=8, size_y=8, size_z=1, size_c=1,
                         size_t=1, pixel_type="uint16", ext=".vsi", series_class="raw")
                rows.append(r)
            write_record(rows[0], status="ok", output=rows[0]["out_tif"], output_bytes=100, uncompressed_bytes=200,
                         verification={"second_decoder": {"status": "not compared"}})
            stand_in(rows[0])             # only a series whose OME-TIFF is there counts as ok
            write_record(rows[1], status="FAILED_VERIFICATION", output_bytes=100, uncompressed_bytes=200,
                         output=os.path.join(os.path.dirname(rows[1]["out_tif"]), "_failed", "failed_img.ome.tif"))
            write_catalog(wd, rows)
            pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="",
                               converted_copy="") for r in rows]).to_csv(os.path.join(wd, "catalog_files.csv"),
                                                                         index=False)
            s = rp.build_reports(cfg, VERSIONS, log=lambda *x: None)
            self.assertEqual((s["series_failed"], s["series_not_run"]), (1, 1))
            rd = os.path.join(wd, "reports")
            # the series that passed had no second decode: counted apart from "compared and equal"
            self.assertEqual(s["series_converted_ok"], 1)
            self.assertEqual(s["second_decode_of_series_converted_ok"],
                             {"identical": 0, "not_compared": 1, "not_recorded": 0})
            with open(os.path.join(rd, "summary.json"), encoding="utf8") as fh:
                self.assertEqual(json.load(fh)["second_decode_of_series_converted_ok"]["not_compared"], 1)
            log_csv = pd.read_csv(os.path.join(rd, "conversion_log.csv"), keep_default_na=False)
            self.assertEqual(dict(zip(log_csv.image, log_csv.second_decoder)),
                             {"ok_img": "not compared", "failed_img": "not recorded", "not_run_img": ""})
            said = dict(zip(log_csv.image, log_csv.status_reason))
            self.assertIn("no record of a conversion", said["not_run_img"])      # an error leaves one (KNOWN_ISSUES 73)
            self.assertEqual(said["ok_img"], "")
            wu = pd.read_csv(os.path.join(rd, "worked_up_images.csv"))
            other = pd.read_csv(os.path.join(rd, "worked_up_images_not_ok.csv"))
            self.assertEqual(wu.image.tolist(), ["ok_img"])
            self.assertEqual(sorted(other.status), ["FAILED_VERIFICATION", "NOT_RUN"])
            self.assertEqual(list(other.columns), list(wu.columns))
            with open(os.path.join(rd, "METHODS_batch_conversion.md"), encoding="utf8") as fh:
                text = " ".join(fh.read().split())
            self.assertIn("1 series failed verification and 1 series were not run", text)
            clean = " ".join(rp.methods_text(dict(s, series_failed=0, series_not_run=0), cfg).split())
            self.assertNotIn("failed verification and", clean)

    def test_the_pixel_size_is_that_of_the_ome_tiff(self):
        """convert.on_pixel_size_mismatch: vendor writes the size of the vendor metadata; the catalogue keeps that of
        Bio-Formats. The table and the cover of the combined PDF took the second (KNOWN_ISSUES 65)."""
        from lmproc import combine as cb
        from lmproc import report as rp
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            rows = []
            for b in ("vendor", "no_length", "before_1_2_0"):
                r = converted_row(cfg["output_root"], base=b, path=os.path.join("R", "s", b + ".ims"))
                r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]), enrich="{}",
                         physical_size_x_um=0.5, physical_size_z_um=1.5, acq_local_date="2030-01-01",
                         date_source="metadata", rel=os.path.join("s", b + ".ims"), root="R", session="s",
                         construct_window="", naming_status="CONFIRMED", size_x=8, size_y=8, size_z=3, size_c=1,
                         size_t=1, pixel_type="uint16", ext=".ims", series_class="raw")
                rows.append(r)
                size = {"vendor": 0.25, "no_length": None}
                written = {"physical_size_written": {ax: dict(um=size[b], source="x") for ax in "xyz"}} if b in size else {}
                write_record(r, status="ok", output=r["out_tif"], output_bytes=100, uncompressed_bytes=200,
                             verification={}, **written)
                stand_in(r)
            write_catalog(cfg["work_dir"], rows)
            pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="",
                               converted_copy="") for r in rows]).to_csv(
                os.path.join(cfg["work_dir"], "catalog_files.csv"), index=False)
            rp.build_reports(cfg, VERSIONS, log=lambda *x: None)
            wu = pd.read_csv(os.path.join(cfg["work_dir"], "reports", "worked_up_images.csv")).set_index("image")
            self.assertEqual(wu.pixel_size_um.fillna(-1).to_dict(), {"vendor": 0.25, "no_length": -1, "before_1_2_0": 0.5})
            self.assertEqual(wu.z_step_um.fillna(-1).to_dict(), {"vendor": 0.25, "no_length": -1, "before_1_2_0": 1.5})
            words = "{} um/px (OME PhysicalSizeX)".format
            self.assertEqual({r["out_base"]: cb.item_meta(r)["pixel_size"] for r in rows},
                             {"vendor": words(0.25), "no_length": None, "before_1_2_0": words(0.5)})
            for size, said in ((0.75, words(0.75)), (None, None)):       # what the figures were made with comes first
                record = {"inputs": {"pixel_size_um": {"x": size}}}
                self.assertEqual(cb.item_meta(rows[0], record)["pixel_size"], said)

    def test_the_versions_are_those_of_the_conversions(self):
        """Known issue 48: the methods paragraph names the versions that made the OME-TIFFs, not those of the report."""
        from lmproc import report as rp
        now = {"lmproc": "9.9.9", "git_commit": "c" * 40, "bioformats": "8.9.9", "jpype": "1.9", "liffile": "2099.9.9",
               "tifffile": "2099.1.1", "imagecodecs": "2099.2.2", "pillow": "99.0"}
        old = dict(now, lmproc="1.2.0", git_commit="a" * 40, bioformats="8.0.0", tifffile="2026.1.1")

        def text_of(made, statuses=("ok", "ok", "ok")):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = template_cfg(tmp)
                wd, rows = cfg["work_dir"], []
                for i, (v, st) in enumerate(zip(made, statuses)):
                    r = converted_row(cfg["output_root"], base=f"img_{i}", path=os.path.join("R", "s", "a.lif"), series=i)
                    r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]), enrich="{}",
                             physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                             date_source="metadata", rel="s/a.lif", root="R", session="s", construct_window="",
                             naming_status="CONFIRMED", size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                             pixel_type="uint16", ext=".lif", series_class="raw")
                    write_record(r, status=st, output=r["out_tif"], output_bytes=1, uncompressed_bytes=2,
                                 **({} if v is None else {"versions": v}))
                    stand_in(r, 1)
                    os.makedirs(r["out_png_dir"], exist_ok=True)             # without a PNG there is no sentence about Pillow (186)
                    open(os.path.join(r["out_png_dir"], f"img_{i}__ch00_GFP_grey.png"), "wb").close()
                    rows.append(r)
                write_catalog(wd, rows)
                pd.DataFrame([dict(path=rows[0]["path"], file_class="raw", bytes=1, payload_bytes=1, reason="",
                                   converted_copy="")]).to_csv(os.path.join(wd, "catalog_files.csv"), index=False)
                s = rp.build_reports(cfg, now, log=lambda *x: None)
                with open(os.path.join(wd, "reports", "METHODS_batch_conversion.md"), encoding="utf8") as fh:
                    return s, " ".join(fh.read().split())
        s, text = text_of((old, old, old))
        self.assertIn(f"(ImProc `lmproc` 1.2.0, git {'a' * 40})", text)
        self.assertIn("Files were read with Bio-Formats 8.0.0 (", text)
        self.assertIn("by tifffile 2026.1.1 with", text)
        self.assertNotIn("9.9.9)", text)
        self.assertIn("Pillow 99.0", text)                                   # the PNGs are those of this run
        self.assertEqual((s["versions"]["lmproc"], s["versions_of_conversions"]["lmproc"]), ("9.9.9", {"1.2.0": 3}))
        s, text = text_of((old, now, None))                                  # a series each; one record without versions
        self.assertIn("`lmproc` 1.2.0 (1 series), 9.9.9 (1 series) and not recorded (1 series), git", text)
        s, text = text_of((old, now, now), ("FAILED_VERIFICATION", "ok", "ok"))          # only what was converted ok
        self.assertEqual(s["versions_of_conversions"]["bioformats"], {"8.9.9": 2})
        s, text = text_of((old,), ("FAILED_VERIFICATION",))                  # nothing converted: the versions of this run
        self.assertIn("(ImProc `lmproc` 9.9.9,", text)

    def test_no_microscope_is_named(self):
        """Known issue 47: the texts name the format of the source files and never a microscope model."""
        from lmproc import report as rp
        sources = ["a.czi", "b.lif", "b.lif", "bx53_c.vsi", "d.oib", "failed.nd2"]      # b.lif holds two series
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            wd, rows = cfg["work_dir"], []
            for i, name in enumerate(sources):
                r = converted_row(cfg["output_root"], base=f"img_{i}", path=os.path.join("R", "s", name), series=i)
                r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]), enrich="{}",
                         physical_size_x_um=0.5, physical_size_z_um=float("nan"), acq_local_date="2030-01-01",
                         date_source="metadata", rel=os.path.join("s", name), root="R", session="s",
                         construct_window="", naming_status="CONFIRMED", size_x=8, size_y=8, size_z=1, size_c=1,
                         size_t=1, pixel_type="uint16", ext=os.path.splitext(name)[1], series_class="raw")
                write_record(r, status="FAILED_VERIFICATION" if name == "failed.nd2" else "ok", output=r["out_tif"],
                             output_bytes=100, uncompressed_bytes=200)
                if name != "failed.nd2":
                    stand_in(r)           # only a series whose OME-TIFF is there counts as ok
                rows.append(r)
            write_catalog(wd, rows)
            pd.DataFrame([dict(path=p, file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="")
                          for p in sorted({r["path"] for r in rows})]).to_csv(
                os.path.join(wd, "catalog_files.csv"), index=False)
            s = rp.build_reports(cfg, VERSIONS, log=lambda *x: None)
            self.assertEqual(s["source_formats_of_series_converted_ok"], {".czi": 1, ".lif": 1, ".oib": 1, ".vsi": 1})
            rd = os.path.join(wd, "reports")
            wu = pd.read_csv(os.path.join(rd, "worked_up_images.csv"))
            self.assertEqual(wu.instrument.tolist(),
                             [f"not determined ({x})" for x in ("Zeiss .czi", "Leica .lif", "Leica .lif",
                                                                "Evident/Olympus .vsi", "Evident/Olympus .oib")])
            other = pd.read_csv(os.path.join(rd, "worked_up_images_not_ok.csv"))
            self.assertEqual(other.instrument.tolist(), ["not determined (Nikon .nd2)"])
            with open(os.path.join(rd, "METHODS_batch_conversion.md"), encoding="utf8") as fh:
                text = " ".join(fh.read().split())
            self.assertIn("(1 Zeiss .czi, 1 Leica .lif, 1 Evident/Olympus .oib, 1 Evident/Olympus .vsi)", text)
            self.assertIn("TODO: name the microscope(s).", text)
            for model in ("SpinSR", "BX53", "Stellaris"):
                self.assertNotIn(model, text)


# ---------------------------------------------------------------------------------------------------------------
class TestQaAnalysisRoot(unittest.TestCase):
    """B9. qa_full_run reads __analysis.json where the analysis writes it with analysis.output_root set."""

    def test_analysis_output_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, ana = os.path.join(tmp, "out"), os.path.join(tmp, "analysis_root")
            row = converted_row(out)
            wd = os.path.join(out, "_pipeline")
            os.makedirs(os.path.join(wd, "reports"))
            adir = os.path.join(ana, row["out_folder"], "analysis")
            os.makedirs(adir)
            fig = os.path.join(adir, row["out_base"] + "__ch00_intensity.png")
            open(fig, "wb").close()
            with open(os.path.join(adir, row["out_base"] + "__analysis.json"), "w", encoding="utf8") as fh:
                json.dump({"status": "ok"}, fh)
            write_record(row, status="ok")
            os.makedirs(os.path.dirname(row["out_tif"]), exist_ok=True)
            open(row["out_tif"], "wb").close()
            write_catalog(wd, [row])
            pd.DataFrame([dict(series=row["out_base"], kind="intensity", file=fig, scale_bar_um=10.0, notes="")]
                         ).to_csv(os.path.join(wd, "reports", "analysis_index.csv"), index=False)
            pd.DataFrame(columns=["png", "bar_um"]).to_csv(os.path.join(wd, "scale_bars.csv"), index=False)
            cfg = os.path.join(tmp, "pipeline.yaml")
            with open(cfg, "w", encoding="utf8") as fh:
                yaml.safe_dump({"work_dir": wd, "output_root": out, "analysis": {"output_root": ana}}, fh)
            r = subprocess.run([sys.executable, "-m", "lmproc.tools.qa_full_run", "--config", cfg], cwd=REPO,
                               capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO))
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            st = pd.read_csv(os.path.join(wd, "reports", "qa_series_status.csv"))
            self.assertEqual(st.analysis.tolist(), ["ok"])


# ---------------------------------------------------------------------------------------------------------------
class FakeLength:
    """ome.units Length stand-in: value(unit) gives None when the unit cannot be converted (as Bio-Formats does)."""

    def __init__(self, raw, um=None, raises=False):
        self.raw, self.um, self.raises = raw, um, raises

    def value(self, unit=None):
        if unit is None:
            return types.SimpleNamespace(doubleValue=lambda: self.raw)
        if self.raises:
            raise RuntimeError("no conversion")
        return None if self.um is None else types.SimpleNamespace(doubleValue=lambda: self.um)


class TestLengthUnits(unittest.TestCase):
    """B11. A length that is not convertible to micrometres is uncalibrated (None), never the raw number."""

    def test_unconvertible_unit_is_none(self):
        from lmproc.bf import length_um
        units = types.ModuleType("ome.units")
        units.UNITS = types.SimpleNamespace(MICROMETER="um")
        with mock.patch.dict(sys.modules, {"ome": types.ModuleType("ome"), "ome.units": units}):
            self.assertIsNone(length_um(None))
            self.assertEqual(length_um(FakeLength(500.0, um=0.5)), 0.5)
            self.assertIsNone(length_um(FakeLength(1.0, um=None)))             # pixel / reference-frame unit
            self.assertIsNone(length_um(FakeLength(1.0, raises=True)))

    def test_bioformats_reference_frame(self):
        why = java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import length_um, start_jvm
        start_jvm("512m")
        from java.lang import Double
        from ome.units import UNITS
        from ome.units.quantity import Length
        self.assertIsNone(length_um(Length(Double(1.0), UNITS.REFERENCEFRAME)))
        self.assertIsNone(length_um(Length(Double(1.0), UNITS.PIXEL)))
        self.assertAlmostEqual(length_um(Length(Double(500.0), UNITS.NANOMETER)), 0.5)


# ---------------------------------------------------------------------------------------------------------------
class TestStartAndConfig(unittest.TestCase):
    """C3, G4, C4, C5: refusals before the start and the report's own count."""

    def test_jvm_start_failure_is_2_with_one_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, rs, err = run_main(["--config", write_cfg(tmp)], start_jvm=RuntimeError("no JVM found"))
            self.assertEqual(code, 2)
            rs.assert_not_called()
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertIn("could not start", err)

    def test_invalid_yaml_is_2_with_one_line_naming_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "broken.yaml")
            with open(p, "w", encoding="utf8") as fh:
                fh.write("work_dir: [unclosed\nsteps: {\n")
            code, rs, err = run_main(["--config", p])
            self.assertEqual(code, 2)
            rs.assert_not_called()
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertIn(p, err)

    def test_report_counts_failed_series(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            write_catalog(cfg["work_dir"], [converted_row(cfg["output_root"])])
            s = dict(series_converted_ok=1, series_failed=2, series_not_run=0, ome_tiff_GB=0.0, png_files=0)
            with mock.patch("lmproc.report.build_reports", return_value=s):
                failed = cli.run_steps(ns(), cfg, cfg["work_dir"], ["report"], VERSIONS, lambda *x: None)
            self.assertEqual(failed.get("report"), 2)

    def test_missing_template_hint_clones_the_installed_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(cli.ConfigError) as cm:
                cli.allowed_keys(tmp)
        self.assertIn(f"git clone --branch v{lmproc.__version__} --depth 1 "
                      "https://github.com/reillyperovich/ImProc.git", str(cm.exception))

    def test_convert_header_states_the_writer_and_the_gates(self):
        from lmproc import convert as cv
        doc = " ".join(cv.__doc__.split())
        self.assertNotIn("OMETiffWriter,", doc)
        self.assertIn("written by tifffile (TiffWriter)", doc)
        self.assertIn("Recorded only, not part of 'passed'", doc)
        self.assertIn("PhysicalSizeX is read back and recorded, not compared", doc)


class TestManifestFailure(unittest.TestCase):
    """M1: a run whose manifest cannot be written is not reported as success."""

    def run_with_manifest(self, refuse: bool):
        from improc import provenance as pv
        with tempfile.TemporaryDirectory() as tmp:
            cfg = template_cfg(tmp)
            out = cfg["output_root"]

            def steps(*a, **k):                    # one step that writes one output and succeeds
                os.makedirs(out, exist_ok=True)
                with open(os.path.join(out, "table.csv"), "w", encoding="utf8") as fh:
                    fh.write("a,b\n1,2\n")
                return {}
            real = pv.write_manifest

            def write(folder, *a, **k):
                if refuse and os.path.normcase(os.path.abspath(str(folder))) == os.path.normcase(os.path.abspath(out)):
                    raise PermissionError(13, "Permission denied", os.path.join(out, pv.MANIFEST_NAME))
                return real(folder, *a, **k)
            err = io.StringIO()
            with mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: os.path.join(tmp, "improc_config")}), \
                    mock.patch("lmproc.bf.start_jvm"), \
                    mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test"}), \
                    mock.patch.object(cli, "run_steps", side_effect=steps), \
                    mock.patch.object(pv, "write_manifest", side_effect=write), \
                    contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                pv._install_cache.clear()
                code = cli.main(["--config", write_cfg(tmp, cfg), "--steps", "catalog"])
            pv._install_cache.clear()
            written = os.path.exists(os.path.join(out, pv.MANIFEST_NAME))
        return code, err.getvalue(), written

    def test_manifest_written_exit_code_0(self):
        code, err, written = self.run_with_manifest(refuse=False)
        self.assertEqual(code, 0, err)
        self.assertTrue(written)

    def test_unwritable_manifest_is_exit_code_1(self):
        code, err, written = self.run_with_manifest(refuse=True)
        self.assertEqual(code, 1, err)
        self.assertFalse(written)
        self.assertIn("run manifest(s) not written", err)


if __name__ == "__main__":
    unittest.main()
