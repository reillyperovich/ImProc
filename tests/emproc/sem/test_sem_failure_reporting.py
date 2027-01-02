# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Failure reporting of the SEmProc readers (failure-path review, changed after 1.1.0, planned as 1.2.0;
docs/FAILURE_REVIEW.md rows Z1 and H1).

Purpose
    * Z1: bytes of a CZ_SEM tag that are neither UTF-8 nor cp1252 text become U+FFFD. Before the change the altered
      text went on without a word; now reader_notes.csv receives an anomaly that counts the replaced bytes. A tag in
      valid cp1252 (for example the micro sign 0xB5) gives no such anomaly.
    * H1: a .txt file that cannot be opened was treated as "not a sidecar", so the image it may describe became
      tiff_other without a word. Now hitachi.sniff_sidecar raises OSError and the catalogue writes the file as kind
      text_unreadable with a warning in errors.csv (exit code unchanged: warnings do not fail the step, as for an
      unreadable TIFF).
    * H1b: a SmartSEM TIFF whose CZ_SEM tag cannot be read (tifffile drops the tag and only logs it) became
      tiff_other without a word. The maintainer decided (2026-12-12) that an unreadable source file is skipped with
      a warning and does not fail the run; the catalogue now lists such a file as kind zeiss_tag_unreadable, with
      the message of tifffile, and writes a warning to errors.csv.
Inputs
    synthetic SmartSEM-like TIFF files and Hitachi sidecars written by emproc/sem/synthetic.py
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import logging
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402  (in the package since 1.2.0; was tests/emproc/sem/synth.py)

from emproc.sem import hitachi, ometiff, png, zeiss  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402


class TestZeissTagText(unittest.TestCase):
    def test_undecodable_bytes_are_reported(self):
        data = b"AP_WD\r\nWD = 5.000 mm\x81\x8d\r\nAP_MAG\r\nMag = 10.00 K X\r\n"
        entries, _unnamed, anomalies = zeiss.parse_cz_sem_bytes(data)
        self.assertEqual([e["key"] for e in entries], ["ap_wd", "ap_mag"])
        hits = [a for a in anomalies if "replaced by U+FFFD" in a]
        self.assertEqual(len(hits), 1, anomalies)
        self.assertTrue(hits[0].startswith("2 byte(s)"), hits[0])

    def test_valid_cp1252_gives_no_anomaly(self):
        data = b"AP_WIDTH\r\nWidth = 5.965 \xb5m\r\n"                     # 0xB5 = micro sign in cp1252
        entries, _unnamed, anomalies = zeiss.parse_cz_sem_bytes(data)
        self.assertEqual(entries[0]["unit"], "µm")
        self.assertEqual(anomalies, [])

    def test_in_the_catalogue(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_fail_"))
        src, work = base / "source", base / "work"
        synth.write_zeiss(src / "odd.tif", tag=synth.czsem_bytes() + b"AP_NOTE\r\nNote = a\x81b\r\n")
        cfg = H.write_config(base / "pipeline.yaml", [src], work)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)
        notes = read_csv(work / "catalog" / "reader_notes.csv")
        self.assertTrue(any("replaced by U+FFFD" in str(r.values()) for r in notes), notes)


class TestNoMicrograph(unittest.TestCase):
    def test_a_run_without_a_micrograph_fails(self):
        """Up to 1.4.0: exit code 0, and "Errors and warnings: none" in the summary."""
        for files in (0, 1):
            base = Path(tempfile.mkdtemp(prefix="semproc_none_"))
            (base / "source").mkdir()
            if files:
                (base / "source" / "other.txt").write_text("no image", encoding="utf-8")
            cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
            self.assertEqual(code, 1, out + err)
            self.assertIn(f"no micrograph was found among the {files} file(s)", out)
            self.assertIn("no micrograph was found", (base / "work" / "report" / "summary.md").read_text(encoding="utf-8"))
            self.assertEqual([r["severity"] for r in read_csv(base / "work" / "catalog" / "errors.csv")], ["error"] * (1 if files else 2))      # the empty folder, too


