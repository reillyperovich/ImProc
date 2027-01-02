# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_methods_text.py -- the methods text and summary.json say what was done in this archive (lmproc/report.py; known
issue 186; since 1.4.1).

What is tested (offline, no Java: catalogue, conversion records and the tables of `render` and `analyse` are written here)
    * the gigabytes are those of the verified OME-TIFFs alone, and the zlib level is that of the conversion records;
    * PNGs on the range of a display group, on fixed grey values and of colour cameras are named, with the percentiles that
      display_ranges.csv holds and not those of the configuration; with percentiles only, the sentence is as before;
    * without that table the text says that the ranges are not known, and gives none;
    * the scale bars are those of the tables of `render`, whatever the switch says now;
    * the days of .lsm, .oif and .oib are those of the clock of the microscope's computer, not of a time zone;
    * series held without a date, and verified images without a complete analysis, are named;
    * figures of an earlier version, which the next `analyse` makes again, are not called failed;
    * no sentence about a conversion, about PNGs or about files of a format that there are not.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_methods_text.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]

from lmproc import channels as ch  # noqa: E402
from lmproc import report as rp  # noqa: E402
from test_core_failure_reporting import VERSIONS, converted_row, template_cfg, write_catalog, stand_in, write_record  # noqa: E402

OWN = dict(range_source="own percentiles", percentiles="[1.0, 99.99]", role="FL")
PLAIN = "a linear display range per channel set to the 1.0th-99.99th percentile for fluorescence and for channels whose kind is not known, and the 0.5th-99.5th percentile for " \
        "transmitted light; channel colours"


