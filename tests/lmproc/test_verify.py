# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the step `verify` (lmproc/verify_cli.py): an existing OME-TIFF, written by any converter, checked
against its source.

Purpose
    `python -m lmproc verify --source S --series N --ome-tiff F --out O` runs the comparison that `convert` runs
    on its own output. These tests build source/file pairs from synthetic stacks and check the exit codes
    (0 verified, 1 not verified, 2 wrong input or refused layout), the records, that a difference which does not
    change the image is reported by class and passes, that each layout `convert` never writes is handled or
    refused by name, and that the checked file's bytes are unchanged.
Inputs
    synthetic OME-TIFF files written here with tifffile: the "source" (read by Bio-Formats, as a vendor file is)
    and the files to check, written as another converter would (no microscope data)
How to run
    python -m unittest discover -s tests/lmproc -p test_verify.py -v      (repository root, environment lmproc;
    every test needs Java and Bio-Formats and skips itself without them)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import re
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from test_failed_conversions import RENDER_CFG, java_missing, series_row  # noqa: E402

NAMES = ["DIC", "GFP"]
META = {"PhysicalSizeX": 0.25, "PhysicalSizeY": 0.25, "PhysicalSizeZ": 1.5, "TimeIncrement": 2.0,
        "TimeIncrementUnit": "s", "SignificantBits": 12}


def stack():
    """Z C Y X = 3 x 2 x 24 x 32, uint16, 12 significant bits."""
    return np.random.default_rng(11).integers(0, 4095, size=(3, 2, 24, 32), dtype=np.uint16)


def write_copy(path, data, axes="ZCYX", names=NAMES, **kw):
    """An OME-TIFF as another converter (tifffile) writes it."""
    import tifffile
    md = dict(META, axes=axes)
    if names is not None:
        md["Channel"] = {"Name": list(names)}
    tifffile.imwrite(path, data, metadata=md, photometric=kw.pop("photometric", "minisblack"), **kw)
    return path


