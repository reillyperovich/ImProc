# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of emproc.sem.tools.calibration_agreement, the measurement tool of the SEmProc calibration cross-check.

Purpose
    * Each exit code: 0 every micrograph compared within the tolerance; 1 a mismatch, or nothing compared;
      2 wrong input (a catalogue that is missing, lacks a column, was written before the scaling of
      ap_pixel_size, holds a number that is not one or a scaling text that is not understood; a tolerance outside
      0 < v < 1; --out inside the code repository).
    * The relative difference is the one the catalogue computes (emproc.sem.fields.normalise), on a real
      catalogue of synthetic micrographs, the public case of paper/README.md included (512 columns, 5.825 nm in
      the header, a field width of 5.965 um): scaled it agrees, as stored it would not.
    * The summary and the printed lines hold counts, column counts, tolerances and the largest relative
      difference only: no file name, id, instrument, serial number or value of a pixel size or a field width.
    * A micrograph that occurs again (same SHA-256 in another catalogue, second file of a paired Hitachi twin) is
      listed in the table and counted once in the summary.
    * An earlier output is moved to _superseded/, never overwritten.
    * --identical-bytes is accepted and changes nothing; an unknown value of IMPROC_IDENTICAL_BYTES is exit code 2.
Inputs
    synthetic micrographs.csv tables written with the columns of emproc.sem.fields.MICROGRAPH_COLUMNS, and a
    catalogue made by `python -m emproc.sem --steps catalog` from the synthetic files of tests/emproc/sem/synth.py
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

try:
    from . import _helpers as H, synth
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore
    import synth  # type: ignore

from emproc.sem import fields  # noqa: E402
from emproc.sem.tables import read_csv, write_csv  # noqa: E402
from emproc.sem.tools import calibration_agreement as CA  # noqa: E402

# Distinctive texts and values: none may appear in the summary or the printed lines.
SECRET_TEXTS = ("secret_plate_07", "M99901", "MODEL-QX", "SN-424242", "private_folder")
PUBLIC_CASE = {"AP_PIXEL_SIZE": "5.825 nm", "AP_WIDTH": "5.965 µm", "AP_HEIGHT": "2.982 µm",
               "DP_IMAGE_STORE": "512 * 256"}


def row(id_, **values) -> dict:
    """One micrographs.csv row with every column, blank unless given."""
    r = {c: None for c in fields.MICROGRAPH_COLUMNS}
    r.update(id=id_, vendor="zeiss", file=f"private_folder/secret_plate_07_{id_}.tif", sha256=f"sha-{id_}",
             instrument="MODEL-QX", serial="SN-424242", serial_raw="MODEL-QX-SN-424242", status="ok",
             rows=256, cols=512)
    r.update(values)
    return r


def public_case(id_="M99901", **kw) -> dict:
    """The public micrograph as the catalogue writes it after the scaling (11.65 nm from 5.825 nm x 1024 / 512)."""
    values = dict(pixel_size_source_key="ap_pixel_size", pixel_size_header_nm=11.65,
                  pixel_size_scaling="ap_pixel_size x 1024 / 512", field_width_um=5.965, field_height_um=2.982)
    return row(id_, **{**values, **kw})


def image_key(id_, cols=1024, rows_=768, px=12.5, width=12.8, height=9.6, **kw) -> dict:
    return row(id_, cols=cols, rows=rows_, pixel_size_source_key="ap_image_pixel_size", pixel_size_header_nm=px,
               field_width_um=width, field_height_um=height, **kw)


def hitachi(id_, px=12.5, fov=4.0, cols=320, **kw) -> dict:
    return row(id_, vendor="hitachi", cols=cols, rows=240, pixel_size_source_key="PixelSize",
               pixel_size_header_nm=px, field_width_um=fov, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="semproc_calib_"))            # rule: nothing is deleted
        self.out = self.base / "out"

    def table(self, name, rows, columns=None) -> Path:
        """A micrographs.csv with `columns` (default: the catalogue's); cells of other columns are left out."""
        columns = columns or fields.MICROGRAPH_COLUMNS
        return write_csv(self.base / name / "micrographs.csv", [{k: r.get(k) for k in columns} for r in rows],
                         columns)

    def run_tool(self, *catalogues, extra=()) -> tuple[int, str, str]:
        args = [a for c in catalogues for a in ("--catalog", str(c))] + ["--out", str(self.out), *extra]
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = CA.main(args)
        return code, o.getvalue(), e.getvalue()

    def summary(self) -> dict:
        return json.loads((self.out / "calibration_agreement_summary.json").read_text(encoding="utf-8"))

    def per_micrograph(self) -> dict:
        return {r["id"]: r for r in read_csv(self.out / "calibration_agreement.csv")}


