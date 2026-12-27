# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_ometiff.py -- OME-TIFF written by emproc.sem.ometiff: offline structural checks
and an optional Bio-Formats check.

Covered (offline, no Java)
    * regression for the Bio-Formats fallback: ImageDescription is UTF-8 with a literal micro
      sign in PhysicalSizeXUnit/YUnit and no numeric character reference (with '&#181;m'
      Bio-Formats 8.0.0 opens the file with TiffDelegateReader and reports PhysicalSizeX = 1);
      vendor values with non-ASCII characters are kept literally;
    * check_structure passes for files with and without MapAnnotation, with and without the data-bar
      ROI, 8 and 16 bit, with and without pixel size; it flags character references, a wrong unit,
      missing TiffData, a dangling ROIRef and text that is not XML;
    * identical bytes when written twice.
Optional (skipped unless the environment variable EMPROC_SEM_SHOWINF names a program that behaves
    like Bio-Formats' showinf, from bftools 8.0.0)
    * showinf -nopix reports the OME-TIFF format for every variant above. This check needs Java and
      is run manually; see docs/emproc/sem/WORKFLOW.md (section convert).
      On Windows the conda bftools package ships only the POSIX shell script <env>/bin/showinf,
      which cmd.exe cannot run, so point the variable at a one-line .bat that calls the jar's
      loci.formats.tools.ImageInfo instead. WORKFLOW.md gives that file verbatim.
How to run (repository root)
    python -m unittest discover -s tests/emproc/sem -t tests/emproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import subprocess
import sys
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

from emproc import readback  # noqa: E402
from emproc.sem import ometiff  # noqa: E402
from emproc.sem.tables import pixel_sha256  # noqa: E402

synth = H.synth
PAIRS = [("ap_width", "Width = 4.000 \u00b5m"), ("ap_stage_at_t", "Stage at T = 54.0 \u00b0"), ("FOV", "4.00 \u03bcm")]


def variants(folder: Path) -> dict:
    """Write the variant set: (name -> path) with/without map, ROI, pixel size; 8/16 bit."""
    out = {}
    for name, frame, px, pairs, bar in (
            ("zeiss_bar_map", synth.content(), 0.0125, PAIRS, (200, 56)),
            ("zeiss_nobar_map", synth.content(), 0.0125, PAIRS, None),
            ("hitachi_bar_nomap", synth.content(seed=3), 0.0125, None, (240, 16)),
            ("hitachi16_nobar_nomap", synth.content(dtype=np.uint16), 0.0125, None, None),
            ("no_pixel_size", synth.content(), None, PAIRS, None)):
        p = folder / f"{name}.ome.tif"
        ometiff.write(p, frame, name=name, px_um=px, channel_name="SE", pairs=pairs, databar=bar)
        out[name] = p
    return out


def raw_description(path) -> bytes:
    with tifffile.TiffFile(path) as tif:
        return ometiff.description_bytes(tif)


class TestOmeStructure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.files = variants(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_utf8_literal_units_no_character_references(self):
        for name, p in self.files.items():
            data = raw_description(p)
            self.assertNotIn(b"&#", data, name)
            self.assertTrue(data.startswith(b"<?xml"), name)
            if name != "no_pixel_size":
                self.assertIn('PhysicalSizeXUnit="\u00b5m"'.encode("utf-8"), data, name)
                self.assertIn('PhysicalSizeYUnit="\u00b5m"'.encode("utf-8"), data, name)
            else:
                self.assertNotIn(b"PhysicalSizeX", data)
        data = raw_description(self.files["zeiss_bar_map"])
        self.assertIn("Stage at T = 54.0 \u00b0".encode("utf-8"), data)
        self.assertIn("4.00 \u03bcm".encode("utf-8"), data)

    def test_structure_passes_and_read_back(self):
        for name, p in self.files.items():
            self.assertEqual(ometiff.check_structure(raw_description(p)), [], name)
            px = None if name == "no_pixel_size" else 0.0125
            with tifffile.TiffFile(p) as tif:
                arr = tif.pages.first.asarray()
            v = ometiff.verify(p, pixel_sha256(arr), px)
            self.assertTrue(v["is_ome"] and v["pixel_match"] and v["physical_match"], name)
            self.assertEqual(v["structure_problems"], [], name)
        self.assertIn(b"<ROI ID=\"ROI:0\"", raw_description(self.files["zeiss_bar_map"]))
        self.assertNotIn(b"<ROI", raw_description(self.files["zeiss_nobar_map"]))

    def test_structure_flags_problems(self):
        good = raw_description(self.files["zeiss_bar_map"])
        cases = {
            "character reference": good.replace('"\u00b5m"'.encode("utf-8"), b'"&#181;m"'),
            "PhysicalSizeXUnit": good.replace('PhysicalSizeXUnit="\u00b5m"'.encode("utf-8"), b'PhysicalSizeXUnit="nm"'),
            "TiffData": good.replace(b'<TiffData IFD="0" PlaneCount="1"/>', b""),
            "points to nothing": good.replace(b'<ROIRef ID="ROI:0"/>', b'<ROIRef ID="ROI:9"/>'),
            "not well-formed": good.replace(b"</Pixels>", b""),
        }
        for fragment, data in cases.items():
            problems = ometiff.check_structure(data)
            self.assertTrue(any(fragment in pr for pr in problems), (fragment, problems))
        self.assertEqual(ometiff.check_structure("\u00e9".encode("latin-1")), ["ImageDescription is not UTF-8"])

    def test_a_second_reader_reads_every_file(self):
        """Up to 1.4.0 only tifffile read the file, which had written it: a fault that it makes and undoes would pass."""
        for name, p in self.files.items():
            px = None if name == "no_pixel_size" else 0.0125
            with tifffile.TiffFile(p) as tif:
                sha = pixel_sha256(tif.pages.first.asarray())
            v = ometiff.verify(p, sha, px)
            self.assertEqual((v["second_sha256"], v["second_problems"], v["second_note"]), (sha, [], ""), name)
            wrong = ometiff.second_read(p, sha, 0.025, "uint8" if "16" not in name else "uint16")
            self.assertEqual(wrong["second_problems"], ["physical pixel size read with Pillow differs"], name)
        good = synth.content()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.ome.tif"
            bad = good.copy()
            bad[3, 4] ^= 1                                                  # tifffile writes this and reads it as the source
            ometiff.write(p, bad, name="a", px_um=0.0125, channel_name="SE", pairs=PAIRS, databar=None)
            with mock.patch.object(tifffile.TiffPage, "asarray", lambda self, *a, **k: good):
                v = ometiff.verify(p, pixel_sha256(good), 0.0125)
            self.assertTrue(v["pixel_match"])
            self.assertEqual(v["second_problems"], ["pixel SHA-256 of the read-back with Pillow differs from the source"])
            p.write_bytes(p.read_bytes()[:200])
            self.assertIn("Pillow cannot read the file", ometiff.second_read(p, "", 0.0125, "uint8")["second_problems"][0])

    def test_the_second_reader_by_pixel_type(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.tif"
            for kind in ("uint8", "uint16", "int16", "int32", "float32", "float64", "uint32"):
                lim = np.iinfo(kind) if kind[0] in "ui" else np.finfo(kind)
                a = np.array([[[lim.min, 0, lim.max], [1, 2, 3]], [[4, 5, 6], [7, 8, lim.max]]], kind)
                tifffile.imwrite(p, a, photometric="minisblack", metadata=None, compression="zlib")
                self.assertEqual(readback.not_read(kind) == "", kind not in ("float64", "uint32"), kind)
                if not readback.not_read(kind):
                    self.assertTrue(np.array_equal(np.stack(list(readback.second_planes(p, kind))), a), kind)
                else:
                    self.assertIn("not read with Pillow", ometiff.second_read(p, "", None, kind)["second_note"])

    def test_without_pillow_the_file_is_kept_and_named(self):
        """An installation without the dependencies: the file is checked with tifffile and said to have one reader only."""
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, {"PIL": None}):
            good = synth.content()
            p = Path(d) / "a.ome.tif"
            ometiff.write(p, good, name="a", px_um=0.0125, channel_name="SE", pairs=PAIRS, databar=None)
            v = ometiff.verify(p, pixel_sha256(good), 0.0125)
        self.assertEqual((v["pixel_match"], v["second_sha256"], v["second_problems"], v["second_note"]),
                         (True, None, [], "not read with a second reader: Pillow is not installed"))

    def test_bytes_deterministic(self):
        with tempfile.TemporaryDirectory() as d:
            again = variants(Path(d))
            for name in self.files:
                self.assertEqual(self.files[name].read_bytes(), again[name].read_bytes(), name)


@unittest.skipUnless(os.environ.get("EMPROC_SEM_SHOWINF"), "optional: set EMPROC_SEM_SHOWINF to Bio-Formats showinf")
class TestBioFormatsOptional(unittest.TestCase):
    def test_bioformats_reads_ome_tiff(self):
        with tempfile.TemporaryDirectory() as d:
            for name, p in variants(Path(d)).items():
                r = subprocess.run([os.environ["EMPROC_SEM_SHOWINF"], "-nopix", "-no-upgrade", str(p)],
                                   capture_output=True, text=True, timeout=600)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("[OME-TIFF]", r.stdout, name)


if __name__ == "__main__":
    unittest.main()