class TestPictureCutShort(unittest.TestCase):
    def test_it_does_not_stay_under_its_name(self):
        """A full disk ends the writing of the second PNG. Up to 1.4.0 the part that was written stayed as <id>__frame.png."""
        base = Path(tempfile.mkdtemp(prefix="semproc_full_"))
        synth.write_zeiss(base / "source" / "a.tif")
        synth.write_zeiss(base / "source" / "b.tif", synth.content(seed=5))
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        whole, made = png.write_png, []

        def write(path, img):
            whole(path, img)
            made.append(Path(path))
            if len(made) == 2:
                with open(path, "r+b") as fh:
                    fh.truncate(100)
                raise OSError(28, "No space left on device")

        with mock.patch.object(png, "write_png", side_effect=write):
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog,convert,render"])
        self.assertEqual((code, len(made)), (1, 4), out + err)
        rows = read_csv(base / "work" / "render" / "display_ranges.csv")
        self.assertEqual([r["status"] for r in rows].count("failed"), 1)
        good, = [r["id"] for r in rows if r["status"] == "ok"]
        folder = base / "work" / "render" / "png"
        self.assertEqual(sorted(p.name for p in folder.iterdir() if p.is_file()), [f"{good}__frame.png", f"{good}__valid.png"])

    def test_a_run_that_is_killed_leaves_the_earlier_picture_whole(self):
        """Up to 1.4.1 the PNG was written in its place: a killed run left a part of it under the name that the old table calls ok."""
        base = Path(tempfile.mkdtemp(prefix="semproc_killed_"))
        synth.write_zeiss(base / "source" / "a.tif")
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert,render"])[0], 0)
        files = [p for p in (base / "work").rglob("*") if p.suffix in (".png", ".tif")]
        before = {p: p.read_bytes() for p in files}
        self.assertEqual(len(files), 3)

        def killed(path, *_a, **_k):
            Path(path).write_bytes(b"a part")
            raise KeyboardInterrupt

        for module, name, step in ((png, "write_png", "render"), (ometiff, "write", "convert")):
            with self.subTest(step=step), mock.patch.object(module, name, side_effect=killed):
                with self.assertRaises(KeyboardInterrupt):
                    H.run_cli(["--config", str(cfg), "--steps", step])
                self.assertEqual({p: p.read_bytes() for p in files}, before)

    def test_one_that_is_open_elsewhere_does_not_stop_the_others(self):
        """The picture of an earlier run is open in another program: Windows refuses to replace and to move it. It is as it was, and named."""
        base = Path(tempfile.mkdtemp(prefix="semproc_open_"))
        synth.write_zeiss(base / "source" / "a.tif")
        synth.write_zeiss(base / "source" / "b.tif", synth.content(seed=5))
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog,convert,render"])
        self.assertEqual(code, 0, out + err)
        kept = sorted((base / "work" / "render" / "png").iterdir())
        locked, before, replace = kept[0], kept[0].read_bytes(), os.replace

        def refused(a, b, **kw):
            if Path(a) == locked or Path(b) == locked:
                raise PermissionError(13, "open in another program", str(b))
            replace(a, b, **kw)

        with mock.patch.object(os, "replace", refused):
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "render"])
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(locked.read_bytes(), before)
        rows = read_csv(base / "work" / "render" / "display_ranges.csv")
        self.assertEqual(sorted(r["status"] for r in rows), ["failed", "ok"])
        said = [r["message"] for r in read_csv(base / "work" / "render" / "errors.csv")]
        self.assertTrue([m for m in said if m.startswith(f"{locked.name} is of an earlier run and could not be moved")], said)
        self.assertEqual([p for p in locked.parent.iterdir() if p.suffix == ".tmp"], [])


