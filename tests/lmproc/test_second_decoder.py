# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second, independent decode of the source (lmproc.verify.second_decode_lif, second_decoder_check;
used by `convert` for every Leica .lif series and by lmproc.tools.crosscheck_lif).

Purpose
    For a .lif source, liffile decodes every plane a second time and each plane must give the SHA-256 that
    Bio-Formats gave. These tests show that agreement passes and is recorded; that a disagreement fails the
    conversion (FAILED file name, status FAILED_VERIFICATION, exit code 1 of `python -m lmproc`) and names the
    plane with both digests; that a non-LIF source, an image that liffile cannot give as the same planes, and a
    switched-off second decode are recorded as "not compared" (never as passed); and that the image is paired
    with its series by UniqueID, else by path and occurrence.
Inputs
    no Leica file: liffile is replaced by a stand-in that serves planes from a numpy array (the same array as the
    synthetic source, or one with a changed pixel, to simulate a disagreement). The Bio-Formats side is real
    where Java is available: a synthetic OME-TIFF source written here with tifffile, catalogued as ".lif".
How to run
    python -m unittest discover -s tests/lmproc -p test_second_decoder.py -v    (repository root, environment
    lmproc; the classes that need Java skip themselves without it)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from test_failed_conversions import RENDER_CFG, java_missing, series_row  # noqa: E402

from lmproc import verify as V  # noqa: E402


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


class StandInImage:
    """liffile.LifImage stand-in: planes of `data` with the axes `dims`. frame() returns one plane: as in liffile,
    the innermost two axes (and S for RGB), whatever their names."""

    def __init__(self, data, dims, path="Series001", uuid=None, flim=False, fail_at=None):
        self._data, self.dims, self.path, self.uuid, self.is_flim = data, tuple(dims), path, uuid, flim
        self.shape, self.dtype, self.name, self._fail_at = data.shape, data.dtype, path.split("/")[-1], fail_at
        self.frames_read = 0

    def frame(self, **idx):
        if self._fail_at is not None and self.frames_read == self._fail_at:
            raise ValueError("compressed memory block")
        self.frames_read += 1
        frame_axes = [d for d in self.dims if d != "S"][-2:] + ["S"]
        sel = tuple(slice(None) if d in frame_axes else idx.get(d, 0) for d in self.dims)
        return self._data[sel]


class StandInLif:
    def __init__(self, images):
        self.images = images
        self.closed = False

    def close(self):
        self.closed = True


