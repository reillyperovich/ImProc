# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_steps.py -- the five SEmProc steps on a synthetic source tree.

Covered
    * catalog: vendor recognised by signature (CZ_SEM tag; [SemImageFile] whose image exists), not
      by name; byte-identical duplicate -> one micrograph row and a duplicate set; multi-frame
      CZ_SEM TIFF skipped; orphan sidecar and plain text / TIFF files listed; Hitachi
      annotated/_raw twins paired, and refused when an acquisition key differs; metadata_long holds
      every vendor key; data bars found at the generating rows; a non-TIFF Hitachi image is a failed
      item (exit 1); a micrograph without pixel size keeps a blank pixel size;
    * convert: every OME-TIFF read back with identical pixel SHA-256, physical size in um from the
      metadata (micro sign written literally in UTF-8, no character reference), all vendor keys in
      the MapAnnotation, a ROI for the data bar, offline structure check ok, none without pixel size;
    * data bar through the pipeline: Hitachi translucent overlay on both twins, SmartSEM zone with
      clipped near-white content above it;
    * render: both PNGs per micrograph, display range from the valid rows, scale-bar facts;
    * analyse: histogram files sum to the valid-region pixel count; image_quality rows;
    * report: summary, acquisition table, methods paragraph naming the acquisition values, run_info;
    * determinism: two runs with --identical-bytes into different work folders give byte-identical outputs
      (run_info.json excepted); without the switch (the default) the files that carry the ImProc record (the
      OME-TIFFs and the PNGs) differ, in that record only, and every other output is byte-identical except
      the SHA-256 of each OME-TIFF in convert/conversion.csv; sources are read-only: file census (size, mtime, SHA-256) unchanged, and the run
      succeeds with every source file set read-only.
How to run (repository root)
    python -m unittest discover -s tests/emproc/sem -t tests/emproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import tifffile

try:
    from . import _helpers as H
except ImportError:
    import _helpers as H  # type: ignore

from emproc.sem import ometiff  # noqa: E402
from emproc.sem.steps import report  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

synth = H.synth
ALL = "catalog,convert,render,analyse,report"


class PipelineCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.src = cls.base / "src"
        cls.paths = H.build_tree(cls.src)
        cls.census_before = H.census(cls.src)
        cls.work = cls.base / "work"
        cls.cfg = H.write_config(cls.base / "cfg.yaml", [cls.src], cls.work)
        with mock.patch.dict(os.environ):                     # the default mode, whatever the shell has set
            os.environ.pop("IMPROC_IDENTICAL_BYTES", None)
            cls.code, cls.out, cls.err = H.run_cli(["--config", str(cls.cfg), "--steps", ALL])
        cls.micro = {m["relpath"]: m for m in read_csv(cls.work / "catalog" / "micrographs.csv")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def t(self, step, name):
        return read_csv(self.work / step / name)

    # ---------------------------------------------------------------- catalog
    def test_exit_code_and_sources_unchanged(self):
        self.assertEqual(self.code, 0, self.err + self.out)
        self.assertEqual(H.census(self.src), self.census_before)

    def test_files_and_kinds(self):
        kinds = {f["relpath"]: f["kind"] for f in self.t("catalog", "files.csv")}
        self.assertEqual(kinds["zeiss/plain.tif"], "zeiss_tiff")
        self.assertEqual(kinds["zeiss/sub/copy_of_plain.tif"], "zeiss_tiff")
        self.assertEqual(kinds["zeiss/stack.tif"], "zeiss_multiframe")
        self.assertEqual(kinds["hitachi/vp_0001.tif"], "hitachi_image")
        self.assertEqual(kinds["hitachi/vp_0001.txt"], "hitachi_sidecar")
        self.assertEqual(kinds["hitachi/orphan.txt"], "hitachi_sidecar_orphan")
        self.assertEqual(kinds["notes.txt"], "other")
        self.assertEqual(kinds["other.tif"], "tiff_other")
        self.assertEqual(len(kinds), len(self.census_before))
        self.assertIn("catalog: 1 TIFF file(s) are neither Zeiss SmartSEM files nor named by a Hitachi sidecar, so they are "
                      "not read (kind tiff_other in catalog/files.csv): other.tif\n", self.out)

    def test_duplicates(self):
        self.assertEqual(len(self.micro), 6)          # 2 Zeiss unique + 4 Hitachi
        self.assertNotIn("zeiss/sub/copy_of_plain.tif", self.micro)
        rep = self.micro["zeiss/plain.tif"]
        self.assertTrue(rep["duplicate_of"].endswith("copy_of_plain.tif"))
        dups = [d for d in self.t("catalog", "duplicates.csv") if d["kind"] == "file"]
        self.assertEqual(len(dups), 2)
        self.assertEqual({d["role"] for d in dups}, {"representative", "duplicate"})
        self.assertEqual(len({d["id"] for d in dups}), 1)

    def test_twins(self):
        tw = self.t("catalog", "twins.csv")
        self.assertEqual(len(tw), 2)
        self.assertTrue(all(t["status"] == "paired" for t in tw))
        a, r = self.micro["hitachi/vp_0001.tif"], self.micro["hitachi/vp_0001_raw.tif"]
        self.assertEqual((a["twin_of"], r["twin_of"]), (r["id"], a["id"]))

    def test_metadata_long_has_every_key(self):
        meta = self.t("catalog", "metadata_long.csv")
        zid, hid = self.micro["zeiss/plain.tif"]["id"], self.micro["hitachi/vp_0001.tif"]["id"]
        self.assertEqual(sum(m["id"] == zid for m in meta), len(synth.ZEISS_ENTRIES) + len(synth.UNNAMED))
        self.assertEqual(sum(m["id"] == hid for m in meta), len(synth.HITACHI_KEYS))
        cond = [m for m in meta if m["id"] == hid and m["key"] == "Condition"][0]
        self.assertEqual(cond["value"], "Vacc=5.0kV Mag=x10.0k WD=8.1mm")
        self.assertEqual(self.micro["zeiss/plain.tif"]["n_vendor_keys"],
                         str(len(synth.ZEISS_ENTRIES) + len(synth.UNNAMED)))

    def test_databar_rows(self):
        z = self.micro["zeiss/zone.tif"]
        self.assertEqual((z["databar_present"], z["databar_first_row"], z["valid_rows"]), ("true", "200", "200"))
        self.assertEqual(z["databar_rows"], str(synth.ROWS - 200))
        h = self.micro["hitachi/vp_0001.tif"]
        self.assertEqual((h["databar_present"], h["databar_first_row"]), ("true", str(synth.ROWS - 30)))
        self.assertEqual(self.micro["hitachi/vp_0001_raw.tif"]["databar_present"], "false")
        self.assertEqual(self.micro["zeiss/plain.tif"]["valid_rows"], str(synth.ROWS))

    def test_core_fields(self):
        z = self.micro["zeiss/plain.tif"]
        self.assertEqual((z["pixel_size_x_nm"], z["accelerating_voltage_kv"], z["working_distance_mm"]),
                         ("12.5", "2", "5.1"))
        self.assertEqual((z["vendor"], z["rows"], z["cols"], z["dtype"]), ("zeiss", "256", "320", "uint8"))
        hv = self.micro["hitachi/hv_0002.tif"]
        self.assertEqual((hv["vacuum_mode"], hv["chamber_pressure_pa"]), ("high vacuum", ""))
        vp = self.micro["hitachi/vp_0001.tif"]
        self.assertEqual((vp["vacuum_mode"], vp["chamber_pressure_pa"]), ("variable pressure", "50"))
        self.assertEqual(read_csv(self.work / "catalog" / "errors.csv")[0]["severity"], "warning")

    # ---------------------------------------------------------------- convert
    def test_convert_lossless(self):
        conv = self.t("convert", "conversion.csv")
        self.assertEqual(len(conv), 6)
        for c in conv:
            self.assertEqual(c["status"], "ok", c["message"])
            self.assertEqual(c["pixel_sha256_source"], c["pixel_sha256_readback"])
            self.assertEqual((c["pixel_match"], c["physical_match"]), ("true", "true"))
            self.assertEqual(c["readback_physical_size_x_um"], "0.0125")
            self.assertEqual(c["n_map_entries"], c["n_vendor_keys"])
        zone = self.micro["zeiss/zone.tif"]
        out = self.work / "convert" / "tif" / f"{zone['id']}.ome.tif"
        src = tifffile.imread(self.src / "zeiss" / "zone.tif")
        with tifffile.TiffFile(out) as tif:
            self.assertTrue(tif.is_ome)
            xml = tif.ome_metadata
            self.assertTrue(np.array_equal(tif.pages.first.asarray(), src))
            raw = ometiff.description_bytes(tif)
        self.assertIn('<Rectangle ID="Shape:0" X="0" Y="200"', xml)
        self.assertIn('PhysicalSizeXUnit="\u00b5m"'.encode("utf-8"), raw)    # literal, no &#181;
        self.assertNotIn(b"&#", raw)
        self.assertEqual(ometiff.parse_physical_size(xml), (0.0125, 0.0125, "\u00b5m"))
        self.assertTrue(all(c["ome_structure"] == "ok" for c in conv))

    # ---------------------------------------------------------------- render / analyse / report
    def test_render(self):
        disp = {d["id"]: d for d in self.t("render", "display_ranges.csv")}
        bars = {b["id"]: b for b in self.t("render", "scale_bars.csv")}
        self.assertEqual(len(disp), 6)
        for rid, d in disp.items():
            self.assertEqual(d["status"], "ok")
            self.assertTrue((self.work / d["png_valid"]).is_file())
            self.assertTrue((self.work / d["png_frame"]).is_file())
            self.assertEqual(bars[rid]["bar_label"], "1 \u00b5m")
            self.assertEqual(bars[rid]["drawn"], "true")
        z = self.micro["zeiss/zone.tif"]
        frame = tifffile.imread(self.src / "zeiss" / "zone.tif")
        d = disp[z["id"]]
        self.assertEqual(d["mapping"], "stored grey levels")          # no display stretch (since 1.2.0)
        self.assertEqual((d["p_low"], d["p_high"]), ("", ""))
        self.assertEqual((int(d["display_low"]), int(d["display_high"])), (0, int(np.iinfo(frame.dtype).max)))
        from PIL import Image
        with Image.open(self.work / d["png_valid"]) as im:
            valid = np.asarray(im)
        self.assertEqual(valid.dtype, frame.dtype)
        self.assertEqual(valid.shape, frame[:200].shape)
        self.assertTrue(np.array_equal(valid[:100], frame[:100]))       # above the scale-bar box: the stored values

    def test_analyse(self):
        q = {r["id"]: r for r in self.t("analyse", "image_quality.csv")}
        self.assertEqual(len(q), 6)
        z = self.micro["zeiss/zone.tif"]
        self.assertEqual(q[z["id"]]["rows_analysed"], "200")
        hist = read_csv(self.work / "analyse" / "analysis" / f"{z['id']}__hist.csv")
        self.assertEqual(sum(int(h["count"]) for h in hist), 200 * synth.COLS)

    def test_report(self):
        rep = self.work / "report"
        for name in ("summary.md", "METHODS_sem.md", "acquisition_table.csv", "run_info.json"):
            self.assertTrue((rep / name).is_file(), name)
        methods = (rep / "METHODS_sem.md").read_text(encoding="utf-8")
        self.assertIn("Accelerating voltage 2 kV", methods)
        self.assertIn("working distance 8.1 mm", methods)
        self.assertIn("variable pressure", methods)
        self.assertIn("https://orcid.org/0009-0002-2767-9060", methods)
        info = json.loads((rep / "run_info.json").read_text(encoding="utf-8"))
        self.assertEqual(info["steps_requested"], ALL.split(","))
        self.assertEqual(len(self.t("report", "acquisition_table.csv")), 6)

    def run_into(self, name, *extra):
        work = self.base / name
        cfg = H.write_config(self.base / f"{name}.yaml", [self.src], work)
        with mock.patch.dict(os.environ):                     # --identical-bytes sets the variable: keep it here
            os.environ.pop("IMPROC_IDENTICAL_BYTES", None)
            code, _o, err = H.run_cli(["--config", str(cfg), "--steps", ALL, *extra])
        self.assertEqual(code, 0, err)
        return work

    def test_determinism(self):
        """With --identical-bytes two runs write the same bytes into every output (run_info.json excepted)."""
        work2, work3 = self.run_into("work2", "--identical-bytes"), self.run_into("work3", "--identical-bytes")
        a, b = H.all_bytes(work2), H.all_bytes(work3)
        self.assertEqual(sorted(a), sorted(b))
        diff = [k for k in a if a[k] != b[k]]
        self.assertEqual(diff, [])

    def test_default_runs_differ_in_the_record_only(self):
        """Without the switch the OME-TIFFs and PNGs carry the run keys, so they differ between runs; their pixels do
        not. Every other output is byte-identical, except the column out_sha256 of convert/conversion.csv, the
        SHA-256 of each OME-TIFF file."""
        from improc import provenance as pv
        work4 = self.run_into("work4")
        a, b = H.all_bytes(self.work), H.all_bytes(work4)
        self.assertEqual(sorted(a), sorted(b))
        diff = sorted(k for k in a if a[k] != b[k])
        carriers = sorted(k for k in a if k.endswith((".ome.tif", ".png")))
        self.assertTrue(carriers)
        self.assertEqual(diff, sorted(carriers + ["convert/conversion.csv"]))
        c1, c2 = read_csv(self.work / "convert/conversion.csv"), read_csv(work4 / "convert/conversion.csv")
        self.assertEqual([{k: v for k, v in r.items() if k != "out_sha256"} for r in c1],
                         [{k: v for k, v in r.items() if k != "out_sha256"} for r in c2])
        self.assertTrue(all(r1["out_sha256"] != r2["out_sha256"] for r1, r2 in zip(c1, c2) if r1["out_sha256"]))
        for k in carriers:
            read = pv.read_tiff if k.endswith(".tif") else pv.read_png
            r1, r2 = read(self.work / k), read(work4 / k)
            self.assertNotEqual(r1["run_id"], r2["run_id"], k)
            self.assertEqual({x: v for x, v in r1.items() if x not in pv.RUN_KEYS},
                             {x: v for x, v in r2.items() if x not in pv.RUN_KEYS}, k)
            if k.endswith(".tif"):
                np.testing.assert_array_equal(tifffile.imread(self.work / k), tifffile.imread(work4 / k))
            else:
                from PIL import Image
                with Image.open(self.work / k) as i1, Image.open(work4 / k) as i2:
                    np.testing.assert_array_equal(np.asarray(i1), np.asarray(i2))


class TestReadOnlyAndFailures(unittest.TestCase):
    def test_read_only_sources(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            H.build_tree(src)
            files = [p for p in src.rglob("*") if p.is_file()]
            for p in files:
                os.chmod(p, stat.S_IREAD)
            try:
                before = H.census(src)
                cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
                code, _o, err = H.run_cli(["--config", str(cfg), "--steps", ALL])
                self.assertEqual(code, 0, err)
                self.assertEqual(H.census(src), before)
            finally:
                for p in files:
                    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)

    def test_failed_item_gives_exit_1_and_other_items_continue(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_zeiss(src / "ok.tif")
            (src / "bad.bmp").write_bytes(b"BM" + b"\x00" * 60)
            synth.write_sidecar(src / "bad.txt", synth.sidecar_text("bad.bmp"))
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
            code, _o, _e = H.run_cli(["--config", str(cfg), "--steps", ALL])
            self.assertEqual(code, 1)
            micro = read_csv(Path(d) / "w" / "catalog" / "micrographs.csv")
            status = {m["relpath"]: m["status"] for m in micro}
            self.assertEqual(status, {"ok.tif": "ok", "bad.bmp": "failed"})
            conv = read_csv(Path(d) / "w" / "convert" / "conversion.csv")
            self.assertEqual([c["status"] for c in conv], ["ok"])
            errs = read_csv(Path(d) / "w" / "catalog" / "errors.csv")
            self.assertTrue(any("its header cannot be read: it is damaged" in e["message"] for e in errs))

    def test_a_difference_that_only_the_second_reader_finds_fails(self):
        """Known issue 188: up to 1.4.0 the files were read back only with tifffile, which writes them; the README promises two readers."""
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_zeiss(src / "a.tif")
            synth.write_zeiss(src / "b.tif", frame=synth.content(seed=5))
            cfg = str(H.write_config(Path(d) / "c.yaml", [src], w))
            self.assertEqual(H.run_cli(["--config", cfg, "--steps", "catalog"])[0], 0)
            bad = next(m["id"] for m in read_csv(w / "catalog" / "micrographs.csv") if m["relpath"] == "a.tif")
            real = ometiff.readback.second_planes

            def one_pixel_other(path, dtype):
                planes = [np.array(p) for p in real(path, dtype)]
                if f"SEM micrograph {bad};".encode() in ometiff.readback.second_description(path):     # its name is a temporary one
                    planes[0][3, 4] ^= 1
                return planes
            with mock.patch.object(ometiff.readback, "second_planes", one_pixel_other):
                code, _o, err = H.run_cli(["--config", cfg, "--steps", "convert"])
            self.assertEqual(code, 1, err)
            conv = {c["id"]: c for c in read_csv(w / "convert" / "conversion.csv")}
            self.assertEqual({i: c["status"] == "ok" for i, c in conv.items()}, {i: i != bad for i in conv})
            row = conv[bad]
            self.assertEqual((len(conv), row["pixel_match"], row["pixel_sha256_readback"]), (2, "true", row["pixel_sha256_source"]))
            self.assertNotEqual(row["pixel_sha256_readback_2"], row["pixel_sha256_source"])
            self.assertIn("pixel SHA-256 of the read-back with Pillow differs from the source", row["message"])
            self.assertEqual([e["id"] for e in read_csv(w / "convert" / "errors.csv") if e["severity"] == "error"], [bad])
            self.assertEqual([p.stem for p in (w / "convert" / "tif").glob("*")], [i + ".ome" for i in conv if i != bad])   # no wrong file

    def test_a_hitachi_tiff_with_several_images_fails(self):
        """Only its first page was converted, with status ok and no message."""
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            f = synth.content()
            for name, second, options in (("pages", 255 - f, {}), ("other_size", f[:100, :100], {}),
                                          ("preview", f[::4, ::4], {"subfiletype": 1})):
                pair = synth.write_hitachi(src, name)
                with tifffile.TiffWriter(pair["image"]) as tif:
                    f[0, 0] += 1                                                 # three different files
                    tif.write(f, photometric="minisblack", metadata=None)
                    tif.write(second, photometric="minisblack", metadata=None, **options)
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])[0], 1)
            micro = {m["relpath"]: m for m in read_csv(w / "catalog" / "micrographs.csv")}
            self.assertEqual({k: m["status"] for k, m in micro.items()},
                             {"pages.tif": "failed", "other_size.tif": "failed", "preview.tif": "ok"})
            self.assertIn("2 images (pages)", micro["pages.tif"]["message"])
            self.assertEqual([c["status"] for c in read_csv(w / "convert" / "conversion.csv")], ["ok"])

    def test_an_ome_tiff_changed_after_convert_gives_no_png_and_no_measures(self):
        """`render` and `analyse`, run by themselves, made the picture and the measures of the changed file with status ok."""
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_zeiss(src / "a.tif")
            synth.write_zeiss(src / "b.tif", frame=synth.content(seed=5))
            cfg = str(H.write_config(Path(d) / "c.yaml", [src], w))
            self.assertEqual(H.run_cli(["--config", cfg, "--steps", "catalog,convert"])[0], 0)
            conv = read_csv(w / "convert" / "conversion.csv")
            tif = w / conv[0]["out_file"]
            whole = tif.read_bytes()
            with tifffile.TiffFile(tif) as t:
                at = t.pages.first.dataoffsets[0] + 3
            tif.write_bytes(whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1:])
            for step, table in (("render", "display_ranges.csv"), ("analyse", "image_quality.csv")):
                code, _o, err = H.run_cli(["--config", cfg, "--steps", step])
                self.assertEqual(code, 1, err)
                rows = {r["id"]: r for r in read_csv(w / step / table)}
                self.assertEqual([rows[c["id"]]["status"] for c in conv], ["failed", "ok"])
                self.assertIn("the OME-TIFF is not the file that convert verified", rows[conv[0]["id"]]["message"])
                self.assertEqual([e["id"] for e in read_csv(w / step / "errors.csv")], [conv[0]["id"]])
            self.assertFalse(list((w / "render" / "png").glob(conv[0]["id"] + "*")))
            self.assertEqual(H.run_cli(["--config", cfg, "--steps", "convert,render,analyse"])[0], 0)    # convert makes it again
            self.assertEqual({r["status"] for r in read_csv(w / "render" / "display_ranges.csv")}, {"ok"})

    def test_text_that_is_no_key_of_its_own_is_kept(self):
        """The second line of a user text, a repeated key and a line without '=' were in reader_notes.csv only."""
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_zeiss(src / "z.tif", tag=synth.czsem_bytes({"SV_USER_TEXT": "mouse 5\r\ntreated with B = 2"}))
            pair = synth.write_hitachi(src, "h")
            synth.write_sidecar(pair["sidecar"], synth.sidecar_text("h.tif", {"Comment": "first"})
                                + "Comment=second\r\nImageName=other.tif\r\nPixelSize=99\r\na lone line\r\n")
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])[0], 0)
            micro = {m["relpath"]: m for m in read_csv(w / "catalog" / "micrographs.csv")}
            self.assertEqual((micro["z.tif"]["user_text"], micro["h.tif"]["user_text"]), ("mouse 5", "first"))
            self.assertEqual(micro["h.tif"]["pixel_size_x_nm"], "12.5")
            meta = read_csv(w / "catalog" / "metadata_long.csv")
            n = 2 + len(synth.HITACHI_KEYS)
            kept = {m["key"].split(" (line ")[0]: m["value"] for m in meta if " (line " in m["key"]}
            self.assertEqual(kept, {"sv_user_text": "treated with B = 2", "Comment": "second", "ImageName": "other.tif",
                                    "PixelSize": "a lone line"})
            self.assertEqual([m["value"] for m in meta if m["key"] == f"PixelSize (line {n + 2})"], ["99"])
            self.assertFalse([r for r in read_csv(w / "catalog" / "reader_notes.csv") if "(line " in r["note"]])
            for c in read_csv(w / "convert" / "conversion.csv"):
                with tifffile.TiffFile(w / c["out_file"]) as t:
                    xml = t.ome_metadata
                self.assertEqual(c["n_map_entries"], c["n_vendor_keys"])
                for value in (["treated with B = 2"] if c["id"].startswith("zeiss") else ["second", "a lone line"]):
                    self.assertIn(f">{value}</M>", xml)

    def test_twin_keys_differ_not_paired(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_hitachi(src, "a_0001")
            synth.write_hitachi(src, "a_0001_raw", overrides={"AcceleratingVoltage": "3000 Volt"}, seed=3)
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog"])[0], 0)
            tw = read_csv(Path(d) / "w" / "catalog" / "twins.csv")
            self.assertEqual([(t["status"], t["differing_keys"]) for t in tw], [("keys_differ", "AcceleratingVoltage")])
            self.assertTrue(all(m["twin_of"] == "" for m in read_csv(Path(d) / "w" / "catalog" / "micrographs.csv")))

    def test_no_pixel_size_is_not_guessed(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_zeiss(src / "nopx.tif", tag=synth.czsem_bytes(drop=("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE")))
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", ALL])[0], 0)
            m = read_csv(Path(d) / "w" / "catalog" / "micrographs.csv")[0]
            self.assertEqual((m["pixel_size_x_nm"], m["magnification"]), ("", "1000"))
            self.assertIn("pixel_size_x_nm", m["missing_fields"])
            c = read_csv(Path(d) / "w" / "convert" / "conversion.csv")[0]
            self.assertEqual((c["status"], c["calibration"], c["readback_physical_size_x_um"]), ("ok", "missing", ""))
            b = read_csv(Path(d) / "w" / "render" / "scale_bars.csv")[0]
            self.assertEqual(b["drawn"], "false")

    def test_methods_text_gives_the_pressure_only_in_gas(self):
        row = {"vacuum_mode": "", "chamber_pressure_pa": ""}
        for mode, pressure, gas in (("High Vacuum", "4.5e-4", False), ("Hochvakuum", "0.0", False), ("Vide Elevé", "4.53e-4", False),
                                    ("Variable Pressure", "30", True), ("Variable Pressure", "", True), ("Extended Pressure", "300", True),
                                    ("Variabler Druck", "30", True), ("variable pressure", "50", True), ("high vacuum", "", False),
                                    ("", "30", False)):
            with self.subTest(mode=mode, pressure=pressure):
                self.assertEqual(report.in_gas(dict(row, vacuum_mode=mode, chamber_pressure_pa=pressure)), gas)

    def test_methods_text_and_summary_name_refused_sizes_as_refused(self):
        # one good Hitachi picture, one whose FOV contradicts its PixelSize, one Zeiss picture without a pixel size
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_hitachi(src, "a_1")
            synth.write_hitachi(src, "a_2", seed=2, overrides={"FOV": "99.0 \u03bcm"})
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "all"])[0], 1)
            methods = (w / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
            self.assertIn("nm (not used for 1, where the values in the file disagree), taken from the vendor metadata", methods)
            summary = (w / "report" / "summary.md").read_text(encoding="utf-8")
            self.assertIn("| no vendor pixel size | 0 |", summary)
            self.assertIn("| of these, treated as uncalibrated (no scale bar) | 1 |", summary)
            self.assertEqual(sorted(r["calibration_decision"] for r in read_csv(w / "report" / "acquisition_table.csv")),
                             ["refused_mismatch", "vendor"])
        good, bad, none = ({"pixel_size_x_nm": a, "calibration_decision": b} for a, b in
                           (("12.5", "vendor"), ("", "refused_sidecars"), ("", "missing")))
        for rows, text in (([good], "a pixel size of 12.5 nm, taken from"), ([bad], "no pixel size used, because the values in the files "
                           "disagree"), ([none], "the pixel size not recorded"), ([good, none], "12.5 nm (not recorded for 1), taken"),
                           ([bad, none], "no pixel size used (the values in the files disagree for 1, not recorded for 1)")):
            with self.subTest(text=text):
                self.assertIn(text, report.pixel_size_text(rows))
                self.assertEqual("taken from the vendor metadata" in report.pixel_size_text(rows), good in rows)

    def test_methods_text_says_how_many_had_a_landing_energy_and_a_mixed_signal(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            for i, tag in enumerate(({"DP_STAGE_BIAS_HIGH": "On", "AP_LANDING_ENERGY": "1.500 kV", "DP_MIXING": "Off"},
                                     {"DP_MIXING": "Off"}, {"DP_MIXING": "On"})):
                synth.write_zeiss(src / f"{i}.tif", frame=synth.content(seed=i), tag=synth.czsem_bytes(overrides=tag))
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            H.run_cli(["--config", str(cfg), "--steps", "catalog,report"])
            text = (w / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
            self.assertIn("landing energy with beam deceleration 1.5 kV (1 of 3 micrographs);", text)
            self.assertRegex(text, r"; mixed with the signal of \S+ in 1 of 3;")
            self.assertNotIn("second signal", text)

    def test_a_float_image_with_not_a_number_is_named_in_one_sentence(self):
        with tempfile.TemporaryDirectory() as d:
            frame = synth.content().astype(np.float32)
            frame[3, 4] = np.nan
            synth.write_zeiss(Path(d) / "src" / "a.tif", frame=frame)
            cfg = H.write_config(Path(d) / "c.yaml", [Path(d) / "src"], Path(d) / "w")
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog"])[0], 1)
            self.assertIn("the image holds pixels that are infinite or not a number",
                          (Path(d) / "w" / "catalog" / "errors.csv").read_text(encoding="utf-8"))

    def test_an_ome_tiff_without_a_row_is_named_in_analyse_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            for i in (1, 2):
                synth.write_zeiss(src / f"{i}.tif", frame=synth.content(seed=i))
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])[0], 0)
            (src / "2.tif").rename(Path(d) / "2.tif")
            code, out, _err = H.run_cli(["--config", str(cfg), "--steps", "catalog,analyse,report"])
            self.assertEqual(code, 1)
            text = (w / "analyse" / "errors.csv").read_text(encoding="utf-8")
            self.assertIn("the OME-TIFF is of an earlier run: catalog/micrographs.csv has no row for it", text)
            self.assertNotIn("KeyError", text)
            self.assertRegex(out, r"report: error: zeiss_\w+: an OME-TIFF or a picture of an earlier run")

    def test_an_ome_tiff_that_fails_its_check_does_not_stay(self):
        with tempfile.TemporaryDirectory() as d:
            synth.write_zeiss(Path(d) / "src" / "a.tif")
            cfg = H.write_config(Path(d) / "c.yaml", [Path(d) / "src"], Path(d) / "w")
            real = ometiff.verify
            with mock.patch.object(ometiff, "verify", lambda *a: dict(real(*a), pixel_match=False)):
                code, out, _err = H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])
            self.assertEqual(code, 1)
            self.assertNotIn("of an earlier run", out)
            self.assertEqual(list((Path(d) / "w" / "convert" / "tif").iterdir()), [])
            self.assertEqual([r["status"] for r in read_csv(Path(d) / "w" / "convert" / "conversion.csv")], ["failed"])

    def test_methods_text_names_dates_that_were_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            for case, dates, text in (
                    ("day_first", ("12/03/2023", "25/03/2023", "26/03/2023"), " (date not read for 3; the microscope writes the day first)."),    # 12/03/2023 was 2023-12-03 up to 1.4.2 (426)
                    ("two_microscopes", ("12/03/2023", "25/03/2023"), " on 2023-12-03 (date not read for 1; one that "
                     "is not month/day/year was found: check the order of day and month here)."),
                    ("one_empty", ("07/25/2023", ""), " on 2023-07-25 (date not recorded for 1)."),
                    ("none_read", ("25-07-2023", "26-07-2023"), " (date not read for 2)."),
                    ("all_read", ("07/25/2023", "07/26/2023"), " between 2023-07-25 and 2023-07-26.")):
                src, w = Path(d) / case, Path(d) / f"w_{case}"
                for i, date in enumerate(dates):
                    synth.write_hitachi(src, f"a_{i}", seed=i, overrides={"Date": date, **({"SerialNumber": f"1-{i}"} if case == "two_microscopes" else {})})
                cfg = H.write_config(Path(d) / "c.yaml", [src], w)
                self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,report"])[0], 0)
                self.assertIn(text, (w / "report" / "METHODS_sem.md").read_text(encoding="utf-8"))

    def test_hitachi_overlay_twins_through_the_pipeline(self):
        # regression: the translucent Hitachi overlay is on both the annotated and the _raw image
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_hitachi(src, "ov_0001", raw_twin=True, overlay=16)
            synth.write_zeiss(src / "z.tif", frame=synth.add_smartsem_zone(synth.content(bright=True), 214, 38,
                                                                           below=2, clip_above="light"))
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])[0], 0)
            micro = {m["relpath"]: m for m in read_csv(Path(d) / "w" / "catalog" / "micrographs.csv")}
            kinds = {r["id"]: r["kind"] for r in read_csv(Path(d) / "w" / "catalog" / "databar.csv")}
            for rel in ("ov_0001.tif", "ov_0001_raw.tif"):
                m = micro[rel]
                self.assertEqual((m["databar_present"], m["databar_first_row"], m["valid_rows"]), ("true", "240", "240"))
                self.assertEqual(kinds[m["id"]], "translucent_overlay")
            self.assertEqual(micro["ov_0001.tif"]["twin_of"], micro["ov_0001_raw.tif"]["id"])
            z = micro["z.tif"]
            self.assertEqual((z["databar_first_row"], kinds[z["id"]]), ("214", "framed_panel"))
            conv = read_csv(Path(d) / "w" / "convert" / "conversion.csv")
            self.assertTrue(all(c["status"] == "ok" and c["databar_roi"] == "true" and c["ome_structure"] == "ok"
                                for c in conv))

    def test_a_linked_folder_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_zeiss(src / "a.tif")
            synth.write_zeiss(Path(d) / "elsewhere" / "b.tif", frame=synth.content(seed=2))
            try:
                for name in ("session", "left_out"):
                    (src / name).symlink_to(Path(d) / "elsewhere", target_is_directory=True)
            except OSError as err:                                               # Windows without the right to make links
                self.skipTest(f"no symbolic link could be made: {err}")
            cfg = H.write_config(Path(d) / "c.yaml", [src], w, exclude_globs=["left_out/*"])
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog"])[0], 0)
            self.assertEqual([f["relpath"] for f in read_csv(w / "catalog" / "files.csv")], ["a.tif"])
            errs = read_csv(w / "catalog" / "errors.csv")
            self.assertEqual([(Path(e["file"]).name, e["severity"]) for e in errs], [("session", "warning")])

    def test_databar_method_none(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_zeiss(src / "zone.tif", frame=synth.add_smartsem_zone(synth.content(), 200, 40))
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w", databar={"method": "none"})
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog"])[0], 0)
            m = read_csv(Path(d) / "w" / "catalog" / "micrographs.csv")[0]
            self.assertEqual((m["databar_present"], m["valid_rows"]), ("", str(synth.ROWS)))

    def test_methods_text_gives_the_pressure_of_a_zeiss_micrograph(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            for i, (rel, mode, pa) in enumerate((("low/a.tif", "Variable Pressure", "60 Pa"),
                                                 ("low/b.tif", "Variable Pressure", "80 Pa"),
                                                 ("low/c.tif", "High Vacuum", "1.23e-04 Pa"),
                                                 ("high/d.tif", "High Vacuum", "1.23e-04 Pa"))):
                synth.write_zeiss(src / rel, frame=synth.content(seed=i),
                                  tag=synth.czsem_bytes({"DP_VAC_MODE": mode, "AP_CHAMBER_PRESSURE": pa}))
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,report"])[0], 0)
            high, low = (w / "report" / "METHODS_sem.md").read_text(encoding="utf-8").split("folder `low`")
            self.assertIn("; vacuum High Vacuum, Variable Pressure at a chamber pressure of 60\u201380 Pa (2 of 3 micrographs); probe", low)
            self.assertIn("; vacuum High Vacuum; probe", high)                  # no pressure in high vacuum, as before

    def test_exclude_globs(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_zeiss(src / "keep.tif")
            synth.write_zeiss(src / "skip" / "x.tif", frame=synth.content(seed=8))
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w", exclude_globs=["skip/*"])
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog"])[0], 0)
            files = read_csv(Path(d) / "w" / "catalog" / "files.csv")
            self.assertEqual([f["relpath"] for f in files], ["keep.tif"])

    def test_methods_text_states_only_the_steps_that_ran(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            synth.write_zeiss(src / "a.tif", frame=synth.add_smartsem_zone(synth.content(), 200, 40))
            synth.write_zeiss(src / "b.tif", frame=synth.content(seed=2))
            cfg = str(H.write_config(Path(d) / "c.yaml", [src], w))

            def text(steps, code=0):
                self.assertEqual(H.run_cli(["--config", cfg, "--steps", steps])[0], code)
                t = (w / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
                return t[t.index("A burned-in"):t.index(" with SEmProc (")]

            self.assertEqual(text("catalog,report"), "A burned-in information bar was detected in 1 micrograph. "
                                                     "Files were catalogued")
            verified = "converted losslessly to OME-TIFF (pixel SHA-256 verified on read-back)"
            self.assertEqual(text("convert,render,report"), "A burned-in information bar was detected in 1 micrograph; its rows "
                             "were excluded from the rendered valid region but kept in the converted files. Files were "
                             f"catalogued and {verified} (2 of 2 converted)")
            self.assertIn("the rendered valid region and the image-quality measures but kept", text("analyse,report"))
            (src / "b.tif").unlink()                                             # catalogued, then gone: convert fails
            self.assertIn(f"catalogued and 1 of them {verified} (1 of 2 converted)", text("convert,report", 1))
            (src / "a.tif").unlink()
            self.assertTrue(text("convert,report", 1).endswith("Files were catalogued"))

    def test_step_needs_its_input(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            synth.write_zeiss(src / "a.tif")
            cfg = H.write_config(Path(d) / "c.yaml", [src], Path(d) / "w")
            code, _o, err = H.run_cli(["--config", str(cfg), "--steps", "convert"])
            self.assertEqual(code, 1)
            self.assertIn("run the 'catalog' step first", err)


if __name__ == "__main__":
    unittest.main()