class TestCatalogueNotWritten(unittest.TestCase):
    """A table of catalog is open in another program (Excel on Windows) or write-protected, and the pixel size was corrected since the run before.
    Up to 1.4.0 the later steps went on with the old table: a new picture with the old, wrong scale bar, status ok in every table."""

    def corrected(self):
        """Finished run of a Hitachi micrograph, whose text file then gets twice the pixel size and twice the field of view."""
        base = Path(tempfile.mkdtemp(prefix="semproc_locked_"))
        synth.write_hitachi(base / "source", "a")
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        self.assertEqual(code, 0, out + err)
        keys = dict(synth.HITACHI_KEYS)
        size, (width, unit) = float(keys["PixelSize"]), keys["FOV"].split(" ")
        synth.write_hitachi(base / "source", "a", overrides={"PixelSize": f"{2 * size}", "FOV": f"{2 * float(width)} {unit}"})
        return base / "work", cfg, size

    def outputs(self, work):
        return {k: v for k, v in H.census(work).items() if k.split("/")[0] in ("convert", "render", "analyse", "report")}

    def test_no_later_step_runs(self):
        from emproc.sem.steps import _common

        work, cfg, size = self.corrected()
        before, whole = self.outputs(work), _common.write_csv
        for table in ("files.csv", "micrographs.csv", "metadata_long.csv"):

            def write(path, rows, columns):
                if Path(path).name == table:
                    raise PermissionError(13, "open in another program", str(path))
                return whole(path, rows, columns)

            with self.subTest(table=table), mock.patch.object(_common, "write_csv", side_effect=write):
                code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
                self.assertEqual(code, 1, out + err)
                self.assertIn("PermissionError", err)
                self.assertIn("catalog did not finish", out)
                self.assertIn("A later step that is run alone stops until then", out)
                self.assertIn("summary: catalog FAILED, convert NOT RUN, render NOT RUN, analyse NOT RUN, report NOT RUN", out)
                self.assertEqual(self.outputs(work), before)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])               # the table is closed again
        self.assertEqual(code, 0, out + err)
        self.assertAlmostEqual(float(read_csv(work / "render" / "scale_bars.csv")[0]["pixel_size_nm"]), 2 * size, places=6)

    def test_a_refused_micrograph_does_not_stop_the_others(self):
        """catalog finished and names a failed item: that is no reason to stop."""
        base = Path(tempfile.mkdtemp(prefix="semproc_goes_on_"))
        synth.write_hitachi(base / "source", "a")
        synth.write_hitachi(base / "source", "b", seed=5, overrides={"PixelSize": "1"})
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        self.assertEqual(code, 1, out + err)
        self.assertIn("summary: catalog FAILED, convert ok, render ok, analyse ok, report ok", out)

    def test_another_step_that_ends_with_an_error_does_not_stop_the_others(self):
        from emproc.sem.steps import render

        base = Path(tempfile.mkdtemp(prefix="semproc_goes_on_"))
        synth.write_hitachi(base / "source", "a")
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        with mock.patch.object(render, "run", side_effect=OSError("x")):
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        self.assertEqual(code, 1, out + err)
        self.assertIn("summary: catalog ok, convert ok, render FAILED, analyse ok, report ok", out)
        # up to 1.4.1 summary.md said "Errors and warnings: none" after such a run
        said = (base / "work" / "report" / "summary.md").read_text(encoding="utf-8").split("## Errors and warnings")[1]
        self.assertIn("- render [error]: the step ended with FAILED in this run and did not finish: OSError: x. Its tables can be", said)
        self.assertNotIn("none", said)
        self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "all"])[0], 0)
        self.assertNotIn("FAILED", (base / "work" / "report" / "summary.md").read_text(encoding="utf-8"))


class TestTablesOfAStep(unittest.TestCase):
    """Since 1.4.2: errors.csv is written first, and names every file that must not be used."""

    def finished(self, n=1):
        base = Path(tempfile.mkdtemp(prefix="semproc_tables_"))
        for i in range(n):
            synth.write_hitachi(base / "source", f"m{i:02d}", seed=i + 1)
        cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        self.assertEqual(code, 0, out + err)
        return base, cfg

    def test_errors_csv_is_there_when_another_table_cannot_be_written(self):
        from emproc.sem.steps import _common

        base, cfg = self.finished()
        whole = _common.write_csv
        for table in ("display_ranges.csv", "errors.csv"):
            wrote = []

            def write(path, rows, columns):
                if Path(path).name == table:
                    raise PermissionError(13, "open in another program", str(path))
                wrote.append(Path(path).name)
                return whole(path, rows, columns)

            with self.subTest(table=table), mock.patch.object(_common, "write_csv", side_effect=write):
                code, out, err = H.run_cli(["--config", str(cfg), "--steps", "render"])
                self.assertEqual(code, 1, out + err)
                self.assertIn("PermissionError", err)
                self.assertEqual(wrote, ["errors.csv"] if table == "display_ranges.csv" else ["display_ranges.csv", "scale_bars.csv"])

    def test_every_earlier_file_is_named_in_errors_csv(self):
        base, cfg = self.finished(12)
        for p in list((base / "source").iterdir()):                       # all but the last micrograph are taken away
            if not p.name.startswith("m11"):
                p.unlink()
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
        said = [r["message"] for r in read_csv(base / "work" / "convert" / "errors.csv") if "of an earlier run" in r["message"]]
        self.assertEqual(len(said), 1, out + err)
        self.assertEqual(said[0].count(".ome.tif"), 11)
        self.assertIn(" and 1 more", [x for x in out.splitlines() if x.startswith("convert: WARNING: 11 OME-TIFFs")][0])


