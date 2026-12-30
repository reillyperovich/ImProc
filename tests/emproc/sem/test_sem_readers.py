# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_readers.py -- unit conversion, the Zeiss CZ_SEM reader, the Hitachi sidecar
reader and the normalisation to core fields, on synthetic files.

Covered
    * units: micro sign variants, Volt, nA/pA, mbar, 'K X', degree Celsius; unknown units refused;
    * Zeiss: synthetic tag bytes are accepted by tifffile.sem_metadata; both parsers run; values keep
      their unit text ('1.00 K X'); a key tifffile misreads (upper-case label line) is recovered and
      reported; the raw parser alone is used when tifffile's parser fails; normalised values and
      unit conversions; 'Label: value' dates; cryo and landing-energy rules; unit_unknown; a missing
      pixel size is never replaced by a value from the magnification; calibration mismatch flag;
      'Serial No.' split at the last '-' with the verbatim value in serial_raw;
    * Hitachi: UTF-16 BOM, UTF-8 and cp1252 sidecars; disallowed encoding refused; split at the first
      '=' only (Condition keeps its '='); Greek mu in FOV; high vacuum (blank) and variable pressure;
      documented units; undocumented units -> unit_unknown; MM/DD/YYYY date; repeated keys and missing
      image reported.
How to run (repository root)
    python -m unittest discover -s tests/emproc/sem -t tests/emproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from . import _helpers as H
except ImportError:                                   # run with -s tests/emproc/sem and no -t
    import _helpers as H  # type: ignore

import tifffile  # noqa: E402

from emproc.sem import fields, hitachi, units, zeiss  # noqa: E402

synth = H.synth


class TestUnits(unittest.TestCase):
    def test_lengths_and_micro_variants(self):
        for mu in ("um", "\u00b5m", "\u03bcm"):
            self.assertEqual(units.convert("2.233", mu, "length", "nm"), 2233.0)
        self.assertEqual(units.convert("5.7", "mm", "length", "um"), 5700.0)
        self.assertEqual(units.convert("342354.", "nm", "length", "nm"), 342354.0)

    def test_other_quantities(self):
        self.assertEqual(units.convert("10000", "Volt", "voltage", "kV"), 10.0)
        self.assertEqual(units.convert("3.8", "nA", "current", "A"), 3.8e-9)
        self.assertEqual(units.convert("250.0", "pA", "current", "A"), 2.5e-10)
        self.assertEqual(units.convert("1.5", "mbar", "pressure", "Pa"), 150.0)
        self.assertEqual(units.convert("1.00", "K X", "magnification", "X"), 1000.0)
        self.assertEqual(units.convert("-20.5", "\u00b0C", "temperature", "C"), -20.5)
        self.assertEqual(units.convert("2.000000e+03", "ns", "time", "ns"), 2000.0)

    def test_unknown_unit_refused(self):
        with self.assertRaises(units.UnknownUnit):
            units.convert("5", "furlong", "length", "mm")
        with self.assertRaises(units.UnknownUnit):
            units.convert("5", "", "length", "mm")
        with self.assertRaises(ValueError):
            units.convert("abc", "mm", "length", "mm")


