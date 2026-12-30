# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the calibration policy of SEmProc (catalog.on_calibration_mismatch), added in 1.1.0.

Purpose
    A micrograph whose header pixel size contradicts its stored field width must not get a scale bar from
    either value unless the configuration says which one holds. Before 1.1.0 such a micrograph was flagged, its
    bar was drawn from the header value and the run ended with exit code 0. These tests fix the new behaviour:
      * default (refuse): converted without a physical pixel size, no scale bar, exit code 1, both candidate
        values kept in the catalogue, the reason in the error table;
      * field_width / pixel_size: the stated value is used, exit code 0, the decision is recorded;
      * a micrograph whose two values agree is not touched by any policy;
      * an unknown policy is refused with exit code 2 before any step runs.
Inputs
    synthetic SmartSEM-like TIFF files written by emproc/sem/synthetic.py (no microscope data)
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import tempfile
import unittest
from pathlib import Path

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402  (in the package since 1.2.0; was tests/emproc/sem/synth.py)

from emproc.sem import fields  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

WIDE = {"AP_WIDTH": "8.000 µm", "AP_HEIGHT": "6.400 µm"}        # the synthetic header says 12.5 nm x COLS = 4 um: twice too narrow


def norm(overrides=None):
    path = Path(tempfile.mkdtemp(prefix="semproc_test_")) / "a.tif"         # rule: nothing is deleted
    synth.write_zeiss(path, tag=synth.czsem_bytes(overrides=overrides))
    from emproc.sem import zeiss
    r = zeiss.read_zeiss(path)
    return fields.normalise("zeiss", {e["key"]: e["raw"] for e in r["entries"]}, synth.ROWS, synth.COLS)[0]


class PolicyFunction(unittest.TestCase):
    def test_both_candidate_values_are_kept(self):
        v = norm(WIDE)
        self.assertEqual(v["calibration_check"], "mismatch")
        self.assertEqual(v["pixel_size_header_nm"], 12.5)
        self.assertAlmostEqual(v["pixel_size_field_width_nm"], 8000.0 / synth.COLS)
        self.assertEqual(v["calibration_decision"], "vendor")               # nothing decided before the policy

    def test_refuse_removes_the_pixel_size_and_gives_the_reason(self):
        v = norm(WIDE)
        msg = fields.apply_calibration_policy(v, "refuse")
        self.assertIsNone(v["pixel_size_x_nm"])
        self.assertIsNone(v["pixel_size_y_nm"])
        self.assertEqual(v["calibration_decision"], "refused_mismatch")
        self.assertEqual(v["pixel_size_header_nm"], 12.5)                   # still on record
        self.assertIn("treated as uncalibrated", msg)
        self.assertIn("on_calibration_mismatch", msg)

    def test_field_width_uses_the_width(self):
        v = norm(WIDE)
        self.assertIsNone(fields.apply_calibration_policy(v, "field_width"))
        self.assertAlmostEqual(v["pixel_size_x_nm"], 8000.0 / synth.COLS)
        self.assertEqual(v["pixel_size_y_nm"], v["pixel_size_x_nm"])
        self.assertEqual(v["calibration_decision"], "field_width")

    def test_pixel_size_keeps_the_header_value(self):
        v = norm(WIDE)
        self.assertIsNone(fields.apply_calibration_policy(v, "pixel_size"))
        self.assertEqual(v["pixel_size_x_nm"], 12.5)
        self.assertEqual(v["calibration_decision"], "pixel_size_accepted")

    def test_agreeing_values_are_never_touched(self):
        for policy in fields.CALIBRATION_POLICIES:
            v = norm()
            self.assertEqual(v["calibration_check"], "ok")
            self.assertIsNone(fields.apply_calibration_policy(v, policy))
            self.assertEqual((v["pixel_size_x_nm"], v["calibration_decision"]), (12.5, "vendor"))

    def test_unknown_policy_is_an_error(self):
        with self.assertRaises(ValueError):
            fields.apply_calibration_policy(norm(WIDE), "guess")


