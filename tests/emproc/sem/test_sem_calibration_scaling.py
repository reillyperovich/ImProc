# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the calibration tolerance setting and of the ap_pixel_size scaling of SEmProc (changed after 1.1.0,
planned as 1.2.0).

Purpose
    * catalog.calibration_tolerance (default 0.005 = 0.5 %) decides between ok and mismatch, is written to the
      column calibration_tolerance of micrographs.csv and to report/run_info.json, and is named in the report;
      a value outside 0 < v <= 0.1 (since 1.4.1; 0 < v < 1 before) is refused with exit code 2.
    * SmartSEM defines "Pixel Size" (ap_pixel_size) for a 1024-pixel raster. When "Image Pixel Size"
      (ap_image_pixel_size) is absent, the pixel of the stored image is ap_pixel_size x 1024 / columns. The case
      recorded in paper/README.md is used with its literal numbers (512 columns, 5.825 nm in the header, field
      width 5.965 um): it must give 11.65 nm and the check ok. A test whose field width were computed from the
      scaled value would pass with either direction of the ratio; the opposite ratio gives 2.9125 nm and a
      mismatch here. A 2048-column frame gets half the key's value.
    * Unchanged from 1.1.0: ap_image_pixel_size and the Hitachi PixelSize are used as stored on any frame width;
      a 1024-column frame with only ap_pixel_size keeps the key's value; a micrograph without any second value
      stays not_checked even when a data bar is present (no data-bar cross-check: it would need text
      recognition, which is not a dependency). Since 1.4.1 the fourth unnamed value of the tag is such a second
      value; see test_sem_pixel_size_checks.py.
Inputs
    synthetic SmartSEM-like TIFF files and Hitachi sidecars written by emproc/sem/synthetic.py
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import tempfile
import unittest
from pathlib import Path

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402  (in the package since 1.2.0; was tests/emproc/sem/synth.py)

from emproc.sem import fields, hitachi, zeiss  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

# The public case of paper/README.md, as numbers written in the header (not derived here).
PUBLIC_CASE = {"AP_PIXEL_SIZE": "5.825 nm", "AP_WIDTH": "5.965 µm", "AP_HEIGHT": "2.982 µm",
               "DP_IMAGE_STORE": "512 * 256"}
NOT_THE_IMAGE_KEY = ("AP_IMAGE_PIXEL_SIZE",)


def zeiss_values(overrides=None, drop=()) -> dict:
    """Vendor key -> raw value of a synthetic SmartSEM header, read back by the Zeiss reader."""
    path = Path(tempfile.mkdtemp(prefix="semproc_test_")) / "a.tif"          # rule: nothing is deleted
    synth.write_zeiss(path, frame=synth.content(rows=8, cols=8), tag=synth.czsem_bytes(overrides=overrides, drop=drop))
    return {e["key"]: e["raw"] for e in zeiss.read_zeiss(path)["entries"]}


class ApPixelSizeScaling(unittest.TestCase):
    def test_public_case_512_columns(self):
        v, _m = fields.normalise("zeiss", zeiss_values(PUBLIC_CASE, NOT_THE_IMAGE_KEY), rows=256, cols=512)
        self.assertEqual(v["pixel_size_source_key"], "ap_pixel_size")
        self.assertAlmostEqual(v["pixel_size_x_nm"], 11.65, places=9)
        self.assertEqual(v["pixel_size_y_nm"], v["pixel_size_x_nm"])
        self.assertEqual(v["pixel_size_scaling"], "ap_pixel_size x 1024 / 512")
        self.assertEqual(v["calibration_check"], "ok")
        self.assertLess(v["calibration_rel_diff"], 0.0005)
        self.assertAlmostEqual(v["pixel_size_header_nm"], 11.65, places=9)
        self.assertAlmostEqual(v["pixel_size_field_width_nm"], 5965.0 / 512, places=9)

    def test_2048_columns_gets_half_the_key(self):
        case = {"AP_PIXEL_SIZE": "12.50 nm", "AP_WIDTH": "12.80 µm", "AP_HEIGHT": "9.600 µm",
                "DP_IMAGE_STORE": "2048 * 1536"}
        v, _m = fields.normalise("zeiss", zeiss_values(case, NOT_THE_IMAGE_KEY), rows=1536, cols=2048)
        self.assertAlmostEqual(v["pixel_size_x_nm"], 6.25, places=9)
        self.assertEqual(v["pixel_size_scaling"], "ap_pixel_size x 1024 / 2048")
        self.assertEqual(v["calibration_check"], "ok")

    def test_1024_columns_keeps_the_key(self):
        case = {"AP_PIXEL_SIZE": "12.50 nm", "AP_WIDTH": "12.80 µm", "AP_HEIGHT": "9.600 µm",
                "DP_IMAGE_STORE": "1024 * 768"}
        v, _m = fields.normalise("zeiss", zeiss_values(case, NOT_THE_IMAGE_KEY), rows=768, cols=1024)
        self.assertEqual(v["pixel_size_x_nm"], 12.5)
        self.assertEqual(v["pixel_size_scaling"], "ap_pixel_size x 1024 / 1024")
        self.assertEqual(v["calibration_check"], "ok")

    def test_image_pixel_size_is_never_scaled(self):
        for cols in (320, 512, 2048):
            with self.subTest(cols=cols):
                v, _m = fields.normalise("zeiss", zeiss_values(), rows=synth.ROWS, cols=cols)
                self.assertEqual((v["pixel_size_source_key"], v["pixel_size_x_nm"]), ("ap_image_pixel_size", 12.5))
                self.assertIsNone(v["pixel_size_scaling"])

    def test_hitachi_pixel_size_is_never_scaled(self):
        entries, _anomalies = hitachi.parse_sidecar_text(synth.sidecar_text("x.tif"))
        v, _m = fields.normalise("hitachi", hitachi.entry_map(entries), rows=synth.ROWS, cols=512)
        self.assertEqual(v["pixel_size_x_nm"], 12.5)
        self.assertIsNone(v["pixel_size_scaling"])