class ExitCodes(Base):
    def test_0_when_every_compared_micrograph_agrees(self):
        cat = self.table("a", [public_case(), image_key("M2"), hitachi("M3"),
                               image_key("M4", width=None, height=None),            # not_checked
                               row("M5", status="failed")])                          # not_read
        code, out, err = self.run_tool(cat)
        self.assertEqual(code, 0, out + err)
        self.assertIn("AGREE: all 3 micrographs compared are within 0.005", out)
        t = self.per_micrograph()
        self.assertEqual({k: t[k]["outcome"] for k in t},
                         {"M99901": "ok", "M2": "ok", "M3": "ok", "M4": "not_checked", "M5": "not_read"})
        self.assertEqual((t["M4"]["reason"], t["M5"]["reason"]),
                         ("no stored field width or height", "catalogue status failed"))

    def test_1_on_a_mismatch(self):
        cat = self.table("a", [public_case(), image_key("M2", width=13.2)])        # 3.1 % apart
        code, out, err = self.run_tool(cat)
        self.assertEqual(code, 1, out + err)
        self.assertIn("MISMATCH: 1 of 2 micrographs compared differ by more than 0.005", out)
        self.assertEqual(self.per_micrograph()["M2"]["outcome"], "mismatch")

    def test_tolerance_decides_as_the_catalogue_does(self):
        cat = self.table("a", [image_key("M2", width=13.2)])
        self.assertEqual(self.run_tool(cat, extra=("--tolerance", "0.05"))[0], 0)
        self.assertEqual(self.run_tool(cat, extra=("--tolerance", "0.01"))[0], 1)

    def test_1_when_nothing_was_measured(self):
        for rows in ([image_key("M4", width=None, height=None)], [row("M5", status="failed")],
                     [row("M6", pixel_size_source_key="", field_width_um=4.0)], []):
            with self.subTest(rows=[r["id"] for r in rows]):
                code, out, err = self.run_tool(self.table(f"n{len(rows)}{rows[0]['id'] if rows else ''}", rows))
                self.assertEqual(code, 1, out + err)
                self.assertIn("NOT VERIFIED", out)

    def test_2_on_wrong_input(self):
        old_columns = [c for c in fields.MICROGRAPH_COLUMNS if c != "pixel_size_scaling"]
        cases = {
            "missing file": (self.base / "nowhere" / "micrographs.csv", (), "cannot read"),
            "1.1.0 catalogue": (self.table("old", [row("M1")], old_columns), (),
                                "a catalogue written before the scaling of ap_pixel_size: run catalog again"),
            "not a catalogue": (self.table("z", [row("M1")], ["something_else"]), (), "lacks the column(s)"),
            "not a number": (self.table("t", [public_case(field_width_um="5.965 um")]), (),
                             "column field_width_um holds '5.965 um', which is not a number"),
            "scaling text": (self.table("s", [public_case(pixel_size_scaling="doubled")]), (),
                             "column pixel_size_scaling holds 'doubled'"),
            "tolerance 0": (self.table("u", [public_case()]), ("--tolerance", "0"), "--tolerance"),
            "tolerance 1": (self.table("v", [public_case()]), ("--tolerance", "1"), "--tolerance"),
            "tolerance text": (self.table("w", [public_case()]), ("--tolerances", "0.5 %"), "--tolerance"),
        }
        for name, (cat, extra, message) in cases.items():
            with self.subTest(case=name):
                code, out, err = self.run_tool(cat, extra=extra)
                self.assertEqual(code, 2, out + err)
                self.assertIn(message, err)
                self.assertFalse((self.out / "calibration_agreement.csv").exists())

    def test_2_for_out_inside_the_repository_and_for_a_wrong_command_line(self):
        cat = self.table("a", [public_case()])
        inside = H.ROOT / "tests" / "_not_written_calibration_agreement"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as e:
            self.assertEqual(CA.main(["--catalog", str(cat), "--out", str(inside)]), 2)
            self.assertEqual(CA.main(["--catalog", str(cat)]), 2)                  # --out missing
        self.assertIn("inside the code repository", e.getvalue())
        self.assertFalse(inside.exists())