class PolicyInThePipeline(unittest.TestCase):
    def run_all(self, **catalog):
        base = Path(tempfile.mkdtemp(prefix="semproc_test_"))
        src, work = base / "source", base / "work"
        synth.write_zeiss(src / "agrees.tif")
        synth.write_zeiss(src / "contradicts.tif", frame=synth.content(seed=3), tag=synth.czsem_bytes(overrides=WIDE))
        sections = {"catalog": catalog} if catalog else {}
        cfg = H.write_config(base / "pipeline.yaml", [src], work, **sections)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        micro = {Path(r["file"]).name: r for r in read_csv(work / "catalog" / "micrographs.csv")} if (work / "catalog").is_dir() else {}
        return code, out + err, work, micro

    def tables(self, work, micro):
        conv = {r["id"]: r for r in read_csv(work / "convert" / "conversion.csv")}
        bars = {r["id"]: r for r in read_csv(work / "render" / "scale_bars.csv")}
        return ({n: conv[m["id"]] for n, m in micro.items()}, {n: bars[m["id"]] for n, m in micro.items()})

    def test_default_refuses_no_bar_and_exit_code_1(self):
        code, text, work, micro = self.run_all()
        self.assertEqual(code, 1, text)
        conv, bars = self.tables(work, micro)
        bad, good = "contradicts.tif", "agrees.tif"
        self.assertEqual((micro[bad]["pixel_size_x_nm"], micro[bad]["calibration_decision"]), ("", "refused_mismatch"))
        self.assertEqual(float(micro[bad]["pixel_size_header_nm"]), 12.5)
        self.assertIn("pixel_size_x_nm", micro[bad]["missing_fields"])
        # the pixels are not in doubt: the file is still converted and verified, only without calibration
        self.assertEqual((conv[bad]["status"], conv[bad]["pixel_match"], conv[bad]["calibration"]), ("ok", "true", "refused_mismatch"))
        self.assertEqual(conv[bad]["physical_size_x_um"], "")
        self.assertEqual(bars[bad]["drawn"], "false")
        self.assertIn("disagree", bars[bad]["reason"])
        # the micrograph whose values agree is unaffected
        self.assertEqual((conv[good]["calibration"], bars[good]["drawn"]), ("vendor", "true"))
        errors = read_csv(work / "catalog" / "errors.csv")
        self.assertEqual(len(errors), 1)
        self.assertIn("treated as uncalibrated", errors[0]["message"])
        self.assertIn("treated as uncalibrated (no scale bar) | 1 |", (work / "report" / "summary.md").read_text(encoding="utf-8"))

    def test_field_width_is_used_when_the_configuration_says_so(self):
        code, text, work, micro = self.run_all(on_calibration_mismatch="field_width")
        self.assertEqual(code, 0, text)
        conv, bars = self.tables(work, micro)
        bad = "contradicts.tif"
        self.assertAlmostEqual(float(conv[bad]["physical_size_x_um"]), 8.0 / synth.COLS)
        self.assertEqual((conv[bad]["calibration"], conv[bad]["physical_match"], bars[bad]["drawn"]), ("field_width", "true", "true"))
        self.assertIn("taken from the field width", (work / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_header_value_is_used_when_the_configuration_says_so(self):
        code, text, work, micro = self.run_all(on_calibration_mismatch="pixel_size")
        self.assertEqual(code, 0, text)
        conv, bars = self.tables(work, micro)
        bad = "contradicts.tif"
        self.assertAlmostEqual(float(conv[bad]["physical_size_x_um"]), 0.0125)
        self.assertEqual((conv[bad]["calibration"], bars[bad]["drawn"]), ("pixel_size_accepted", "true"))

    def test_unknown_policy_is_refused_before_any_step(self):
        code, text, work, _micro = self.run_all(on_calibration_mismatch="guess")
        self.assertEqual(code, 2, text)
        self.assertFalse(work.exists())


if __name__ == "__main__":
    unittest.main()