class MethodsText(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_methods_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = template_cfg(self.tmp)

    def archive(self, *images, n_png=1):
        """images: (base, status, zlib level, uncompressed bytes); status None: held without a date."""
        rows = []
        for i, (base, status, level, size) in enumerate(images):
            r = converted_row(self.cfg["output_root"], base=base, path=os.path.join("R", "s", base + ".ims"), series=i)
            r.update(channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green")]), enrich="{}", physical_size_x_um=0.5,
                     physical_size_z_um=float("nan"), acq_local_date="2030-01-01", date_source="metadata", rel=base + ".ims", root="R",
                     session="s", construct_window="", naming_status="CONFIRMED", size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                     pixel_type="uint16", ext=".ims", series_class="raw", date_status="ok")
            if status is None:
                r.update(action="hold:NODATE", acq_local_date=None, date_status="NODATE")
            else:
                write_record(r, status=status, output=r["out_tif"], output_bytes=size, uncompressed_bytes=size,
                             writer={"compression": f"zlib/Deflate level {level} (lossless)"})
                if status == "ok":
                    stand_in(r, size)
                    os.makedirs(r["out_png_dir"], exist_ok=True)
                    for k in range(n_png):
                        open(os.path.join(r["out_png_dir"], f"{base}__ch0{k}_GFP_grey.png"), "wb").close()
            rows.append(r)
        write_catalog(self.cfg["work_dir"], rows)
        pd.DataFrame([dict(path=r["path"], file_class="raw", bytes=1, payload_bytes=1, reason="", converted_copy="") for r in rows]).to_csv(
            os.path.join(self.cfg["work_dir"], "catalog_files.csv"), index=False)
        return rows

    def table(self, name, rows):
        os.makedirs(os.path.dirname(os.path.join(self.cfg["work_dir"], name)), exist_ok=True)
        pd.DataFrame(rows).to_csv(os.path.join(self.cfg["work_dir"], name), index=False)

    def text(self):
        self.summary = rp.build_reports(self.cfg, VERSIONS, log=lambda *x: None)
        with open(os.path.join(self.cfg["work_dir"], "reports", "METHODS_batch_conversion.md"), encoding="utf8") as fh:
            return " ".join(fh.read().split())

    def test_the_sizes_and_the_compression_of_the_verified_files(self):
        self.archive(("a", "ok", 6, 20_000_000), ("b", "ok", 1, 30_000_000), ("bad", "FAILED_VERIFICATION", 9, 700_000_000))
        self.cfg["tiff"]["zlib_level"] = 3
        text = self.text()
        self.assertIn("2 verified OME-TIFFs (0.05 GB uncompressed, 0.05 GB on disk)", text)
        self.assertEqual((self.summary["ome_tiff_GB"], self.summary["uncompressed_GB"]), (0.05, 0.05))
        self.assertIn("(zlib level 1 (1 series) and 6 (1 series); imagecodecs", text)
        rows = self.archive(("a", "ok", 6, 1))
        write_record(rows[0], status="ok", output=rows[0]["out_tif"])
        self.assertIn("(zlib level not recorded; imagecodecs", self.text())
        copies = "Copies with identical content (SHA-256 of every pixel-bearing file) were converted once."
        self.assertIn(copies, self.text())
        self.cfg["duplicates"] = dict(self.cfg.get("duplicates") or {}, by_content=False)              # then every copy is converted
        self.assertNotIn("were converted once", self.text())

    def test_the_days_of_formats_with_the_clock_of_the_computer(self):
        """No time zone is used for them, so the text must not say so; and the correction of 5 hours is named (UPGRADING, entry 100)."""
        self.archive(("a", "ok", 6, 1))
        zone, clock = f"in local time ({self.cfg['timezone']})", "the day of the clock of the microscope's computer, which the file states"
        self.assertIn(f"filed by acquisition date {zone}, organism", self.text())
        for formats, text, late in (({".ims": 1, ".czi": 2}, zone, False), ({".lsm": 3}, f"(for Zeiss .lsm {clock})", True),
                                    ({".oib": 3}, f"(for Evident/Olympus .oib {clock})", False),
                                    ({".czi": 1, ".lsm": 1, ".oif": 1}, f"({zone}; for Zeiss .lsm and Evident/Olympus .oif {clock})", True)):
            said = " ".join(rp.methods_text({**self.summary, "source_formats_of_series_converted_ok": formats}, self.cfg).split())
            self.assertIn(f"filed by acquisition date {text}, organism", said)
            self.assertEqual("time of Zeiss .lsm images, which Bio-Formats gives 5 hours too late, were corrected" in said, late, formats)

    def test_the_display_ranges_are_those_of_the_table(self):
        self.archive(("a", "ok", 6, 1))
        self.table("display_ranges.csv", [dict(OWN, png="1.png"), dict(OWN, png="2.png")])
        self.assertIn(PLAIN, self.text())
        self.cfg["render"]["fl_percentiles"] = [30.0, 60.0]           # changed after the PNGs were rendered
        self.assertIn(PLAIN, self.text())
        fixed = dict(range_source="fixed", percentiles=None, role="FL")
        self.table("display_ranges.csv", [dict(fixed, png=f"{k}.png") for k in (1, 1, 2)])
        text = self.text()
        self.assertIn("a linear display range per channel set in 2 PNGs to the fixed grey values of their display group; channel", text)
        self.table("display_ranges.csv", [dict(OWN, png="1.png"), dict(OWN, png="2.png", percentiles="[30.0, 60.0]"), dict(fixed, png="3.png"),
                                          dict(OWN, png="4.png", range_source="reference"),
                                          dict(png="5.png", role=None, percentiles=None, range_source="native values (colour camera)")])
        text = self.text()
        for words in ("1.0th-99.99th (1 PNGs) or 30.0th-60.0th (1 PNGs) percentile for fluorescence and for channels whose kind is not known", "in 1 PNGs to that of the reference "
                      "image of their display group", "in 1 PNGs to the fixed grey values", "in 1 PNGs of colour pictures (of a colour camera, or snapshots of the microscope software) to all grey values"):
            self.assertIn(words, text)

    def test_a_sentence_stands_only_where_it_was_done(self):
        """KNOWN_ISSUES 579: sentences on cellSens emission wavelengths and FLIM channels stood for every .vsi and .lif, projections were all over T,
        and scale bars were described by the settings of now."""
        self.archive(("a", "ok", 6, 1))
        self.table("scale_bars.csv", [dict(base="a", png="1.png", scale_bar_um=50.0, target_fraction=0.15)])
        self.table("display_ranges.csv", [dict(OWN, png="1.png", variant="merge__t0"), dict(OWN, png="2.png", variant="merge__Tmax"), dict(OWN, png="3.png", variant="merge__Tmax")])
        self.cfg["render"]["scale_bar"].update(target_fraction=0.29)
        text = self.text()
        self.assertIn("the value closest to 15% of the image width", text)
        self.assertIn("count as such), 2 PNGs also over T and 1 of the first time point", text)
        self.cfg["render"]["scale_bar"].update(allowed_mantissas=[1, 2.5])
        self.assertIn("whose length (see scale_bars.csv, the value closest to 15%", self.text())
        both = {".vsi": 1, ".lif": 1}
        for n in (0, 1):
            said = " ".join(rp.methods_text({**self.summary, "source_formats_of_series_converted_ok": both, "images_with_cellsens_emission_moved": n, "images_with_flim_channels": n,
                                             "file_classes": {"unreadable": 13 * n, "derived_tif": n}}, self.cfg).split())
            for words in ("were re-assigned to the fluorescence channels", "FLIM-derived Leica channels", "13 image files were left out, because they could not be read",
                          "ImProc takes every .tif for a picture that was exported before"):
                self.assertEqual(words in said, bool(n), words)

    def test_display_ranges_that_no_table_holds_are_not_taken_from_the_settings(self):
        self.archive(("a", "ok", 6, 1))
        text = self.text()
        self.assertIn("a linear display range per channel; channel colours", text)
        self.assertIn("TODO: the display ranges are not known here, because display_ranges.csv cannot be read or holds no row: run the step", text)
        self.assertNotIn("99.99th", text)
        self.assertNotIn("Display ranges are recorded", text)

    def test_the_scale_bars_are_those_of_the_tables(self):
        self.archive(("a", "ok", 6, 1), ("b", "ok", 6, 1))
        self.assertIn("TODO: whether the PNGs have a scale bar is not known here", self.text())     # no table of `render`
        self.cfg["render"]["scale_bar"]["enabled"] = False
        self.table("scale_bars.csv", [dict(base="a", png="1.png")])
        self.table("scale_bar_missing.csv", [dict(base="b", png="2.png", reason="scale bars disabled in config (render.scale_bar.enabled = false)")])
        text = self.text()
        self.assertIn("PNGs carry a burned-in scale bar (1 PNGs)", text)
        self.assertIn("or drawn while the bars were switched off (1 PNGs), received no bar", text)
        self.table("scale_bars.csv", [])
        self.assertIn("No scale bar was drawn on the PNGs (switched off in the settings).", self.text())
        self.cfg["render"]["scale_bar"]["enabled"] = True
        self.table("scale_bar_missing.csv", [dict(base="b", png="2.png", reason="no calibration")])
        self.assertIn("No PNG has a scale bar; the reasons are listed (1 PNGs).", self.text())

    def test_the_pngs_that_are_gone_are_not_counted(self):
        """`convert --force` moves the PNGs of an image aside, and `render` did not run after it (known issue 460)."""
        rows = self.archive(("a", "ok", 6, 1), ("b", "ok", 6, 1))
        there = [dict(out_folder=r["out_folder"], base=r["out_base"], png=f"/moved/{r['out_base']}__ch00_GFP_grey.png") for r in rows]       # the archive was moved since then
        gone = [dict(r, png=r["png"].replace("grey", "green")) for r in there]
        self.table("scale_bars.csv", there + gone[:1])
        self.table("scale_bar_missing.csv", [dict(gone[1], reason="no calibration")])
        self.table("display_ranges.csv", [dict(OWN, **r) for r in there + gone])
        self.assertIn("PNGs carry a burned-in scale bar (2 PNGs)", self.text())
        self.assertEqual([self.summary[k] for k in ("png_files", "pngs_with_scale_bar", "pngs_without_scale_bar")], [2, 2, 0])
        self.assertEqual(self.summary["display_ranges_of_pngs"]["own"], 2)

    def test_dates_and_colours_as_they_are(self):
        """The text named a date for images without one, and a fluorophore for a colour that came from the file (known issue 454)."""
        rows = self.archive(("a", "ok", 6, 1), ("b", "ok", 6, 1))
        text = self.text()
        self.assertNotIn("NODATE", text)
        self.assertIn("without a known name or dye, by the display colour that is stored in the file", text)
        self.assertNotIn("assigned by fluorophore", text)
        for n, words in ((1, f"filed by acquisition date in local time ({self.cfg['timezone']}), organism"), (2, "Images were filed by organism and")):
            for r in rows[:n]:
                r.update(acq_local_date=None, date_status="NODATE")
            write_catalog(self.cfg["work_dir"], rows)
            text = self.text()
            self.assertIn(words, text)
            self.assertIn(f"No date of acquisition is known for {n} of the 2 images; their folders begin with NODATE.", text)

    def test_the_table_of_corrections_names_the_folder(self):
        """Two images of one name in two folders could not be told apart (known issue 461)."""
        r = self.archive(("a", "ok", 6, 1))[0]
        write_record(r, status="ok", output=r["out_tif"], enriched={"Pixels.X": "changed"})
        self.text()
        with open(os.path.join(self.cfg["work_dir"], "reports", "metadata_corrections.csv"), encoding="utf-8-sig") as fh:
            self.assertEqual(fh.read().split(), ["image,field,value,out_folder", f"a,Pixels.X,changed,{r['out_folder']}"])

    def test_what_was_not_analysed_and_not_converted_is_named(self):
        rows = self.archive(("a", "ok", 6, 1), ("b", "ok", 6, 1), ("c", "ok", 6, 1), ("u", None, 6, 1))
        text = self.text()                        # analyse has not run
        self.assertNotIn("NOT ANALYSED", text)
        self.assertIn("NOT CONVERTED: 1 series, held because they have no date (folder_date_issues.csv)", text)
        for r, status in zip(rows, ("ok", "FAILED")):
            folder = os.path.join(os.path.dirname(os.path.dirname(r["out_tif"])), "analysis")
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, r["out_base"] + "__analysis.json"), "w", encoding="utf8") as fh:
                json.dump({"status": status, "outputs": []}, fh)
        self.assertIn("of the 3 verified OME-TIFFs, 1 have an analysis that failed, is not complete or is not of the present image "
                      "(analysis_skipped.csv, run.log), and 1 have none.", self.text())
        self.table("reports/analysis_skipped.csv", [dict(series="c", kind="all", reason="changed", out_folder=rows[2]["out_folder"])])
        self.text()                               # an image that analyse refused has no record of its own
        self.assertEqual(self.summary["analysis_of_series_converted_ok"], {"ok": 1, "not_ok": 2, "made_again": 0, "none": 0})

    def test_figures_that_are_made_again_are_not_called_failed(self):
        r = self.archive(("a", "ok", 6, 1))[0]
        folder = os.path.join(os.path.dirname(os.path.dirname(r["out_tif"])), "analysis")
        os.makedirs(folder)
        for name, j in (("a__analysis.json", {"status": "ok", "outputs": [], "render_display": {"fl_percentiles": [30, 60], "tl_percentiles": [0.5, 99.5]}}),
                        ("a__ch00_intensity.json", {"channel": 0, "display": {"lo": 1, "hi": 2, "colours": "grey"}})):
            with open(os.path.join(folder, name), "w", encoding="utf8") as fh:
                json.dump(j, fh)
        text = self.text()
        self.assertEqual(self.summary["analysis_of_series_converted_ok"], {"ok": 0, "not_ok": 0, "made_again": 1, "none": 0})
        self.assertIn("TODO: the figures or tables of analyse of 1 of the 1 verified OME-TIFFs are of an earlier version, or have another "
                      "display range than render uses now: run the step analyse", text)
        self.assertNotIn("NOT ANALYSED", text)

    def test_how_many_pixel_sizes_were_confirmed(self):
        """The scale bars rest on the pixel size in X: the text says how many a second reading of the file confirmed, and not that all were."""
        rows = self.archive(("a", "ok", 6, 1), ("b", "ok", 6, 1), ("c", "ok", 6, 1), ("d", "ok", 6, 1), ("e", "FAILED_VERIFICATION", 6, 1))
        checked = {"a": ({"outcome": "ok"}, {"um": 0.5}), "b": ({"outcome": "mismatch", "bioformats_um": 1.0, "vendor_um": 0.5},
                                                              {"um": 0.5, "source": "vendor_on_mismatch"}),
                   "c": ({"outcome": "not checked", "reason": "no second value"}, {"um": 0.5}), "d": ({"outcome": "ok"}, {"um": None}),
                   "e": ({"outcome": "ok"}, {"um": 0.5})}
        for r in rows:
            axis, written = checked[r["out_base"]]
            write_record(r, status="ok" if r["out_base"] != "e" else "FAILED_VERIFICATION", output=r["out_tif"], output_bytes=1,
                         uncompressed_bytes=1, verification={"pixel_size_check": {"catalog_version": "1.4.1", "axes": {"x": axis}}}, physical_size_written={"x": written})
        text = self.text()
        self.assertIn("Of the 4 OME-TIFFs: 1 confirmed; 1 replaced by the size that the file states, because Bio-Formats gave another one; "
                      "1 not confirmed by a second value (the reason for each image is in the column pixel_size_x_note); 1 without a pixel size (conversion_log.csv).", text)
        self.assertEqual(self.summary["pixel_size_x_of_series_converted_ok"],
                         {"confirmed": 1, "replaced": 1, "NOT COMPARED": 1, "no pixel size": 1})

    def test_the_role_of_a_channel_that_1_4_0_took_for_transmitted_light(self):
        """The record of 1.4.0 says TL by a word in the name (known issue 167); the pictures have the role of this version, and so do the tables."""
        row, = self.archive(("a", "ok", 6, 1))
        name = dict(index=0, name="GFP trans-Golgi", role="TL", colour="grey")
        for rule, role in ((f"name~/{ch.NAME_RULES[0][0]}/", "UNKNOWN"), ("detector type of the file", "TL")):
            with self.subTest(rule):
                write_record(row, status="ok", output=row["out_tif"], output_bytes=1, uncompressed_bytes=1, channels=[dict(name, rule=rule)])
                self.text()
                reports = os.path.join(self.cfg["work_dir"], "reports")
                self.assertEqual(pd.read_csv(os.path.join(reports, "channel_table.csv")).role.tolist(), [role])
                self.assertIn(role, pd.read_csv(os.path.join(reports, "worked_up_images.csv")).channels[0])

    def test_no_sentence_about_what_was_not_made(self):
        self.archive(("a", "FAILED_VERIFICATION", 6, 1))
        text = self.text()
        self.assertIn("No image was converted and verified (ImProc `lmproc` test, git None), so there is no conversion to describe.", text)
        self.assertIn("No PNG image was rendered.", text)
        for words in ("Losslessness was verified", "were rendered from", "scale bar", "filed by"):
            self.assertNotIn(words, text)
        self.archive(("a", "ok", 6, 1), n_png=0)
        text = self.text()
        self.assertIn("Losslessness was verified for every plane", text)
        self.assertNotIn("were rendered from", text)
        for words in ("LIF XML", "FLIM", "cellSens", "LAS X"):        # the archive holds one Imaris file
            self.assertNotIn(words, text)


if __name__ == "__main__":
    unittest.main()