class Measurement(Base):
    def test_public_case_agrees_only_after_the_scaling(self):
        code, out, err = self.run_tool(self.table("a", [public_case()]))
        self.assertEqual(code, 0, out + err)
        r = self.per_micrograph()["M99901"]
        self.assertEqual((r["scaled"], r["pixel_size_source_key"]), ("true", "ap_pixel_size"))
        self.assertAlmostEqual(float(r["pixel_size_as_stored_nm"]), 5.825, places=6)     # table: 10 digits
        self.assertAlmostEqual(float(r["pixel_size_field_width_nm"]), 5965.0 / 512, places=6)
        self.assertLess(float(r["relative_difference"]), 0.0005)
        self.assertAlmostEqual(float(r["relative_difference_unscaled"]), 0.5, places=3)
        s = self.summary()["groups"][0]
        self.assertEqual((s["scaled"], s["columns"], s["compared"], s["within_tolerance_without_scaling"]),
                         (True, 512, 1, 0))
        self.assertIn("within 0.005 without the scaling: 0 of 1", out)

    def test_same_difference_as_the_catalogue_on_a_real_catalogue(self):
        src, work = self.base / "source", self.base / "work"
        H.build_tree(src)                                     # SmartSEM, a copy, a stack, Hitachi twins
        synth.write_zeiss(src / "public_case.tif", frame=synth.content(rows=256, cols=512),
                          tag=synth.czsem_bytes(overrides=PUBLIC_CASE, drop=("AP_IMAGE_PIXEL_SIZE",)))
        cfg = H.write_config(self.base / "pipeline.yaml", [src], work)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)
        micro = work / "catalog" / "micrographs.csv"
        code, out, err = self.run_tool(micro)
        self.assertEqual(code, 0, out + err)
        cat = {r["id"]: r for r in read_csv(micro)}
        mine = self.per_micrograph()
        self.assertEqual(set(mine), set(cat))
        compared = 0
        for id_, r in mine.items():
            c = cat[id_]
            if c["calibration_rel_diff"]:
                compared += 1
                self.assertAlmostEqual(float(r["relative_difference"]), float(c["calibration_rel_diff"]), places=12)
                self.assertEqual(r["outcome"], c["calibration_check"])
            else:
                self.assertIn(r["outcome"], ("not_checked", "not_read"))
        self.assertGreaterEqual(compared, 4)
        scaled = [g for g in self.summary()["groups"] if g["scaled"]]
        self.assertEqual([(g["family"], g["columns"], g["compared"], g["within_tolerance_without_scaling"])
                          for g in scaled], [("zeiss", 512, 1, 0)])
        twins = [r for r in mine.values() if r["not_in_summary_because"].startswith("paired twin of ")]
        self.assertEqual(len(twins), 2)                       # two Hitachi pairs, the second file of each
        self.assertEqual(sum(g["micrographs"] for g in self.summary()["groups"]), len(mine) - 2)


class CountedOnce(Base):
    def test_same_file_in_two_catalogues_and_twins(self):
        a = self.table("a", [public_case(), hitachi("M3", twin_of="M4"), hitachi("M4", twin_of="M3")])
        b = self.table("b", [public_case(), image_key("M2")])          # the same public file again
        code, out, err = self.run_tool(a, b)
        self.assertEqual(code, 0, out + err)
        rows = read_csv(self.out / "calibration_agreement.csv")
        self.assertEqual(len(rows), 5)
        self.assertEqual(sorted((r["catalogue"], r["id"], r["not_in_summary_because"]) for r in rows
                                if r["in_summary"] == "false"),
                         [("1", "M4", "paired twin of M3"), ("2", "M99901", "same file as an earlier row")])
        self.assertEqual(sum(g["micrographs"] for g in self.summary()["groups"]), 3)
        self.assertIn("counted once: 2 of 5 rows", out)