class TestMethodsText(unittest.TestCase):
    """METHODS_sem.md since 1.4.2: a folder of copies has a paragraph, and a tilted stage is named."""

    def test_folder_of_copies_and_tilt(self):
        import shutil

        for tilt, said in (("54.0 °", True), ("0.0 °", False)):
            base = Path(tempfile.mkdtemp(prefix="semproc_methods_"))
            synth.write_zeiss(base / "source" / "a" / "x.tif", tag=synth.czsem_bytes(overrides={"AP_STAGE_AT_T": tilt}))
            (base / "source" / "b").mkdir()
            shutil.copy(base / "source" / "a" / "x.tif", base / "source" / "b" / "y.tif")
            cfg = H.write_config(base / "pipeline.yaml", [base / "source"], base / "work")
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "all"])
            self.assertEqual(code, 0, out + err)
            text = (base / "work" / "report" / "METHODS_sem.md").read_text(encoding="utf-8")
            self.assertIn("## Source 0, folder `b`\n\nThe micrograph file here is a byte-identical copy of a file in another folder", text)
            self.assertEqual(text.count("byte-identical"), 1)
            self.assertEqual("The stage was tilted by 54 degrees for 1 micrograph;" in text, said)


class TestUnreadableText(unittest.TestCase):
    def test_sniff_raises_for_an_unreadable_file(self):
        folder = Path(tempfile.mkdtemp(prefix="semproc_fail_")) / "not_a_file.txt"
        folder.mkdir()                                  # opening a folder as a file fails on every platform
        with self.assertRaises(OSError):
            hitachi.sniff_sidecar(folder)

    def test_catalogue_warns_and_keeps_going(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_fail_"))
        src, work = base / "source", base / "work"
        synth.write_hitachi(src / "hitachi", "vp_0001")
        synth.write_zeiss(src / "zeiss" / "plain.tif")
        target = (src / "hitachi" / "vp_0001.txt").resolve()
        original = hitachi.sniff_sidecar

        def sniff(path, *a, **k):
            if Path(path).resolve() == target:
                raise PermissionError(13, "Permission denied", str(path))
            return original(path, *a, **k)

        cfg = H.write_config(base / "pipeline.yaml", [src], work)
        with mock.patch.object(hitachi, "sniff_sidecar", side_effect=sniff):
            code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)                         # a warning, as for an unreadable TIFF
        files = {Path(r["file"]).name: r for r in read_csv(work / "catalog" / "files.csv")}
        self.assertEqual(files["vp_0001.txt"]["kind"], "text_unreadable")
        self.assertIn("PermissionError", files["vp_0001.txt"]["note"])
        errs = [r for r in read_csv(work / "catalog" / "errors.csv") if Path(r["file"]).name == "vp_0001.txt"]
        self.assertEqual(len(errs), 1, errs)
        self.assertEqual(errs[0]["severity"], "warning")
        self.assertIn("may be an unrecognised [SemImageFile] sidecar", errs[0]["message"])


def damage_cz_sem_tag(path: Path) -> None:
    """Point the value offset of tag 34118 beyond the end of the file (classic TIFF entry: code, type, count, offset;
    2 + 2 + 4 + 4 bytes, little-endian as tifffile writes it), as a truncated or overwritten file would."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        entry = tif.pages.first.tags[zeiss.CZ_SEM_TAG].offset
    raw = bytearray(path.read_bytes())
    struct.pack_into("<I", raw, entry + 8, len(raw) + 4096)
    path.write_bytes(bytes(raw))


class TestDamagedZeissTag(unittest.TestCase):
    def test_catalogue_skips_with_a_warning(self):
        base = Path(tempfile.mkdtemp(prefix="semproc_fail_"))
        src, work = base / "source", base / "work"
        synth.write_zeiss(src / "good.tif")
        damage_cz_sem_tag(synth.write_zeiss(src / "damaged.tif"))
        handlers_before = list(logging.getLogger("tifffile").handlers)
        cfg = H.write_config(base / "pipeline.yaml", [src], work)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", "catalog"])
        self.assertEqual(code, 0, out + err)                         # skipped with a warning: the run does not fail
        files = {Path(r["file"]).name: r for r in read_csv(work / "catalog" / "files.csv")}
        self.assertEqual(files["damaged.tif"]["kind"], "zeiss_tag_unreadable")
        self.assertEqual(files["damaged.tif"]["vendor"], "zeiss")
        self.assertIn("34118", files["damaged.tif"]["note"])
        self.assertEqual(files["good.tif"]["kind"], "zeiss_tiff")      # the readable micrograph is processed as before
        errs = [r for r in read_csv(work / "catalog" / "errors.csv") if Path(r["file"]).name == "damaged.tif"]
        self.assertEqual(len(errs), 1, errs)
        self.assertEqual(errs[0]["severity"], "warning")
        self.assertIn("CZ_SEM tag (34118) present but not readable, so the micrograph is skipped", errs[0]["message"])
        rows = read_csv(work / "catalog" / "micrographs.csv")
        self.assertEqual([Path(r["file"]).name for r in rows], ["good.tif"])
        self.assertEqual(logging.getLogger("tifffile").handlers, handlers_before)   # the capture is removed again


if __name__ == "__main__":
    unittest.main()