def rewrite_description(path, change):
    """The same planes with a changed OME-XML, written to a new file of the same name in a new folder."""
    import tifffile
    with tifffile.TiffFile(path) as tf:
        planes, xml = [p.asarray() for p in tf.pages], tf.ome_metadata
    new = change(xml)
    assert new != xml, "the change did not alter the XML"
    out = os.path.join(tempfile.mkdtemp(prefix="lmproc_test_"), os.path.basename(path))
    with tifffile.TiffWriter(out, ome=False) as tw:
        for k, a in enumerate(planes):
            tw.write(a, description=new.encode("utf-8") if k == 0 else None, metadata=None, contiguous=False,
                     photometric="minisblack")
    return out


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class VerifyStep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                    # rule: nothing is deleted
        os.makedirs(os.path.join(cls.tmp, "src"))
        cls.data = stack()
        cls.source = write_copy(os.path.join(cls.tmp, "src", "source.ome.tif"), cls.data)
        cls.n = 0

    def run_verify(self, checked, source=None, series=0, out=None, via_cli=False):
        """Run the step; returns (exit code, record or None, rows)."""
        from lmproc import cli, verify_cli
        type(self).n += 1
        out = out or os.path.join(self.tmp, "out", f"run{self.n:02d}")
        argv = ["--source", source or self.source, "--series", str(series), "--ome-tiff", checked, "--out", out]
        code = cli.main(["verify"] + argv) if via_cli else verify_cli.main(argv)
        stem = verify_cli._stem(checked)
        jp, cp = os.path.join(out, stem + ".verify.json"), os.path.join(out, stem + ".verify.csv")
        if not os.path.exists(jp):
            return code, None, []
        with open(jp, encoding="utf8") as fh:
            rec = json.load(fh)
        with open(cp, encoding="utf8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        return code, rec, rows

    def copy_path(self, name):
        d = os.path.join(self.tmp, "files", name)
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, name + ".ome.tif")

    def failed(self, rows):
        return [r for r in rows if r["outcome"].startswith("FAIL")]

    # ---- pairs that verify ----------------------------------------------------------------------------------
    def test_identical_pair_written_by_another_converter_exits_0(self):
        f = write_copy(self.copy_path("same"), self.data)
        before = sha(f)
        code, rec, rows = self.run_verify(f, via_cli=True)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertEqual(rec["status"], "verified")
        self.assertEqual(rec["verification"]["tifffile"]["checks"]["planes_identical"], [6, 6])
        self.assertEqual(rec["verification"]["bioformats"]["checks"]["planes_identical"], [6, 6])
        self.assertTrue(rec["checked_file_unchanged"])
        self.assertEqual(sha(f), before)                                    # bytes unchanged
        self.assertEqual(rec["checked_file_sha256_before"], before)
        self.assertEqual(set(rows[0]), {"reader", "fact", "source_value", "file_value", "outcome"})

    def test_file_written_by_convert_exits_0(self):
        from lmproc import channels as ch
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        with Source(self.source) as src:
            info = src.series_info(0)
            row = series_row(os.path.join(self.tmp, "conv"), base="conv")
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=self.source)
            rep = convert_series(src, row, {"tiff": {"zlib_level": 6, "threads": 1, "tile": 512, "tile_above": 2048,
                                                     "bigtiff_above_gb": 3.5}, "render": RENDER_CFG},
                                 {}, {"lmproc": "test"})
        self.assertEqual(rep["status"], "ok")
        code, rec, rows = self.run_verify(rep["output"])
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))

    def test_another_compression_and_tiling_exit_0_and_are_listed_by_class(self):
        f = write_copy(self.copy_path("lzw_tiled"), self.data, compression="lzw", tile=(16, 16))
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        harmless = {r["fact"]: r for r in rows if r["outcome"].startswith("harmless")}
        self.assertIn("compression", harmless)
        self.assertIn("LZW", harmless["compression"]["file_value"])
        self.assertIn("tiling", harmless)
        self.assertIn("16x16", harmless["tiling"]["file_value"])
        self.assertIn("creator", harmless)

    def test_another_strip_layout_exits_0(self):
        f = write_copy(self.copy_path("strips"), self.data, rowsperstrip=5)
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertIn("strip_layout", {r["fact"] for r in rows if r["outcome"].startswith("harmless")})

    def test_another_plane_order_on_disk_exits_0_and_is_listed(self):
        """C Z instead of Z C on disk (DimensionOrder XYZCT): every plane is found by its Z, C and T."""
        f = write_copy(self.copy_path("czyx"), np.ascontiguousarray(self.data.transpose(1, 0, 2, 3)), axes="CZYX")
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        order = [r for r in rows if r["fact"] == "dimension_order"]
        self.assertTrue(order and all(r["outcome"] == "harmless: plane_order_on_disk" for r in order), order)
        self.assertNotEqual(rec["verification"]["tifffile"]["checks"]["plane_ifd"], list(range(6)))

    # ---- pairs that do not verify ---------------------------------------------------------------------------
    def test_one_pixel_changed_exits_1_and_names_the_plane(self):
        d = self.data.copy()
        d[1, 0, 5, 7] ^= 1                                                  # z 1, c 0
        f = write_copy(self.copy_path("one_pixel"), d)
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 1)
        self.assertEqual(rec["status"], "not verified")
        self.assertEqual(rec["verification"]["tifffile"]["checks"]["mismatched_planes_zct"], [[1, 0, 0]])
        self.assertEqual(rec["verification"]["bioformats"]["checks"]["mismatched_planes_zct"], [[1, 0, 0]])
        self.assertTrue(any("[[1, 0, 0]]" in r["outcome"] for r in self.failed(rows)))

    def test_wrong_pixel_size_exits_1(self):
        f = rewrite_description(write_copy(self.copy_path("px"), self.data),
                                lambda x: re.sub(r'PhysicalSizeX="[^"]*"', 'PhysicalSizeX="0.5"', x, count=1))
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 1)
        self.assertTrue(any(r["fact"] == "pixel size X (um)" for r in self.failed(rows)))

    def test_a_size_that_nothing_confirms_is_named_and_every_unit_is_read(self):
        """Sources without a second reading of the size: the command said VERIFIED and nothing else (since 1.4.1 one line for each axis).
        Inches and femtometres, which Bio-Formats can write, were not compared by tifffile."""
        import contextlib
        import io
        from lmproc import verify as V
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.run_verify(write_copy(self.copy_path("alone"), self.data))[0], 0)
        self.assertEqual(out.getvalue().count("NOT CONFIRMED: "), 3, out.getvalue())
        self.assertIn("pixels of the source: NOT CONFIRMED: they rest on Bio-Formats alone: no second decoder for .tif", out.getvalue())
        self.assertIn(f"pixel size X: NOT CONFIRMED: {META['PhysicalSizeX']:.6g} um rests on one reading of the source", out.getvalue())
        for unit, um in (("in", 25400.0), ("fm", 1e-9)):
            xml = (f'<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"><Pixels ID="Pixels:0" PhysicalSizeX="2" '
                   f'PhysicalSizeXUnit="{unit}"/></Image></OME>')
            self.assertEqual(V.ome_xml_facts(xml)["physical_um"]["x"], 2 * um)

    def test_missing_channel_name_exits_1(self):
        f = rewrite_description(write_copy(self.copy_path("noname"), self.data),
                                lambda x: x.replace(' Name="GFP"', "", 1))
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 1)
        self.assertTrue(any(r["fact"] == "channel names" for r in self.failed(rows)))

    def test_planes_in_another_logical_order_exit_1(self):
        d = self.data.copy()
        d[[0, 1], 0] = d[[1, 0], 0]                                          # z 0 and z 1 of channel 0 swapped
        f = write_copy(self.copy_path("swapped"), d)
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 1)
        self.assertEqual(sorted(rec["verification"]["tifffile"]["checks"]["mismatched_planes_zct"]),
                         [[0, 0, 0], [1, 0, 0]])

    # ---- wrong input ----------------------------------------------------------------------------------------
    def test_unreadable_file_exits_2(self):
        f = self.copy_path("garbage")
        with open(f, "wb") as fh:
            fh.write(np.random.default_rng(1).integers(0, 255, 4096, dtype=np.uint8).tobytes())
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 2)
        self.assertEqual(rec["status"], "refused")
        self.assertIn("unreadable", rec["reason"])

    def test_damaged_pixel_data_exit_1_with_a_record(self):
        """KNOWN_ISSUES 33: the header can be read, the compressed pixel data cannot. A traceback until then."""
        import tifffile
        f = write_copy(self.copy_path("damaged"), self.data, compression="zlib")
        with tifffile.TiffFile(f) as tf:
            page = tf.pages[2]
            at, n = page.dataoffsets[0], page.databytecounts[0]
        with open(f, "r+b") as fh:
            fh.seek(at)
            fh.write(b"\xff" * n)
        code, rec, rows = self.run_verify(f, via_cli=True)
        self.assertEqual((code, rec["status"]), (1, "not verified"))
        self.assertIn("pixel data can be decoded", [r["fact"] for r in self.failed(rows)])
        self.assertTrue(rec["verification"]["tifffile"]["error"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", f"run{self.n:02d}", "improc_manifest.json")))

    def test_pixel_data_that_only_bio_formats_cannot_decode_exit_1(self):
        """The file is opened by both: that is a result, not a refusal. A file that Bio-Formats cannot open is refused."""
        from unittest import mock

        from lmproc import verify as V
        f = write_copy(self.copy_path("damaged_for_one"), self.data, compression="zlib")
        with mock.patch.object(V, "verify_with_bioformats", side_effect=RuntimeError("java.io.IOException: bad tile")):
            code, rec, rows = self.run_verify(f)
        self.assertEqual((code, rec["status"]), (1, "not verified"))
        self.assertEqual([(r["reader"], r["fact"]) for r in self.failed(rows)], [("Bio-Formats", "pixel data can be decoded")])
        self.assertIn("bad tile", rec["verification"]["bioformats"]["error"])
        from lmproc import bf
        real = bf.Source

        def source(path, *a, **k):
            if os.path.basename(path) == os.path.basename(f):
                raise RuntimeError("unknown file format")
            return real(path, *a, **k)
        with mock.patch.object(V, "verify_with_bioformats", side_effect=RuntimeError("java.io.IOException: bad tile")), \
                mock.patch.object(bf, "Source", source):
            code, rec, _ = self.run_verify(f)
        self.assertEqual((code, rec["status"]), (2, "refused"))

    def test_memory_that_ran_out_says_nothing_about_the_file(self):
        """A correct file with one large strip per plane needs more than the default Java heap: refused with the advice,
        not called damaged. A file that tifffile found to differ stays not verified."""
        from unittest import mock

        from lmproc import verify as V
        heap = RuntimeError("java.lang.OutOfMemoryError: Java heap space")
        f = write_copy(self.copy_path("large"), self.data)
        for reader, error, words in (("verify_with_bioformats", heap, "larger --jvm-heap"),
                                     ("verify_with_bioformats", MemoryError("cannot allocate"), "the memory of the computer"),
                                     ("verify_with_tifffile", MemoryError("cannot allocate"), "the memory of the computer")):
            with self.subTest(reader), mock.patch.object(V, reader, side_effect=error):
                code, rec, _ = self.run_verify(f)
                self.assertEqual((code, rec["status"]), (2, "refused"))
                self.assertIn(words, rec["reason"])
        other = self.data.copy()
        other[0, 0, 0, 0] += 1
        with mock.patch.object(V, "verify_with_bioformats", side_effect=heap):
            code, rec, _ = self.run_verify(write_copy(self.copy_path("other"), other))
        self.assertEqual((code, rec["status"]), (1, "not verified"))

    def test_a_damaged_number_that_asks_for_too_much_memory_exit_1(self):
        """One wrong number in the directory of a plane: the readers ask for more memory than there is. That is a damaged
        file and no lack of memory."""
        import contextlib
        from unittest import mock

        import tifffile
        from lmproc import convert  # noqa: F401  (before the stand-in below: it takes the name from lmproc.verify)
        from lmproc import verify as V
        for tag, reader, words in (("ImageWidth", "tifffile", "page 1 states 24 x 2147483647 x 1 (Y, X, samples)"),
                                   ("StripByteCounts", "Bio-Formats", "Requested array size exceeds VM limit")):
            f = write_copy(self.copy_path(f"damaged_{tag}"), self.data)
            with tifffile.TiffFile(f) as tf:
                t = tf.pages[1].tags[tag]
                at, n = t.valueoffset, {3: 2, 4: 4}[int(t.dtype)]
            self.assertEqual(n, 4, tag)
            with open(f, "r+b") as fh:
                fh.seek(at)
                fh.write((0x7fffffff).to_bytes(4, "little"))
            full = mock.patch.object(V, "verify_with_tifffile", side_effect=MemoryError("96 GiB"))      # not on every computer
            with full if reader == "tifffile" else contextlib.nullcontext():
                code, rec, rows = self.run_verify(f)
            self.assertEqual((code, rec["status"]), (1, "not verified"), tag)
            hit = [r for r in self.failed(rows) if (r["reader"], r["fact"]) == (reader, "pixel data can be decoded")]
            self.assertEqual(len(hit), 1, rows)
            self.assertIn(words, hit[0]["file_value"])

    def test_a_source_that_cannot_be_decoded_exits_2(self):
        from unittest import mock

        from lmproc import verify_cli
        f = write_copy(self.copy_path("source_damaged"), self.data)
        with mock.patch.object(verify_cli, "decode_source", side_effect=RuntimeError("java.io.EOFException")):
            code, rec, _ = self.run_verify(f)
        self.assertEqual((code, rec["status"]), (2, "refused"))
        self.assertIn("cannot decode series 0: RuntimeError: java.io.EOFException", rec["reason"])

    def test_an_incomplete_source_exits_2(self):
        """Bio-Formats can give zeros for what the source does not hold: a file with the same zeros is not "verified" by that."""
        from unittest import mock

        from lmproc import complete, verify_cli
        f = write_copy(self.copy_path("source_cut"), self.data)
        found = {"outcome": "incomplete", "reason": "the pixel data end at byte 9, the file has 5 bytes", "warning": ""}
        with mock.patch.object(complete, "check", return_value=found) as check:
            code, rec, _ = self.run_verify(f)
        check.assert_called_once_with(self.source)
        self.assertEqual((code, rec["status"]), (2, "refused"))
        self.assertIn("the source file is incomplete: the pixel data end at byte 9, the file has 5 bytes", rec["reason"])
        with mock.patch.object(complete, "check", side_effect=PermissionError("locked")):
            code, rec, _ = self.run_verify(f)
        self.assertEqual((code, "cannot be read: locked" in rec["reason"]), (2, True))
        out = io.StringIO()
        with mock.patch.object(complete, "check", return_value=dict(found, outcome="ends in zeros", warning="the last 5,000 bytes are zero")), \
                contextlib.redirect_stdout(out):
            code, rec, rows = self.run_verify(f)
        self.assertEqual((code, rec["source_check"]["outcome"]), (0, "ends in zeros"))      # as convert: compared, with a warning
        self.assertIn("WARNING the source: the last 5,000 bytes are zero", out.getvalue())
        self.assertEqual([r["outcome"] for r in rows if r["reader"] == "source"], ["not compared: the last 5,000 bytes are zero"])

    def test_a_source_whose_planes_a_second_reader_does_not_confirm_exits_2(self):
        """Known issue 176: an OME-TIFF with the mixed stacks that Bio-Formats made of an .nd2 was "verified", because the source was decoded
        by Bio-Formats only."""
        from unittest import mock

        from lmproc import verify as V
        f = write_copy(self.copy_path("mixed"), self.data)
        rec = {"decoder": "nd2 0", "status": "MISMATCH", "passed": False, "reason": "the file holds 11 time point(s), and Bio-Formats gives 1"}
        with mock.patch.object(V, "second_decoder_check", return_value=rec) as check:
            code, got, _ = self.run_verify(f)
        self.assertEqual((code, got["status"]), (2, "refused"))
        self.assertIn("are not confirmed by a second reader, so nothing was compared with them: the file holds 11 time point(s)", got["reason"])
        source, ext, info, zct, hashes = check.call_args.args[:5]
        self.assertEqual((source, ext, len(zct), len(hashes)), (self.source, ".tif", 6, 6))
        for passed, outcome in ((True, "pass"), (None, "not compared: no such reader")):
            with mock.patch.object(V, "second_decoder_check", return_value=dict(rec, passed=passed, reason="no such reader")):
                code, got, rows = self.run_verify(f)
            self.assertEqual((code, got["source_second_decoder"]["passed"]), (0, passed))
            self.assertEqual([r["outcome"] for r in rows if r["fact"] == "planes of the source, by a second reader"], [outcome])

    def test_the_first_line_and_the_table_name_what_no_second_reader_compared(self):
        """Known issue 273: the first line said VERIFIED alike with and without a second reader, and the table said "pass" for a source of which
        some planes were never recorded."""
        from lmproc import verify as V
        f = write_copy(self.copy_path("first_line"), self.data)
        rec = {"decoder": "czifile 0", "status": "identical", "passed": True, "reason": ""}
        for extra, first, rows_wanted in (
                ({}, "VERIFIED: ", []),
                ({"status": "not compared", "passed": None, "reason": "czifile is not installed"}, "VERIFIED AGAINST BIO-FORMATS ALONE: ", []),
                ({"planes_not_recorded": 2, "planes_incomplete": 1, "planes_displaced": 3}, "VERIFIED: ",
                 ["not compared: 2 plane(s) are not", "not compared: 1 plane(s) are only", "not compared: 3 plane(s) hold"]),
                ({"chunks_not_stored": 4, "chunks_in_planes": 9}, "VERIFIED: ", ["not compared: 4 block(s) of the 9 are not in the source"])):
            with self.subTest(extra=extra), mock.patch.object(V, "second_decoder_check", return_value=dict(rec, **extra)):
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    code, _, rows = self.run_verify(f)
                self.assertEqual(code, 0)
                self.assertTrue([x for x in said.getvalue().splitlines() if "VERIFIED" in x][0].startswith(first), said.getvalue())
                found = [r["outcome"] for r in rows if r["fact"].endswith(" (source)")]
                self.assertEqual([a[:len(b)] for a, b in zip(found, rows_wanted, strict=True)], rows_wanted)

    def test_series_out_of_range_exits_2(self):
        code, rec, _ = self.run_verify(write_copy(self.copy_path("series"), self.data), series=3)
        self.assertEqual(code, 2)
        self.assertIn("--series 3", rec["reason"])

    def test_output_folder_inside_the_repository_or_the_source_folder_exits_2(self):
        f = write_copy(self.copy_path("outs"), self.data)
        for out in (os.path.join(REPO, "_verify_out_never_created"), os.path.join(self.tmp, "src", "o")):
            with self.subTest(out=out):
                code, rec, _ = self.run_verify(f, out=out)
                self.assertEqual(code, 2)
                self.assertIsNone(rec)
                self.assertFalse(os.path.exists(out))

    def test_wrong_command_line_exits_2(self):
        from lmproc import verify_cli
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(verify_cli.main(["--source", self.source]), 2)

    # ---- layouts that convert never writes (step 7) ---------------------------------------------------------
    def test_bigtiff_is_handled(self):
        f = write_copy(self.copy_path("big"), self.data, bigtiff=True)
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertTrue(rec["layout"]["bigtiff"])
        self.assertIn("bigtiff", {r["fact"] for r in rows if r["outcome"].startswith("harmless")})

    def test_sub_resolution_pyramid_is_handled_and_only_full_resolution_compared(self):
        import tifffile
        f = self.copy_path("pyramid")
        with tifffile.TiffWriter(f, ome=True) as tw:
            tw.write(self.data, subifds=1, metadata=dict(META, axes="ZCYX", Channel={"Name": NAMES}),
                     photometric="minisblack", tile=(16, 16))
            tw.write(self.data[..., ::2, ::2], subfiletype=1, photometric="minisblack", tile=(16, 16))
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertEqual(rec["layout"]["sub_resolutions"], 1)
        self.assertIn("full resolution only", rec["resolution_compared"])
        self.assertTrue(any(r["fact"] == "sub_resolutions" and "only the full resolution" in r["outcome"]
                            for r in rows))

    def test_several_series_in_one_file_are_refused(self):
        import tifffile
        f = self.copy_path("two_series")
        with tifffile.TiffWriter(f, ome=True) as tw:
            for _ in range(2):
                tw.write(self.data, metadata=dict(META, axes="ZCYX", Channel={"Name": NAMES}),
                         photometric="minisblack")
        code, rec, _ = self.run_verify(f)
        self.assertEqual(code, 2)
        self.assertIn("several series in one file", rec["reason"])

    def test_a_data_set_spread_over_several_files_is_refused(self):
        def other_file(xml):
            m = re.search(r"<TiffData[^>]*?(/>|>)", xml)
            uid = 'urn:uuid:00000000-0000-4000-8000-000000000001'
            td = m.group(0)
            if td.endswith("/>"):
                td2 = td[:-2] + f'><UUID FileName="part2.ome.tif">{uid}</UUID></TiffData>'
            else:
                td2 = td + f'<UUID FileName="part2.ome.tif">{uid}</UUID>'
            return xml[:m.start()] + td2 + xml[m.end():]
        f = rewrite_description(write_copy(self.copy_path("multi"), self.data), other_file)
        code, rec, _ = self.run_verify(f)
        self.assertEqual(code, 2)
        self.assertIn("several OME-TIFF files", rec["reason"])
        self.assertIn("part2.ome.tif", rec["reason"])

    def renamed(self, folder, data):
        """A copy of a file with the planes `data` that calls itself original.ome.tif, under the name renamed.ome.tif."""
        uid = "urn:uuid:00000000-0000-4000-8000-00000000000a"

        def own_name(xml):
            xml = re.sub(r"<UUID[^>]*>[^<]*</UUID>", "", re.sub(r' UUID="[^"]*"', "", xml))
            xml = re.sub(r"<TiffData([^>]*?)(/>|></TiffData>)",
                         rf'<TiffData\1><UUID FileName="original.ome.tif">{uid}</UUID></TiffData>', xml)
            return xml.replace("<OME ", f'<OME UUID="{uid}" ', 1)
        f = rewrite_description(write_copy(self.copy_path(folder), data), own_name)
        os.rename(f, os.path.join(os.path.dirname(f), "renamed.ome.tif"))
        return os.path.join(os.path.dirname(f), "renamed.ome.tif")

    def test_a_renamed_file_is_compared(self):
        """KNOWN_ISSUES 35: its OME-XML gives the earlier name with the file's own UUID."""
        code, rec, rows = self.run_verify(self.renamed("ren1", self.data))
        self.assertEqual((code, self.failed(rows)), (0, []))
        self.assertEqual(rec["layout"]["ome"]["renamed_from"], "original.ome.tif")
        changed = self.data.copy()
        changed[1, 0, 3, 3] += 1                             # both readers look at the renamed file itself
        code, rec, rows = self.run_verify(self.renamed("ren2", changed))
        self.assertEqual((code, {r["reader"] for r in self.failed(rows)}), (1, {"tifffile", "Bio-Formats"}))

    def test_a_renamed_file_beside_one_with_its_earlier_name_is_refused(self):
        """Bio-Formats reads the file that the OME-XML names, so a changed file would pass one of the two readers."""
        import shutil
        changed = self.data.copy()
        changed[1, 0, 3, 3] += 1
        f = self.renamed("ren3", changed)
        shutil.copy(self.renamed("ren4", self.data), os.path.join(os.path.dirname(f), "original.ome.tif"))
        code, rec, _ = self.run_verify(f)
        self.assertEqual((code, rec["status"]), (2, "refused"))
        self.assertIn("Check a copy in a folder of its own", rec["reason"])

    def test_rgb_planar_and_interleaved_are_handled_single_sample_planes_refused(self):
        rgb = np.random.default_rng(12).integers(0, 255, size=(20, 24, 3), dtype=np.uint8)
        src = os.path.join(self.tmp, "src", "rgb_source.ome.tif")
        import tifffile
        tifffile.imwrite(src, rgb, photometric="rgb", metadata={"axes": "YXS", "PhysicalSizeX": 0.5,
                                                                "PhysicalSizeY": 0.5})
        inter = self.copy_path("rgb_interleaved")
        tifffile.imwrite(inter, rgb, photometric="rgb", compression="zlib",
                         metadata={"axes": "YXS", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
        planar = self.copy_path("rgb_planar")
        tifffile.imwrite(planar, np.ascontiguousarray(rgb.transpose(2, 0, 1)), photometric="rgb",
                         planarconfig="separate", metadata={"axes": "SYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
        single = self.copy_path("rgb_single_sample")
        tifffile.imwrite(single, np.ascontiguousarray(rgb.transpose(2, 0, 1)), photometric="minisblack",
                         metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
        code, rec, rows = self.run_verify(inter, source=src)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        code, rec, rows = self.run_verify(planar, source=src)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertIn("planar", rec["verification"]["tifffile"]["checks"]["rgb_sample_layout"])
        code, rec, _ = self.run_verify(single, source=src)
        self.assertEqual(code, 2)
        self.assertIn("single-sample planes", rec["reason"])

    def test_significant_bits_left_out_passes_only_when_the_source_uses_every_bit(self):
        drop = lambda xml: re.sub(r' SignificantBits="\d+"', "", xml)           # noqa: E731
        # the source holds 12 significant bits of 16: a file that leaves the attribute out loses that fact
        f = rewrite_description(write_copy(self.copy_path("bits12"), self.data), drop)
        code, rec, rows = self.run_verify(f)
        self.assertEqual(code, 1)
        self.assertIn("significant_bits", [r["fact"] for r in self.failed(rows)])
        # a source that uses all 16 bits: the same omission is reported as a harmless class and passes
        full = os.path.join(self.tmp, "src", "full_width.ome.tif")
        import tifffile
        tifffile.imwrite(full, self.data, photometric="minisblack",
                         metadata=dict({k: v for k, v in META.items() if k != "SignificantBits"},
                                       axes="ZCYX", Channel={"Name": NAMES}))
        f = write_copy(self.copy_path("bits16"), self.data)
        f = rewrite_description(f, drop)
        code, rec, rows = self.run_verify(f, source=full)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        self.assertIn("harmless: significant_bits_unstated",
                      [r["outcome"] for r in rows if r["fact"] == "significant_bits"])

    def test_a_value_the_source_does_not_state_is_listed_as_not_compared(self):
        import tifffile
        # source: no name for the second channel, no pixel size in Z; the file states both
        src = os.path.join(self.tmp, "src", "gaps.ome.tif")
        md = {k: v for k, v in META.items() if k != "PhysicalSizeZ"}
        tifffile.imwrite(src, self.data, photometric="minisblack",
                         metadata=dict(md, axes="ZCYX", Channel={"Name": ["DIC", None]}))
        with tifffile.TiffFile(src) as tf:
            self.assertNotIn("PhysicalSizeZ", tf.ome_metadata)
        f = write_copy(self.copy_path("gaps"), self.data)                     # names DIC, GFP; Z 1.5 um
        code, rec, rows = self.run_verify(f, source=src)
        self.assertEqual(code, 0, json.dumps(self.failed(rows), indent=1))
        out = {(r["reader"], r["fact"]): r["outcome"] for r in rows}
        nothing = rewrite_description(f, lambda xml: re.sub(r' PhysicalSizeZ(Unit)?="[^"]*"', "", xml))        # nor does this file: nothing is left unchecked
        code, _, rows = self.run_verify(nothing, source=src)
        self.assertEqual((code, {r["outcome"] for r in rows if r["fact"] == "pixel size Z (um)"}), (0, {"pass: neither states one"}))
        for reader in ("tifffile", "Bio-Formats"):
            self.assertIn("channels [1] not compared", out[(reader, "channel names")])
            self.assertTrue(out[(reader, "pixel size Z (um)")].startswith("not compared"))
            self.assertTrue(out[(reader, "unit Z")].startswith("not compared"))
        # a name that the source has must still be the same: the first channel renamed fails
        f = rewrite_description(f, lambda xml: xml.replace('Name="DIC"', 'Name="BF"'))
        code, rec, rows = self.run_verify(f, source=src)
        self.assertEqual(code, 1)
        self.assertIn("channel names", [r["fact"] for r in self.failed(rows)])

    def test_colours_wavelengths_magnification_and_date(self):
        """KNOWN_ISSUES 184: up to 1.4.0 a file with exchanged colours, another emission wavelength, magnification or date was VERIFIED
        without a row about it."""
        def full(xml):
            xml = xml.replace("<Image ", '<Instrument ID="Instrument:0"><Objective ID="Objective:0:0" NominalMagnification="63.0"/>'
                              '</Instrument><Image ', 1)
            xml = re.sub(r"(<Image [^>]*>)", r"\1<AcquisitionDate>2030-01-05T12:00:00</AcquisitionDate>", xml, count=1)
            xml = xml.replace("<Pixels ", '<InstrumentRef ID="Instrument:0"/><ObjectiveSettings ID="Objective:0:0"/><Pixels ', 1)
            xml = xml.replace('Name="DIC"', 'Name="DIC" Color="-1"')
            return xml.replace('Name="GFP"', 'Name="GFP" Color="16711935" EmissionWavelength="509" EmissionWavelengthUnit="nm" '
                                             'ExcitationWavelength="488" ExcitationWavelengthUnit="nm"')
        source = rewrite_description(write_copy(self.copy_path("full"), self.data), full)

        def facts(change):
            f = rewrite_description(source, change)
            code, _, rows = self.run_verify(f, source=source)
            return code, {r["fact"]: r["outcome"] for r in rows if r["reader"] == "OME-XML"}
        code, same = facts(lambda x: x.replace('Name="Image0"', 'Name="another"').replace("2030-01-05T12:00:00", "2030-01-05T12:00:00.250")
                           .replace('"509"', '"0.509"').replace('EmissionWavelengthUnit="nm"', 'EmissionWavelengthUnit="µm"'))
        self.assertEqual((code, same.pop("image name")), (0, "harmless: image_name"))
        self.assertEqual({v.split(";")[0] for v in same.values()}, {"pass"}, same)
        self.assertEqual(len(same), 5, same)
        for time, outcome in (("11:59:59", "pass"), ("11:59:58", "FAIL")):              # one program cuts off the fraction of a second
            self.assertTrue(facts(lambda x: x.replace("T12:00:00", "T" + time))[1]["acquisition date"].startswith(outcome), time)
        for change, fact in ((lambda x: x.replace('Color="-1"', 'Color="16711935"'), "channel colours"),
                             (lambda x: x.replace('"509"', '"610"'), "emission wavelengths (nm)"),
                             (lambda x: x.replace('"63.0"', '"40.0"'), "magnification of the objective"),
                             (lambda x: x.replace("2030-01-05T12", "2030-01-05T17"), "acquisition date")):
            code, got = facts(change)
            self.assertEqual((code, [k for k, v in got.items() if v.startswith("FAIL")]), (1, [fact]), got)
        code, got = facts(lambda x: x.replace('"488"', '"561"'))
        self.assertEqual(code, 0)
        self.assertTrue(got["excitation wavelengths (nm)"].startswith("not compared: differs"), got)
        code, got = facts(lambda x: re.sub(r' (Color|EmissionWavelength|EmissionWavelengthUnit)="[^"]*"', "", x))
        self.assertEqual((code, got["channel colours"], got["emission wavelengths (nm)"]),
                         (0, "not compared: the file states none", "not compared: the file states none"))

    def test_the_times_of_the_planes(self):
        """Up to 1.4.0 other times were neither compared nor named. They are proved for .oir and .czi only (test_plane_times), so here one that
        differs is listed and named, and one that the file leaves out, which OME allows, is listed."""
        def times(factor):
            def change(xml):
                planes = "".join(f'<Plane TheZ="{i // 2}" TheC="{i % 2}" TheT="0" DeltaT="{1.5 * i * factor}" ExposureTime="0.25"/>' for i in range(6))
                return re.sub(r"<Plane [^>]*/>", "", xml).replace("</Pixels>", planes + "</Pixels>")
            return rewrite_description(write_copy(self.copy_path(f"times{factor}"), self.data), change)
        source = times(1)
        out = io.StringIO()
        for checked, code, said, row in ((times(1.0), 0, "", None), (times(60), 0, "DeltaT (s) of plane Z 0, C 1, T 0: not compared: differs",
                                                                     ("1.5", "90.0")),
                                         (write_copy(self.copy_path("no_times"), self.data), 0, "", ("", ""))):
            out.truncate(0)
            with contextlib.redirect_stdout(out):
                got, _, rows = self.run_verify(checked, source=source)
            found = [r for r in rows if r["fact"].startswith(("DeltaT", "ExposureTime"))]
            self.assertEqual((got, said in out.getvalue(), "DeltaT" in out.getvalue()), (code, True, bool(said)), out.getvalue())
            self.assertEqual([(r["source_value"], r["file_value"]) for r in found[:1]], [row] if row else [], found)
        self.assertEqual({(r["fact"], r["outcome"]) for r in found}, {(f"{f} (s) of 6 of 6 planes", "not compared: the file states none")
                                                                      for f in ("DeltaT", "ExposureTime")})

    def test_times_that_are_no_number(self):
        """NaN beside NaN is no difference, and a NaN among the times does not change how exactly the others are compared."""
        def times(name, *delta):
            planes = "".join(f'<Plane TheZ="{i // 2}" TheC="{i % 2}" TheT="0" DeltaT="{v}"/>' for i, v in enumerate(delta))
            return rewrite_description(write_copy(self.copy_path(name), self.data),
                                       lambda xml: re.sub(r"<Plane [^>]*/>", "", xml).replace("</Pixels>", planes + "</Pixels>"))
        source = times("numbers", "NaN", 0.1, 1000.0, 0.2, 0.3, 0.4)
        for name, first, second, found in (("same", "NaN", 0.10005, []), ("first", 0.0, 0.1, [("NaN", "0.0")]), ("second", "NaN", 0.2, [("0.1", "0.2")])):
            code, _, rows = self.run_verify(times(name, first, second, 1000.0, 0.2, 0.3, 0.4), source=source)
            got = [(r["source_value"].replace("nan", "NaN"), r["file_value"]) for r in rows if r["fact"].startswith("DeltaT")]
            self.assertEqual((code, got), (0, found), name)

    def test_a_time_between_time_points_that_the_source_does_not_state(self):
        def without(xml):
            return re.sub(r' TimeIncrement(Unit)?="[^"]*"', "", xml)
        stated, same = (write_copy(self.copy_path(name), self.data) for name in ("interval", "same_interval"))
        none, neither = (rewrite_description(write_copy(self.copy_path(name), self.data), without) for name in ("no_interval", "neither"))
        for checked, source, line in ((stated, none, True), (neither, none, False), (same, stated, False)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = self.run_verify(checked, source=source)[0]
            self.assertEqual((code, "time between time points: NOT CHECKED: the source states none, or the image has one time point; the file says 2.0 s" in out.getvalue()),
                             (0, line), out.getvalue())

    def test_the_bits_that_the_source_states(self):
        """KNOWN_ISSUES 100: Bio-Formats writes 16 significant bits for .czi images of 12, although it reads the 12: a file with 12 is right."""
        from lmproc import bf
        real = bf.Source.pixel_facts

        def sixteen(src, s):
            return dict(real(src, s), **({"significant_bits": 16} if str(src.path) == self.source else {}))
        for bits, code in ((12, 0), (16, 0), (14, 1)):
            f = rewrite_description(write_copy(self.copy_path(f"stated{bits}"), self.data),
                                    lambda x, b=bits: x.replace('SignificantBits="12"', f'SignificantBits="{b}" '))
            with mock.patch.object(bf.Source, "pixel_facts", sixteen):
                got, _, rows = self.run_verify(f)
            self.assertEqual((got, [r["source_value"] for r in rows if r["fact"] == "significant bits that the source states"]),
                             (code, ["12"] if bits == 12 else []), self.failed(rows))

    def test_the_file_compared_with_itself(self):
        code, rec, _ = self.run_verify(self.source)
        self.assertEqual(code, 2)
        self.assertIn("are the same file", rec["reason"])

    def test_the_emission_wavelengths_of_a_vsi_are_listed_and_not_judged(self):
        from lmproc import verify_cli
        none = dict(colour=[None], emission_nm=[None], excitation_nm=[None], magnification=None, name=None, date=None)
        rows = {ext: verify_cli.description_rows(dict(none, emission_nm=[670.0]), dict(none, emission_nm=[610.0]), ext)[0]["outcome"]
                for ext in (".vsi", ".czi")}
        self.assertTrue(rows[".vsi"].startswith("not compared: differs"))
        self.assertEqual(rows[".czi"], "FAIL")

    def test_an_earlier_record_is_moved_aside_not_overwritten(self):
        f = write_copy(self.copy_path("twice"), self.data)
        out = os.path.join(self.tmp, "out", "twice")
        self.run_verify(f, out=out)
        self.run_verify(f, out=out)
        kept = sorted(k.split("__", 1)[1] for k in os.listdir(os.path.join(out, "_superseded")))
        # the earlier record, table and provenance manifest are kept; the new ones are in the folder
        self.assertEqual(kept, ["improc_manifest.json", "twice.verify.csv", "twice.verify.json"])
        self.assertTrue(os.path.isfile(os.path.join(out, "twice.verify.json")))


class PlaneLayout(unittest.TestCase):
    """lmproc.verify.ome_plane_layout: the TiffData rules (no Java)."""

    def xml(self, tiffdata, order="XYCZT", z=2, c=2, t=1, images=1, root_uuid=""):
        pix = (f'<Pixels ID="Pixels:0" DimensionOrder="{order}" Type="uint8" SizeX="4" SizeY="4" SizeZ="{z}" '
               f'SizeC="{c}" SizeT="{t}">' + "".join(f'<Channel ID="Channel:0:{k}" SamplesPerPixel="1"/>'
                                                     for k in range(c)) + tiffdata + "</Pixels>")
        img = "".join(f'<Image ID="Image:{k}">{pix}</Image>' for k in range(images))
        u = f' UUID="{root_uuid}"' if root_uuid else ""
        return f'<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"{u}>{img}</OME>'

    def test_without_tiffdata_ifd_i_is_plane_i_in_dimension_order(self):
        from lmproc.verify import ome_plane_layout
        lay = ome_plane_layout(self.xml(""))
        self.assertEqual(lay["plane_ifd"], {(0, 0, 0): 0, (1, 0, 0): 2, (0, 1, 0): 1, (1, 1, 0): 3})
        lay = ome_plane_layout(self.xml("", order="XYZCT"))
        self.assertEqual(lay["plane_ifd"], {(0, 0, 0): 0, (1, 0, 0): 1, (0, 1, 0): 2, (1, 1, 0): 3})

    def test_tiffdata_with_ifd_and_first_indices(self):
        from lmproc.verify import ome_plane_layout
        td = ('<TiffData IFD="3" FirstZ="0" FirstC="0" FirstT="0" PlaneCount="1"/>'
              '<TiffData IFD="0" FirstZ="1" FirstC="1" PlaneCount="1"/>'
              '<TiffData IFD="1" FirstZ="0" FirstC="1"/><TiffData IFD="2" FirstZ="1" FirstC="0"/>')
        lay = ome_plane_layout(self.xml(td))
        self.assertEqual(lay["plane_ifd"], {(0, 0, 0): 3, (1, 1, 0): 0, (0, 1, 0): 1, (1, 0, 0): 2})

    def test_one_tiffdata_without_attributes_covers_every_plane(self):
        from lmproc.verify import ome_plane_layout
        self.assertEqual(len(ome_plane_layout(self.xml("<TiffData/>"))["plane_ifd"]), 4)

    def test_other_files_images_and_companion(self):
        from lmproc.verify import ome_plane_layout
        td = '<TiffData IFD="0" PlaneCount="4"><UUID FileName="b.ome.tif">urn:uuid:x</UUID></TiffData>'
        self.assertEqual(ome_plane_layout(self.xml(td), "a.ome.tif")["other_files"], ["b.ome.tif"])
        self.assertEqual(ome_plane_layout(self.xml(td), "b.ome.tif")["other_files"], [])
        self.assertEqual(ome_plane_layout(self.xml("", images=2))["images"], 2)
        own = self.xml(td).replace("<OME ", '<OME UUID="urn:uuid:x" ', 1)               # renamed, not another file
        self.assertIn('UUID="urn:uuid:x"', own)
        lay = ome_plane_layout(own, "a.ome.tif")
        self.assertEqual((lay["other_files"], lay["renamed_from"]), ([], "b.ome.tif"))
        two = own.replace(td, td + td.replace("b.ome.tif", "c.ome.tif"))                 # one UUID, two names
        lay = ome_plane_layout(two, "a.ome.tif")
        self.assertEqual((lay["other_files"], lay["renamed_from"]), (["b.ome.tif", "c.ome.tif"], ""))
        x = self.xml("").replace("<Image", '<BinaryOnly MetadataFile="m.companion.ome" UUID="urn:uuid:y"/><Image', 1)
        self.assertTrue(ome_plane_layout(x)["binary_only"])




class HarmlessClassesDocumented(unittest.TestCase):
    """Every class of lmproc.verify.HARMLESS_CLASSES is named in docs/lmproc/WORKFLOW.md, section 3.8 (no Java)."""

    def test_every_class_is_named_in_the_workflow_document(self):
        from lmproc.verify import HARMLESS_CLASSES
        with open(os.path.join(REPO, "docs", "lmproc", "WORKFLOW.md"), encoding="utf8") as fh:
            text = fh.read()
        section = text.split("### 3.8 `verify`", 1)[1].split("\n## ", 1)[0]
        for cls in HARMLESS_CLASSES:
            self.assertIn(f"| `{cls}` |", section, cls)


if __name__ == "__main__":
    unittest.main()