class TestZeiss(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _read(self, **kw):
        p = synth.write_zeiss(self.dir / "z.tif", tag=synth.czsem_bytes(**kw))
        return p, zeiss.read_zeiss(p)

    def test_tifffile_accepts_synthetic_tag(self):
        p = synth.write_zeiss(self.dir / "z.tif")
        with tifffile.TiffFile(p) as tif:
            self.assertTrue(tif.is_sem)
            md = tif.sem_metadata
        self.assertEqual(md["ap_wd"], ("WD", 5.1, "mm"))
        self.assertEqual(md["ap_date"], ("Date", "03 Feb 2021"))
        self.assertTrue(zeiss.has_cz_sem(p))

    def test_both_parsers_and_raw_values(self):
        _p, r = self._read()
        self.assertEqual(r["parser"], "tifffile+raw")
        em = zeiss.entry_map(r["entries"])
        self.assertEqual(len(em), len(synth.ZEISS_ENTRIES))
        self.assertEqual(em["ap_mag"]["raw"], "1.00 K X")
        self.assertEqual((em["ap_mag"]["number"], em["ap_mag"]["unit"]), ("1.00", "K X"))
        self.assertEqual(em["ap_width"]["unit"], "\u00b5m")
        self.assertEqual(em["dp_image_store"]["number"], None)          # '320 * 256' is text
        self.assertEqual(em["ap_time"]["raw"], "09:08:07")
        self.assertEqual(r["unnamed"], synth.UNNAMED)
        self.assertIn("ap_test_1_8v", em)                               # recovered by the raw parser
        self.assertIn("key ap_test_1_8v found by the raw parser only", r["anomalies"])

    def test_raw_fallback_when_tifffile_fails(self):
        def boom(self):
            raise ValueError("synthetic failure")
        p = synth.write_zeiss(self.dir / "z.tif")
        with mock.patch.object(tifffile.TiffFile, "sem_metadata", property(boom)):
            r = zeiss.read_zeiss(p)
        self.assertEqual(r["parser"], "raw")
        self.assertEqual(len(r["entries"]), len(synth.ZEISS_ENTRIES))
        self.assertTrue(any("tifffile CZ_SEM parser failed" in a for a in r["anomalies"]))

    def _norm(self, **kw):
        _p, r = self._read(**kw)
        vals = {e["key"]: e["raw"] for e in r["entries"]}
        return fields.normalise("zeiss", vals, synth.ROWS, synth.COLS)

    def test_averaging_that_took_effect_and_time_per_pixel(self):
        """Known issue 411. Numbers of public headers: mode, line time, frame time, line count, frame count."""
        for mode, line, frame, n_line, n_frame, raster, applied, us in (
                ("Line Int. Done", "46.59 ms", "72.0 Secs", 7, 27, (2048, 1536), "line 7", 22.75),       # not 27 frames, not 100 ns
                ("Line Avg", "13.82 ms", "10.6 Secs", 30, 30, (1024, 768), "line 30", 13.5),
                ("Pixel Avg.", "26.49 ms", "20.4 Secs", 3, 13, (1024, 768), "none", 25.87),
                ("Frame Avg", "0.87 ms", "1.1  Mins", 8, 50, (2048, 1536), "frame 50", 21.24),
                ("Line Avg", None, "56.3 Secs", 11, 11, (1024, 768), "line 11", 71.6),                   # older headers have no line time
                ("Frame Int. Busy", None, "49.0 Secs", 63, 222, (1024, 768), None, None),                  # saved before all frames were taken
                ("Frame Int. Done", None, "49.0 Secs", 63, 222, (1024, 768), "frame 222", 62.3),
                ("Frame Int. Done", "82.75 ms", "33.1 Secs", 1, 1, (1024, 768), "frame 1", None),        # the two times contradict each other
                ("Frame Int. Done", "82.75 ms", "33.1 Sek.", 1, 1, (1024, 768), "frame 1", None),        # the same on a German microscope
                ("Line Avg", "13.82 ms", "10.6 Sek.", 30, 30, (1024, 768), "line 30", 13.5),
                ("Line Avg", "13.82 ms", "10.6 sekuntia", 30, 30, (1024, 768), "line 30", None),         # a unit that is not known: no check, no value
                ("Line Avg", "13.82 ms", "10.6 Secs", 30, 30, None, "line 30", None),
                ("Linienmittel", "13.82 ms", "10.6 Secs", 30, 30, (1024, 768), None, None),              # an unknown word: nothing is guessed
                (None, None, None, None, None, (1024, 768), None, None)):
            values = {k: v for k, v in (("dp_noise_reduction", mode), ("ap_line_time", line), ("ap_frame_time", frame)) if v}
            got = fields.scan_facts(values, n_line, n_frame, raster)
            self.assertEqual(got[0], applied, mode)
            if us is None:
                self.assertIsNone(got[1], mode)
            else:
                self.assertAlmostEqual(got[1], us, delta=us * 0.002)

    def test_a_probe_current_of_200_na_is_none(self):
        """Known issue 412."""
        _p, r = self._read()
        vals = {e["key"]: e["raw"] for e in r["entries"]}
        for raw, want, reason in (("200.0 nA", None, "placeholder:ap_iprobe"), ("200 pA", 2e-10, None), ("48.6 nA", 4.86e-8, None), ("199.9 nA", 1.999e-7, None),
                                  ("0.1 pA", None, "placeholder:ap_iprobe"), ("1.0 pA", 1e-12, None)):                  # known issue 419
            v, missing = fields.normalise("zeiss", dict(vals, ap_iprobe=raw), synth.ROWS, synth.COLS)
            self.assertEqual(dict(missing).get("probe_current_a"), reason, raw)
            if want is None:
                self.assertIsNone(v["probe_current_a"])
            else:
                self.assertAlmostEqual(v["probe_current_a"] / want, 1, places=12)

    def test_values_of_a_state_that_was_not_that_of_the_picture(self):
        """Known issue 413: 0 kV of a picture that was saved with the beam off, and the angle of a scan rotation that is off."""
        _p, r = self._read()
        vals = {e["key"]: e["raw"] for e in r["entries"]}
        def one(**kw):
            v, missing = fields.normalise("zeiss", dict(vals, **kw), synth.ROWS, synth.COLS)
            return v["accelerating_voltage_kv"], v["scan_rotation_deg"], {k: m for k, m in missing if k in ("accelerating_voltage_kv", "scan_rotation_deg")}
        self.assertEqual(one(ap_actualkv="0.000 kV", ap_scanrotation="0.0 °", dp_scan_rot="Off"), (None, 0.0, {"accelerating_voltage_kv": "beam_off:ap_actualkv"}))
        for off in ("Off", "Aus"):
            self.assertEqual(one(ap_scanrotation="100.4 °", dp_scan_rot=off)[1:], (None, {"scan_rotation_deg": "not_applicable:dp_scan_rot"}))
        for on in ("On", "Ein", "Marche", ""):              # an unknown word: the stored value stays
            self.assertEqual(one(ap_scanrotation="100.4 °", dp_scan_rot=on)[1:], (100.4, {}))

    def test_the_landing_energy_with_tandem_deceleration(self):
        """Known issue 415: only one of two switches for beam deceleration was looked at."""
        _p, r = self._read()
        vals = {e["key"]: e["raw"] for e in r["entries"]}
        for bias, tandem, want in (("Off", "On", 1.0), ("Aus", "Ein", 1.0), ("On", "Off", 1.0), ("Off", "Off", None), ("Off", None, None)):
            kw = dict(vals, ap_actualkv="5.00 kV", ap_landing_energy="1.00 kV", dp_stage_bias_high=bias)
            v, missing = fields.normalise("zeiss", kw if tandem is None else dict(kw, dp_tandem_deceleration=tandem), synth.ROWS, synth.COLS)
            self.assertEqual(v["landing_energy_kv"], want, (bias, tandem))
            self.assertEqual("landing_energy_kv" in dict(missing), want is None)

    def test_hitachi_tilt_without_a_unit_and_values_that_were_not_filled_in(self):
        """Known issues 413 and 414."""
        from emproc.sem.steps.report import methods_paragraph
        def one(**kw):
            values = {k: v for k, v in synth.HITACHI_KEYS if k not in ("StagePositionX", "StagePositionY", "StagePositionZ", "StagePositionR", "StagePositionT")}
            return fields.normalise("hitachi", dict(values, **kw), synth.ROWS, synth.COLS)
        v, missing = one(StagePositionX="38046000", StagePositionY="0", StagePositionZ="10000000", StagePositionR="0", StagePositionT="45")
        self.assertEqual((v["stage_tilt_deg"], v["stage_tilt_stored"], v["stage_x_mm"], v["stage_y_mm"]), (None, 45.0, 38.046, 0.0))
        v, missing = one(StagePositionX="0", StagePositionY="0", StagePositionZ="", StagePositionR="", StagePositionT="", ProbeCurrent="0 pA")
        self.assertEqual((v["stage_x_mm"], v["stage_y_mm"], v["stage_tilt_stored"], v["probe_current_a"]), (None,) * 4)
        self.assertEqual([dict(missing)[k] for k in ("stage_x_mm", "stage_y_mm", "probe_current_a")],
                         ["placeholder:StagePositionX", "placeholder:StagePositionY", "placeholder:ProbeCurrent"])
        row = dict({c: "" for c in fields.MICROGRAPH_COLUMNS}, id="a", vendor="hitachi", rows="960", cols="1280", pixel_size_x_nm="4.5", stage_tilt_stored="-45")
        done = {s: set() for s in ("convert", "render", "analyse")}
        text = methods_paragraph([row, dict(row, stage_tilt_stored="8"), dict(row, stage_tilt_stored="0")], done)
        self.assertIn("The files state a stage tilt of 8\u201345 without a unit (degrees are likely) for 2 micrographs", text)
        self.assertNotIn("stage tilt", methods_paragraph([dict(row, stage_tilt_stored="0")], done))
        self.assertNotIn("stage tilt", methods_paragraph([{k: x for k, x in row.items() if k != "stage_tilt_stored"}], done))

    def test_the_methods_text_names_only_the_averaging_that_took_effect(self):
        from emproc.sem.steps.report import scan_text
        row = dict(vendor="zeiss", dwell_time_ns="100", line_averaging="7", frame_averaging="27", noise_reduction_mode="Line Int. Done",
                   averaging_applied="line 7", pixel_time_us="22.75")
        self.assertEqual(scan_text([row]), "; time per pixel at most 22.75 µs (calculated from the stored line or cycle time); line averaging of 7 (mode Line Int. Done)")
        frame = dict(row, averaging_applied="frame 27", noise_reduction_mode="Frame Avg")
        pixel = dict(row, averaging_applied="none", noise_reduction_mode="Pixel Avg.")
        text = scan_text([row, frame, pixel])
        self.assertIn("line averaging of 7 (mode Line Int. Done) for 1; frame averaging of 27 (mode Frame Avg) for 1; no line or frame averaging (mode Pixel Avg.) for 1", text)
        busy = dict(row, noise_reduction_mode="Line Int. Busy")
        self.assertTrue(scan_text([row, busy]).endswith("; 1 saved before the integration was complete (mode Line Int. Busy)"))
        old = {k: v for k, v in row.items() if k not in ("averaging_applied", "pixel_time_us")}          # a catalogue of an earlier version
        self.assertEqual(scan_text([old]), "; averaging not known (mode Line Int. Done)")
        hitachi = dict(vendor="hitachi", dwell_time_ns="")
        self.assertEqual(scan_text([hitachi]), "; dwell time not recorded; averaging not recorded; noise-reduction mode not recorded")
        self.assertNotIn("100", scan_text([row, frame, pixel, hitachi]))

    def test_normalised_values(self):
        v, missing = self._norm()
        self.assertEqual(v["pixel_size_x_nm"], 12.5)
        self.assertEqual(v["pixel_size_y_nm"], 12.5)
        self.assertEqual(v["pixel_size_source_key"], "ap_image_pixel_size")
        self.assertEqual(v["field_width_um"], 4.0)
        self.assertEqual(v["magnification"], 1000.0)
        self.assertEqual(v["accelerating_voltage_kv"], 2.0)
        self.assertEqual(v["working_distance_mm"], 5.1)
        self.assertEqual(v["probe_current_a"], 2.5e-10)
        self.assertEqual(v["dwell_time_ns"], 100.0)
        self.assertEqual((v["line_averaging"], v["frame_averaging"]), (4, 1))
        self.assertEqual(v["stage_tilt_deg"], 54.0)
        self.assertEqual(v["stage_rotation_deg"], -10.5)
        self.assertEqual((v["detector"], v["detector_b"], v["mixing"]), ("SE2", "InLens", False))
        self.assertEqual((v["date"], v["time"]), ("2021-02-03", "09:08:07"))
        # regression: split at the LAST '-' (model with its number before it); verbatim kept
        self.assertEqual((v["instrument"], v["serial"]), ("TestModel 000", "0000000042"))
        self.assertEqual(v["serial_raw"], "TestModel 000-0000000042")
        self.assertEqual(v["calibration_check"], "ok")
        self.assertIsNone(v["landing_energy_kv"])
        self.assertIsNone(v["cryo_stage_set_c"])
        reasons = dict(missing)
        self.assertEqual(reasons["landing_energy_kv"], "not_applicable:beam_deceleration_off")
        self.assertEqual(reasons["cryo_stage_set_c"], "not_applicable:cryo_stage_not_fitted")
        self.assertEqual(reasons["operator_text"], "empty")
        self.assertEqual(fields.missing_column(missing), "operator_text;sample_id")

    def test_deceleration_and_cryo_fields(self):
        v, _m = self._norm(overrides={"DP_STAGE_BIAS_HIGH": "On", "DP_CRYO_STAGE_FITTED": "Yes",
                                      "AP_CRYO_STAGE_SET_T": "-140.0 \u00b0C", "AP_CRYO_STAGE_ACTUAL_T": "-139.5 \u00b0C"})
        self.assertEqual(v["landing_energy_kv"], 1.5)
        self.assertTrue(v["cryo_stage_fitted"])
        self.assertEqual((v["cryo_stage_set_c"], v["cryo_stage_actual_c"]), (-140.0, -139.5))

    def test_serial_without_hyphen(self):
        v, missing = self._norm(overrides={"SV_SERIAL_NUMBER": "TestModel0042"})
        self.assertEqual((v["instrument"], v["serial"], v["serial_raw"]), (None, "TestModel0042", "TestModel0042"))
        self.assertEqual(dict(missing)["instrument"], "format_unknown:sv_serial_number")
        v, _m = self._norm(overrides={"SV_SERIAL_NUMBER": "Test Model 12-34-5678"})
        self.assertEqual((v["instrument"], v["serial"]), ("Test Model 12-34", "5678"))
        for raw, split in {"Crossbeam 340-47-38": ("Crossbeam 340", "47-38"), "1550-95-83": ("1550", "95-83"),
                           "MERLIN compact VP-60-63": ("MERLIN compact VP", "60-63"),
                           "Sigma 300-8211011238": ("Sigma 300", "8211011238")}.items():        # forms of public files
            v, _m = self._norm(overrides={"SV_SERIAL_NUMBER": raw})
            self.assertEqual((v["instrument"], v["serial"], v["serial_raw"]), (*split, raw))

    def test_dates_in_the_language_of_the_microscope(self):
        """Known issue 425: the first five are the forms of public files of German and French microscopes."""
        for raw, want in {"24 Mai 2023": "2023-05-24", "5 M\u00e4r 2024": "2024-03-05", "7 Avr 2022": "2022-04-07", "14 Mars 2022": "2022-03-14",
                          "9 Juin 2022": "2022-06-09", "1 Okt 2020": "2020-10-01", "31 Dez 2020": "2020-12-31", "4 Juil 2021": "2021-07-04",
                          "3 F\u00e9v 2021": "2021-02-03", "16 Apr 2024": "2024-04-16", "2 Sept 2024": "2024-09-02",
                          "4 Jui 2021": None, "1 Xyz 2020": None, "1 2 2020": None, "45 Mai 2020": None, "30 Feb 2020": None, "29 Feb 2020": "2020-02-29"}.items():
            v, missing = self._norm(overrides={"AP_DATE": raw})
            self.assertEqual((v["date"], dict(missing).get("date")), (want, None if want else "format_unknown:ap_date"), raw)

    def test_model_from_the_second_entry(self):
        """Known issue 424: public files with a blank serial number name the model in DP_SEM; the methods text said it was not recorded."""
        for serial, want in (("", (None, "empty")), ("TestModel0042", ("TestModel0042", None))):
            v, missing = self._norm(overrides={"SV_SERIAL_NUMBER": serial}, extra=[("DP_SEM", "Sem", "Test Model 40")])
            self.assertEqual((v["instrument"], v["serial"], dict(missing).get("serial")), ("Test Model 40", *want))
            self.assertNotIn("instrument", dict(missing))
        v, _m = self._norm(extra=[("DP_SEM", "Sem", "Test Model 40")])                  # the serial number still goes first
        self.assertEqual(v["instrument"], "TestModel 000")

    def test_unit_unknown_and_no_pixel_size_from_magnification(self):
        v, missing = self._norm(overrides={"AP_WD": "5.1 furlong"},
                                drop=("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE"))
        self.assertIsNone(v["working_distance_mm"])
        self.assertIn("unit_unknown:ap_wd", fields.missing_column(missing))
        self.assertIsNone(v["pixel_size_x_nm"])                          # magnification is present
        self.assertEqual(v["magnification"], 1000.0)
        self.assertIn("pixel_size_x_nm", fields.missing_column(missing))
        self.assertEqual(v["calibration_check"], "not_checked")

    def test_calibration_mismatch(self):
        v, _m = self._norm(overrides={"AP_WIDTH": "4.100 \u00b5m"})
        self.assertEqual(v["calibration_check"], "mismatch")
        self.assertAlmostEqual(v["calibration_rel_diff"], 0.1 / 4.1, places=9)


class TestHitachi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _norm(self, **kw):
        paths = synth.write_hitachi(self.dir, "img_0001", **kw)
        sc = hitachi.read_sidecar(paths["sidecar"])
        vals = hitachi.entry_map(sc["entries"])
        v, missing = fields.normalise("hitachi", vals, synth.ROWS, synth.COLS)
        return sc, vals, v, missing

    def test_utf16_bom_and_first_equals_split(self):
        sc, vals, _v, _m = self._norm()
        self.assertEqual(sc["encoding"], "utf-16")
        self.assertEqual(vals["Condition"], "Vacc=5.0kV Mag=x10.0k WD=8.1mm")
        self.assertEqual(len(sc["entries"]), len(synth.HITACHI_KEYS))
        self.assertEqual(sc["image"], self.dir / "img_0001.tif")
        self.assertEqual(sc["anomalies"], [])
        self.assertTrue(hitachi.sniff_sidecar(self.dir / "img_0001.txt"))
        self.assertFalse(hitachi.sniff_sidecar(self.dir / "img_0001.tif"))

    def test_other_encodings(self):
        p = synth.write_sidecar(self.dir / "s_utf8.txt", synth.sidecar_text("x.tif"), "utf-8")
        sc = hitachi.read_sidecar(p)
        self.assertEqual(sc["encoding"], "utf-8")
        self.assertEqual(hitachi.entry_map(sc["entries"])["FOV"], "4.00 \u03bcm")
        text = synth.sidecar_text("x.tif", {"Comment": "caf\u00e9", "FOV": "4.00 \u00b5m"})
        p = synth.write_sidecar(self.dir / "s_cp.txt", text, "cp1252")
        sc = hitachi.read_sidecar(p)
        self.assertEqual(sc["encoding"], "cp1252")
        vals = hitachi.entry_map(sc["entries"])
        self.assertEqual(vals["Comment"], "caf\u00e9")
        v, _m = fields.normalise("hitachi", vals, synth.ROWS, synth.COLS)
        self.assertEqual(v["field_width_um"], 4.0)
        p16 = synth.write_sidecar(self.dir / "s16.txt", synth.sidecar_text("x.tif"), "utf-16")
        with self.assertRaises(hitachi.SidecarError):
            hitachi.read_sidecar(p16, encodings=["utf-8"])

    def test_variable_pressure_values(self):
        _sc, _vals, v, missing = self._norm(vacuum="50")
        self.assertEqual((v["vacuum_mode"], v["chamber_pressure_pa"]), ("variable pressure", 50.0))
        self.assertEqual(v["pixel_size_x_nm"], 12.5)
        self.assertEqual(v["field_width_um"], 4.0)                         # '4.00 <greek mu>m'
        self.assertEqual(v["accelerating_voltage_kv"], 5.0)
        self.assertEqual(v["working_distance_mm"], 8.1)
        self.assertEqual(v["probe_current_a"], 3e-11)
        self.assertEqual(v["magnification"], 10000.0)
        self.assertEqual((v["stage_x_mm"], v["stage_y_mm"], v["stage_z_mm"]), (12.345, 6.5, 8.1))
        self.assertEqual((v["date"], v["time"]), ("2023-07-25", "14:03:02"))
        self.assertEqual((v["instrument"], v["serial"], v["serial_raw"]), ("TS0001", "0000-1111-22", "0000-1111-22"))
        self.assertEqual(v["calibration_check"], "ok")
        col = fields.missing_column(missing)
        self.assertIn("unit_unknown:RasterRotation", col)
        self.assertIn("unit_unknown:StagePositionT", col)
        self.assertIn("dwell_time_ns", col)                                # DwellTime is blank
        self.assertEqual(dict(missing)["field_height_um"], "not_recorded_by_vendor")

    def test_high_vacuum_and_unknown_unit(self):
        _sc, _vals, v, missing = self._norm(vacuum="", overrides={"WorkingDistance": "8100 parsec",
                                                                  "Date": "25/07/2023"})
        self.assertEqual(v["vacuum_mode"], "high vacuum")
        self.assertIsNone(v["chamber_pressure_pa"])
        self.assertEqual(dict(missing)["chamber_pressure_pa"], "not_applicable:high_vacuum")
        self.assertIsNone(v["working_distance_mm"])
        col = fields.missing_column(missing)
        self.assertIn("unit_unknown:WorkingDistance", col)
        self.assertIn("format_unknown:Date", col)

    def test_repeated_key_and_missing_image(self):
        text = synth.sidecar_text("gone.tif") + "PixelSize=99\r\nno equals sign here\r\n"
        p = synth.write_sidecar(self.dir / "r.txt", text)
        sc = hitachi.read_sidecar(p)
        self.assertIsNone(sc["image"])
        self.assertEqual(hitachi.entry_map(sc["entries"])["PixelSize"], "12.50000")
        self.assertTrue(any("repeated" in a for a in sc["anomalies"]))
        self.assertTrue(any("no '='" in a for a in sc["anomalies"]))
        self.assertTrue(any("not in the sidecar's folder" in a for a in sc["anomalies"]))

    def test_sidecar_is_recognised_whatever_follows_the_first_line(self):
        for n in range(3):                       # byte 256 falls on each byte of a three-byte character in turn
            text = synth.sidecar_text("x.tif", {"SampleName": "s" * n, "Directory": "\u3042\u3044\u3046" * 20})
            for enc in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
                data = b"\xfe\xff" + text.encode(enc) if enc == "utf-16-be" else text.encode(enc)
                p = self.dir / "s.txt"
                p.write_bytes(data)
                self.assertTrue(hitachi.sniff_sidecar(p), (enc, n))
                self.assertEqual(hitachi.entry_map(hitachi.read_sidecar(p)["entries"])["SampleName"], "s" * n)
        # an encoding that is not allowed: recognised, and read_sidecar says why it is not read
        self.assertTrue(hitachi.sniff_sidecar(p, encodings=["utf-8"]))
        with self.assertRaisesRegex(hitachi.SidecarError, "not allowed by catalog.sidecar_encodings"):
            hitachi.read_sidecar(p, encodings=["utf-8"])

    def test_not_a_sidecar(self):
        p = self.dir / "plain.txt"
        p.write_text("hello\n", encoding="utf-8")
        self.assertFalse(hitachi.sniff_sidecar(p))
        with self.assertRaises(hitachi.SidecarError):
            hitachi.read_sidecar(p)


if __name__ == "__main__":
    unittest.main()