def info_of(size_z=1, size_c=2, size_t=1, y=6, x=7, rgb=1, pixel_type="uint16", name="Series001"):
    n = size_z * (size_c // rgb) * size_t
    return dict(name=name, size_z=size_z, size_c=size_c, size_t=size_t, size_y=y, size_x=x, rgb_channel_count=rgb,
                pixel_type=pixel_type, image_count=n)


class SecondDecodeLif(unittest.TestCase):
    """The shared function on stand-ins (no Java, no Leica file)."""

    def setUp(self):
        self.data = np.random.default_rng(5).integers(0, 4095, size=(3, 2, 6, 7), dtype=np.uint16)   # Z C Y X
        self.info = info_of(size_z=3, size_c=2)
        self.zct = [(z, c, 0) for z in range(3) for c in range(2)]
        self.bf = [sha(self.data[z, c]) for z, c, _ in self.zct]

    def run_on(self, image, uid="u-1", occurrence=0, info=None, bf=None):
        return V.second_decode_lif("x.lif", info or self.info, self.zct, bf or self.bf, uid, occurrence,
                                   lif=StandInLif([image]))

    def test_agreement_passes_and_is_recorded(self):
        rec = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"], rec["planes"], rec["match"]), ("identical", True, 6, "uuid"))
        self.assertEqual(rec["liffile_dims"], "ZCYX")
        self.assertTrue(rec["decoder"].startswith("liffile"))
        self.assertIn("seconds", rec)

    def test_one_pixel_disagreeing_fails_and_names_the_plane_with_both_digests(self):
        other = self.data.copy()
        other[2, 1, 3, 4] ^= 1                                   # plane (z 2, c 1, t 0): index 5
        rec = self.run_on(StandInImage(other, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))
        bad = rec["mismatched_planes"][0]
        self.assertEqual((bad["plane"], bad["zct"]), (5, [2, 1, 0]))
        self.assertEqual(bad["bioformats_sha256"], self.bf[5])
        self.assertEqual(bad["liffile_sha256"], sha(other[2, 1]))

    def test_byte_order_of_the_second_decoder_does_not_matter(self):
        big = self.data.astype(">u2")
        self.assertEqual(self.run_on(StandInImage(big, "ZCYX", uuid="u-1"))["status"], "identical")

    def test_rgb_planes_compare_with_interleaved_samples(self):
        rgb = np.random.default_rng(6).integers(0, 255, size=(6, 7, 3), dtype=np.uint8)
        info = info_of(size_c=3, rgb=3, pixel_type="uint8")
        rec = V.second_decode_lif("x.lif", info, [(0, 0, 0)], [sha(rgb)], "u-1", 0,
                                  lif=StandInLif([StandInImage(rgb, "YXS", uuid="u-1")]))
        self.assertEqual(rec["status"], "identical", rec)

    def test_other_sizes_fail_for_the_same_uniqueid_and_are_not_compared_for_a_name_match(self):
        wrong = self.data[:2]                                    # two Z planes instead of three
        rec = self.run_on(StandInImage(wrong, "ZCYX", uuid="u-1"))
        self.assertEqual((rec["status"], rec["passed"]), ("MISMATCH", False))
        self.assertIn("disagree", rec["reason"])
        rec = self.run_on(StandInImage(wrong, "ZCYX", uuid=None), uid=None)
        self.assertEqual((rec["status"], rec["passed"], rec["match"]), ("not compared", None, "name+occurrence"))
        self.assertIn("pairing may be wrong", rec["reason"])

    def test_another_data_type_with_equal_bytes_is_a_disagreement(self):
        rec = self.run_on(StandInImage(self.data.view(np.int16), "ZCYX", uuid="u-1"))
        self.assertEqual(rec["status"], "MISMATCH")

    def test_las_x_xz_scans_compare_with_the_axes_named_as_bioformats_names_them(self):
        """liffile gives an XZ scan as frames of Z by X (no Y, or Y as the slower step of an XZY scan); Bio-Formats
        gives the same frames as planes of Y by X, with liffile's Y as its Z (KNOWN_ISSUES 24 of 1.2.0)."""
        rng = np.random.default_rng(7)
        cases = {"CZX": (dict(size_z=1, size_c=2, size_t=1), (2, 5, 7), lambda a, z, c, t: a[c]),
                 "TCZX": (dict(size_z=1, size_c=2, size_t=3), (3, 2, 5, 7), lambda a, z, c, t: a[t, c]),
                 "YCZX": (dict(size_z=4, size_c=2, size_t=1), (4, 2, 5, 7), lambda a, z, c, t: a[z, c])}
        for dims, (sizes, shape, plane) in cases.items():
            with self.subTest(dims=dims):
                data = rng.integers(0, 255, size=shape, dtype=np.uint8)
                info = info_of(y=5, x=7, pixel_type="uint8", **sizes)
                zct = [(z, c, t) for t in range(sizes["size_t"]) for z in range(sizes["size_z"]) for c in range(2)]
                bf = [sha(plane(data, z, c, t)) for z, c, t in zct]
                rec = V.second_decode_lif("x.lif", info, zct, bf, "u-1", 0,
                                          lif=StandInLif([StandInImage(data, dims, uuid="u-1")]))
                self.assertEqual((rec["status"], rec["passed"], rec["planes"]), ("identical", True, len(zct)), rec)
                self.assertEqual(rec["axes_renamed"]["Z"], "Y")
                other = data.copy()
                other.reshape(-1)[-1] ^= 1                       # the last pixel of the last frame
                rec = V.second_decode_lif("x.lif", info, zct, bf, "u-1", 0,
                                          lif=StandInLif([StandInImage(other, dims, uuid="u-1")]))
                self.assertEqual((rec["status"], rec["n_mismatched"]), ("MISMATCH", 1), rec)
                self.assertEqual(rec["mismatched_planes"][0]["liffile_sha256"], sha(plane(other, *zct[-1])))
        self.assertEqual(V.lif_axes_as_bioformats("ZCYX"), {})
        self.assertEqual(V.lif_axes_as_bioformats("TZCYXS"), {})

    def test_images_liffile_cannot_give_as_the_same_planes_are_not_compared(self):
        flim = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1", flim=True))
        tiles = self.run_on(StandInImage(self.data[None], "MZCYX", uuid="u-1"))
        nothing = self.run_on(StandInImage(self.data, "ZCYX", path="Other", uuid="u-9"), uid="u-1")
        for rec, word in ((flim, "FLIM"), (tiles, "'M'"), (nothing, "no liffile image")):
            self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
            self.assertIn(word, rec["reason"])
        self.assertEqual(nothing["match"], "none")

    def test_a_decode_error_is_not_compared_but_a_disagreement_found_before_it_stands(self):
        rec = self.run_on(StandInImage(self.data, "ZCYX", uuid="u-1", fail_at=2))
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("compressed memory block", rec["exception"])
        other = self.data.copy()
        other[0, 0, 0, 0] ^= 1
        rec = self.run_on(StandInImage(other, "ZCYX", uuid="u-1", fail_at=2))
        self.assertEqual((rec["status"], rec["passed"], rec["n_mismatched"]), ("MISMATCH", False, 1))

    def test_a_file_liffile_cannot_open_is_not_compared(self):
        with mock.patch.object(V, "_open_lif", side_effect=OSError("truncated")):
            rec = V.second_decode_lif("x.lif", self.info, self.zct, self.bf, "u-1", 0)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("cannot open", rec["reason"])

    def test_pairing_by_uniqueid_else_by_path_and_occurrence(self):
        a = StandInImage(self.data, "ZCYX", path="Series001", uuid="u-a")
        b = StandInImage(self.data, "ZCYX", path="Series001", uuid="u-b")
        c = StandInImage(self.data, "ZCYX", path="Series002", uuid="u-c")
        info = {"name": "Series001"}
        self.assertEqual(V.lif_image_for_series([a, b, c], info, "u-b", 0)[:2], (b, "uuid"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, None, 1)[:2], (b, "name+occurrence"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, "u-x", 0)[:2], (a, "name+occurrence"))
        self.assertEqual(V.lif_image_for_series([a, b, c], info, None, 2)[:2], (None, "none"))

    def test_other_formats_and_a_switched_off_decode_are_recorded_as_not_compared(self):
        rec = V.second_decoder_check("a.vsi", ".vsi", self.info, self.zct, self.bf)
        self.assertEqual((rec["status"], rec["passed"], rec["decoder"]), ("not compared", None, None))
        self.assertIn(".vsi", rec["reason"])
        rec = V.second_decoder_check("a.lif", ".lif", self.info, self.zct, self.bf, enabled=False)
        self.assertEqual((rec["status"], rec["passed"]), ("not compared", None))
        self.assertIn("second_decoder.enabled: false", rec["reason"])

    def test_the_template_switches_it_on(self):
        import yaml
        with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
            self.assertIs(yaml.safe_load(fh)["second_decoder"]["enabled"], True)


class ConvertRunsTheSecondDecoder(unittest.TestCase):
    """convert_series and `python -m lmproc --steps convert` through Bio-Formats, with liffile replaced by a
    stand-in that serves the source's own planes (agreement) or the same planes with one pixel changed (a
    simulated disagreement). The source is a synthetic OME-TIFF that the catalogue row calls ".lif"."""

    @classmethod
    def setUpClass(cls):
        why = java_missing()
        if why:
            raise unittest.SkipTest(why)
        import tifffile
        from lmproc.bf import start_jvm
        start_jvm("512m")
        cls.tmp = tempfile.mkdtemp(prefix="lmproc_test_")                    # rule: nothing is deleted
        cls.data = np.random.default_rng(8).integers(0, 4095, size=(2, 2, 20, 24), dtype=np.uint16)   # Z C Y X
        cls.src_path = os.path.join(cls.tmp, "src", "stack.ome.tif")
        os.makedirs(os.path.dirname(cls.src_path))
        tifffile.imwrite(cls.src_path, cls.data, metadata={"axes": "ZCYX", "PhysicalSizeX": 0.5,
                                                           "PhysicalSizeY": 0.5, "Channel": {"Name": ["A", "B"]}})
        cls.cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 2048,
                            "bigtiff_above_gb": 3.5}, "render": RENDER_CFG}

    def lif(self, data):
        return lambda path: StandInLif([StandInImage(data, "ZCYX", path="other name", uuid="u-1")])

    def convert(self, base, data, ext=".lif", cfg=None):
        from lmproc import channels as ch
        from lmproc.bf import Source
        from lmproc.convert import convert_series
        with Source(self.src_path) as src, mock.patch.object(V, "_open_lif", self.lif(data)):
            info = src.series_info(0)
            row = series_row(os.path.join(self.tmp, "out", base), base=base)
            row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=self.src_path,
                       ext=ext, lif_uuid="u-1")
            return convert_series(src, row, cfg or self.cfg, {}, {"lmproc": "test"})

    def test_agreement_converts_and_is_recorded(self):
        rep = self.convert("agree", self.data)
        self.assertEqual(rep["status"], "ok", json.dumps(rep["verification"], indent=1)[:3000])
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["planes"], sd["match"]), ("identical", True, 4, "uuid"))
        with open(os.path.join(os.path.dirname(os.path.dirname(rep["output"])), "meta",
                               "agree.conversion.json"), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["verification"]["second_decoder"]["status"], "identical")

    def test_a_disagreement_fails_the_conversion_and_names_the_plane(self):
        other = self.data.copy()
        other[1, 0, 5, 6] += 1                                    # plane (z 1, c 0, t 0)
        rep = self.convert("disagree", other)
        self.assertEqual(rep["status"], "FAILED_VERIFICATION")
        self.assertTrue(rep["output"].endswith("disagree.FAILED.ome.tif"))
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["n_mismatched"]), ("MISMATCH", False, 1))
        bad = sd["mismatched_planes"][0]
        self.assertEqual(bad["zct"], [1, 0, 0])
        self.assertEqual(bad["bioformats_sha256"], rep["plane_sha256"][bad["plane"]])
        self.assertNotEqual(bad["liffile_sha256"], bad["bioformats_sha256"])
        # both read-backs of the written file passed: only the second decode found the difference
        self.assertTrue(rep["verification"]["bioformats_readback"]["passed"])

    def test_a_non_lif_source_is_not_compared_and_converts_as_before(self):
        rep = self.convert("other_format", self.data, ext=".ome.tif")
        self.assertEqual(rep["status"], "ok")
        sd = rep["verification"]["second_decoder"]
        self.assertEqual((sd["status"], sd["passed"], sd["decoder"]), ("not compared", None, None))

    def test_switched_off_converts_and_the_record_says_so(self):
        other = self.data.copy()
        other[0, 0, 0, 0] += 1                                    # would disagree if it ran
        rep = self.convert("off", other, cfg=dict(self.cfg, second_decoder={"enabled": False}))
        self.assertEqual(rep["status"], "ok")
        self.assertIn("switched off", rep["verification"]["second_decoder"]["reason"])

    def test_a_disagreement_ends_the_run_with_exit_code_1(self):
        import yaml
        from lmproc import channels as ch
        from lmproc import cli
        from lmproc.bf import Source
        sys.path.insert(0, HERE)
        from test_cli_strict import filled
        run = os.path.join(self.tmp, "run")
        os.makedirs(run)
        cfg = filled(run)
        cfg["tiff"]["threads"] = 2
        os.makedirs(cfg["work_dir"])
        with Source(self.src_path) as src:
            info = src.series_info(0)
        row = series_row(cfg["output_root"], base="run_disagree")
        row.update(channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=self.src_path,
                   ext=".lif", lif_uuid="u-1", action="convert", series_class="raw", derived_rule="",
                   parent_acquisition="", name=info["name"])
        pd.DataFrame([row]).to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
        cfg_path = os.path.join(run, "pipeline.yaml")
        with open(cfg_path, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        other = self.data.copy()
        other[0, 1, 2, 3] += 1
        with mock.patch.object(V, "_open_lif", self.lif(other)), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", cfg_path, "--steps", "convert"])
        self.assertEqual(code, 1)
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            self.assertIn("FAIL", fh.read())
        # the run failed because of the second decode, not for another reason
        meta = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta", "run_disagree.conversion.json")
        with open(meta, encoding="utf8") as fh:
            rec = json.load(fh)
        self.assertEqual(rec["status"], "FAILED_VERIFICATION")
        self.assertEqual(rec["verification"]["second_decoder"]["status"], "MISMATCH")
        self.assertTrue(rec["verification"]["checks"]["planes_identical"][0] == 4)
        self.assertEqual(rec["verification"]["second_decoder"]["mismatched_planes"][0]["zct"], [0, 1, 0])


if __name__ == "__main__":
    unittest.main()