class Tolerance(unittest.TestCase):
    MISMATCH_2_4_PERCENT = {"AP_WIDTH": "4.100 µm"}      # 320 x 12.5 nm = 4.000 um: 2.4 % apart

    def test_default_and_set_tolerance(self):
        vals = zeiss_values(self.MISMATCH_2_4_PERCENT)
        v, _m = fields.normalise("zeiss", vals, synth.ROWS, synth.COLS)
        self.assertEqual((v["calibration_check"], v["calibration_tolerance"]), ("mismatch", 0.005))
        v, _m = fields.normalise("zeiss", vals, synth.ROWS, synth.COLS, tolerance=0.03)
        self.assertEqual((v["calibration_check"], v["calibration_tolerance"]), ("ok", 0.03))
        v, _m = fields.normalise("zeiss", zeiss_values(), synth.ROWS, synth.COLS, tolerance=0.001)
        self.assertEqual(v["calibration_check"], "ok")                     # exact agreement stays ok

    def run_all(self, catalog=None, files=None):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src, work = base / "source", base / "work"
        for name, tag in (files or {"wide.tif": synth.czsem_bytes(overrides=self.MISMATCH_2_4_PERCENT)}).items():
            synth.write_zeiss(src / name, tag=tag[0] if isinstance(tag, tuple) else tag,
                              frame=tag[1] if isinstance(tag, tuple) else None)
        cfg = H.write_config(base / "pipeline.yaml", [src], work, **({"catalog": catalog} if catalog else {}))
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        micro = {Path(r["file"]).name: r for r in read_csv(work / "catalog" / "micrographs.csv")} \
            if (work / "catalog" / "micrographs.csv").is_file() else {}
        return code, out + err, work, micro

    def test_setting_is_honoured_and_recorded(self):
        code, text, work, micro = self.run_all({"calibration_tolerance": 0.03})
        self.assertEqual(code, 0, text)
        row = micro["wide.tif"]
        self.assertEqual((row["calibration_check"], row["calibration_tolerance"], row["calibration_decision"]),
                         ("ok", "0.03", "vendor"))
        info = json.loads((work / "report" / "run_info.json").read_text(encoding="utf-8"))
        self.assertEqual((info["calibration_tolerance"], info["on_calibration_mismatch"]), (0.03, "refuse"))
        self.assertIn("pixel size and field width disagree (> 3 %) | 0 |",
                      (work / "report" / "summary.md").read_text(encoding="utf-8"))

    def test_default_is_recorded_and_unchanged(self):
        code, text, work, micro = self.run_all()
        self.assertEqual(code, 1, text)                                      # 1.1.0: refuse, exit code 1
        row = micro["wide.tif"]
        self.assertEqual((row["calibration_check"], row["calibration_tolerance"], row["calibration_decision"]),
                         ("mismatch", "0.005", "refused_mismatch"))
        info = json.loads((work / "report" / "run_info.json").read_text(encoding="utf-8"))
        self.assertEqual(info["calibration_tolerance"], 0.005)
        self.assertIn("pixel size and field width disagree (> 0.5 %) | 1 |",
                      (work / "report" / "summary.md").read_text(encoding="utf-8"))

    def test_public_case_in_the_pipeline(self):
        files = {"public_case.tif": (synth.czsem_bytes(overrides=PUBLIC_CASE, drop=NOT_THE_IMAGE_KEY),
                                     synth.content(rows=256, cols=512))}
        code, text, _work, micro = self.run_all(files=files)
        self.assertEqual(code, 0, text)                                      # 1.1.0: mismatch, refused, exit code 1
        row = micro["public_case.tif"]
        self.assertEqual((row["calibration_check"], row["pixel_size_scaling"], row["calibration_decision"]),
                         ("ok", "ap_pixel_size x 1024 / 512", "vendor"))
        self.assertAlmostEqual(float(row["pixel_size_x_nm"]), 11.65, places=6)

    def test_values_outside_0_and_a_tenth_are_refused(self):
        for bad in (0, 0.5, 1, -0.01, 1.5, "0.5 %", True):               # 0.5 (meant as 0.5 %) let a factor of 2 pass
            with self.subTest(value=bad):
                code, text, _work, micro = self.run_all({"calibration_tolerance": bad})
                self.assertEqual(code, 2, text)
                self.assertIn("'catalog.calibration_tolerance' must be a number between 0 and 0.1", text)
                self.assertEqual(micro, {})


class NoSecondValue(unittest.TestCase):
    def test_no_second_value_stays_not_checked_with_a_data_bar(self):
        frame = synth.add_smartsem_zone(synth.content(seed=4), 200, 40)
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src, work = base / "source", base / "work"
        synth.write_zeiss(src / "bar.tif", frame=frame,
                          tag=synth.czsem_bytes(drop=("AP_WIDTH", "AP_HEIGHT", "AP_PIXEL_SIZE"), unnamed=("0", "0", "0", "0", "0")))
        cfg = H.write_config(base / "pipeline.yaml", [src], work)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)
        row = read_csv(work / "catalog" / "micrographs.csv")[0]
        self.assertEqual(row["databar_present"], "true")
        self.assertEqual((row["calibration_check"], row["pixel_size_x_nm"]), ("not_checked", "12.5"))


if __name__ == "__main__":
    unittest.main()