class NothingPrivateInTheSummary(Base):
    def test_summary_and_printed_lines_hold_no_name_and_no_value(self):
        rows = [public_case(), image_key("M2", px=7.0, width=7.168, height=5.376),
                hitachi("M3", px=3.33, fov=1.0657), image_key("M7", width=13.2)]
        code, out, err = self.run_tool(self.table("a", rows))
        self.assertEqual(code, 1, out + err)
        js = (self.out / "calibration_agreement_summary.json").read_text(encoding="utf-8")
        values = {str(v) for r in rows for k, v in r.items()
                  if k in ("pixel_size_header_nm", "field_width_um", "field_height_um") and v is not None}
        values |= {"5.825", "11.65", "7.168", "3.33", "1.0657", "13.2"}
        for text in (out, js):
            for secret in SECRET_TEXTS + ("M2", "M3", "M7", ".tif"):
                self.assertNotIn(secret, text)
            for v in values:
                self.assertIsNone(re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", text), v)
        doc = json.loads(js)
        allowed = {"family", "pixel_size_source_key", "scaled", "columns", "micrographs", "compared", "outcomes",
                   "tolerance", "largest_relative_difference", "above", "within_tolerance_without_scaling"}
        for g in doc["groups"]:
            self.assertLessEqual(set(g), allowed)
            self.assertIn(g["family"], ("zeiss", "hitachi"))
            self.assertIn(g["pixel_size_source_key"], ("ap_pixel_size", "ap_image_pixel_size", "PixelSize"))
            self.assertLess(g["largest_relative_difference"], 1)
        self.assertIn("one public 512-column micrograph", doc["scaled_value_rests_on"])


class Superseded(Base):
    def test_earlier_output_is_moved_aside(self):
        cat = self.table("a", [public_case()])
        self.assertEqual(self.run_tool(cat)[0], 0)
        first = (self.out / "calibration_agreement.csv").read_bytes()
        self.assertEqual(self.run_tool(cat)[0], 0)
        kept = sorted(p.name for p in (self.out / "_superseded").iterdir())
        self.assertEqual(len(kept), 2)
        self.assertTrue(any(n.endswith("__calibration_agreement.csv") for n in kept))
        self.assertEqual((self.out / "calibration_agreement.csv").read_bytes(), first)   # same input, same bytes


class IdenticalBytesSwitch(Base):
    """--identical-bytes is accepted, as on every command line of the toolkit, and changes nothing here; an unknown
    value of IMPROC_IDENTICAL_BYTES is refused with exit code 2 before anything is written."""

    def setUp(self):
        super().setUp()
        import os
        from improc import provenance as pv
        self.env, self.name = os.environ, pv.ENV_IDENTICAL_BYTES
        self.saved = os.environ.pop(self.name, None)

    def tearDown(self):
        self.env.pop(self.name, None)
        if self.saved is not None:
            self.env[self.name] = self.saved

    def test_option_is_accepted_and_changes_nothing(self):
        cat = self.table("a", [public_case()])
        self.assertEqual(self.run_tool(cat)[0], 0)
        first = (self.out / "calibration_agreement.csv").read_bytes()
        code, out, err = self.run_tool(cat, extra=("--identical-bytes",))
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.out / "calibration_agreement.csv").read_bytes(), first)

    def test_unknown_value_is_refused(self):
        self.env[self.name] = "yes"
        code, out, err = self.run_tool(self.table("a", [public_case()]))
        self.assertEqual(code, 2, out + err)
        self.assertIn(self.name, err)
        self.assertFalse(self.out.exists())


class CommandLine(unittest.TestCase):
    def test_module_runs_as_a_command(self):
        import subprocess
        import sys
        p = subprocess.run([sys.executable, "-m", "emproc.sem.tools.calibration_agreement", "--help"],
                           cwd=str(H.ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--catalog", p.stdout)


if __name__ == "__main__":
    unittest.main()
