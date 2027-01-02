# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of lmproc.pixel_size_corrections and of what goes with it in lmproc.verify and lmproc.catalog (since 1.4.1).

Purpose
    The pixel size of a smaller level of an .ims, the distance of the planes of an .ims of Andor Fusion, and X of an .nd2 with a former calibration
    are put right, only where the file agrees with itself; an .ims of 1 um in X, Y and Z has no size.
Inputs
    none: small .ims files are written with h5py; the numbers are those of public files (Zenodo records 19616438, 19666865, 15001649, 10446092,
    7607772 and 22763496)
How to run
    python -m unittest discover -s tests/lmproc -p test_pixel_size_corrections.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from lmproc import catalog as cat
from lmproc import pixel_size_corrections as P
from lmproc import verify as V

try:
    import h5py
except ImportError:
    h5py = None


def info(series, pixels, um):
    return {"series": series, **dict(zip(("size_x", "size_y", "size_z"), pixels)),
            **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", um)}}


def text(v):
    return np.array([c.encode() for c in str(v)], dtype="S1")


def ims(folder, pixels, corners, step=None, as_data_set=False, unit="um"):
    """An .ims with the numbers that Imaris or Andor Fusion states of its image, and no picture."""
    path = os.path.join(folder, "a.ims")
    with h5py.File(path, "w") as f:
        a = f.create_group("DataSetInfo/Image").attrs
        if unit is not None:
            a["Unit"] = text(unit)
        for i, (ax, n, (lo, hi)) in enumerate(zip("XYZ", pixels, corners)):
            a[ax], a[f"ExtMin{i}"], a[f"ExtMax{i}"] = text(n), text(lo), text(hi)
        if step is not None:
            group, name = f.create_group("DataSetInfo/CustomData"), "PSF Settings Configuration V2"
            settings = text(json.dumps({"ObjectiveLensMagnification": 40.0, "ResolutionZ": step}, indent=2))
            if as_data_set:
                group.create_dataset(name, data=settings)
            else:
                group.attrs[name] = settings
    return path


def judge(infos, extent):
    """What the check says of every series, as Bio-Formats gives it (X, Y, Z): = ok, X mismatch, - no size, ? not checked."""
    return ["".join({"ok": "=", "mismatch": "X", "not_checked": "?", "no_length": "-"}[a["outcome"]] for a in
                    V.check_pixel_size(i, cat.ims_pixel_size(i, extent, infos[0]), ".ims")["axes"].values()) for i in infos]


def put_right(infos, right):
    for s, axes in right.items():
        infos[s].update({f"physical_size_{ax}_um": um for ax, (um, _) in axes.items()})
    return infos


class Levels(unittest.TestCase):
    def test_a_level_has_a_power_of_two_times_the_size_of_the_full_image(self):
        self.assertEqual([P.halvings(*x) for x in ((1024, 1024), (1024, 128), (1401, 350), (57, 14), (5, 2), (7, 2), (514, 256), (100, 40))],
                         [0, 3, 2, 2, 1, None, None, None])
        # 1401 x 971 x 57 pixels of 0.65 x 0.65 x 1 um; level 2 has 350 x 242 x 14 pixels
        full, um = (1401, 971, 57), (0.65, 0.65, 1.0)
        extent = {"um_per_unit": 1.0, **{ax: n * v for ax, n, v in zip("xyz", full, um)}}
        level = (350, 242, 14)
        infos = [info(0, full, um), info(1, level, [extent[ax] / n for ax, n in zip("xyz", level)])]
        self.assertEqual(judge(infos, extent), ["===", "XXX"])
        right = P.of_ims(infos, extent)
        self.assertEqual({ax: v[0] for ax, v in right[1].items()}, {"x": 2.6, "y": 2.6, "z": 4.0})
        self.assertNotIn(0, right)
        self.assertEqual(judge(put_right(infos, right), extent), ["===", "==="])

    def test_the_pixels_that_the_file_states_count(self):
        """A file of 22 images: Bio-Formats gives the size of the last one, 514 x 514 x 355 pixels, and the length that the file states is that of
        512 x 512 x 353. Only the levels are right; the image itself is refused, for its size in pixels too."""
        extent = {"um_per_unit": 1.0, "x": 151.82, "y": 151.82, "z": 105.9, "pixels": {"x": 512, "y": 512, "z": 353}}
        um = (0.2965224182879378, 0.2965224182879378, 0.3)
        infos = [info(0, (514, 514, 355), um), info(1, (256, 256, 176), [v * n / m for v, n, m in zip(um, (514, 514, 355), (256, 256, 176))])]
        self.assertEqual(judge(infos, extent), ["XX=", "XXX"])
        self.assertEqual(judge(put_right(infos, P.of_ims(infos, extent)), extent), ["XX=", "==="])
        self.assertAlmostEqual(infos[1]["physical_size_x_um"], 0.593047, 6)

    def test_another_number_of_pixels_is_in_the_reason_when_the_planes_cannot_be_read(self):
        """A public file: 514 pixels in Bio-Formats, 512 in the file. Reading the last rows fails before anything is compared."""
        from lmproc.convert import record_error
        image = info(0, (514, 514, 1), (0.1, 0.1, None))
        size = cat.ims_pixel_size(image, {"x": 51.2, "y": 51.2, "pixels": {"x": 512, "y": 512}}, image)
        folder = tempfile.mkdtemp(prefix="lmproc_test_")                       # rule: nothing is deleted
        row = {"path": "a.ims", "series": 0, "out_base": "a", "out_tif": os.path.join(folder, "tif", "a.ome.tif"),
               "enrich": json.dumps({"vendor_pixel_size": size})}
        for enrich, expected in ((row["enrich"], "the image has another number of pixels in Bio-Formats: 514 in X, where the file states 512, 514 in Y, "
                                                 "where the file states 512; HDF5: last requested 513 > max 511"),
                                 ("{}", "HDF5: last requested 513 > max 511"), (None, "HDF5: last requested 513 > max 511")):
            record_error({**row, "enrich": enrich}, "HDF5: last requested 513 > max 511", {}, "reading the planes")
            with open(os.path.join(folder, "meta", "a.conversion.json"), encoding="utf8") as f:
                self.assertEqual(json.load(f)["reason"], f"the conversion ended with an error (reading the planes): {expected}")

    def test_the_reason_says_that_a_slide_can_be_sound(self):
        """KNOWN_ISSUES 601: the decoder of Bio-Formats looks one byte behind its data, in some tiles of a .vsi only."""
        from lmproc.convert import SOUND_TILE, record_error
        folder = tempfile.mkdtemp(prefix="lmproc_test_")                       # rule: nothing is deleted
        fails = "ArrayIndexOutOfBoundsException: Index 786316 out of bounds for length 786316"
        for path, error, said in (("a.vsi", fails, True), ("a.VSI", fails, True), ("a.vsi", fails.replace("Index 786316", "Index 786320"), False),
                                  ("a.vsi", "java.io.EOFException", False), ("a.lif", fails, False)):
            with self.subTest(path=path, error=error):
                row = {"path": path, "series": 0, "out_base": "a", "out_tif": os.path.join(folder, "tif", "a.ome.tif"), "enrich": "{}"}
                record_error(row, error, {}, "reading the planes")
                with open(os.path.join(folder, "meta", "a.conversion.json"), encoding="utf8") as f:
                    self.assertEqual(json.load(f)["reason"].endswith(SOUND_TILE), said)

    def test_a_level_that_is_no_halving_is_not_called_confirmed(self):
        infos = [info(0, (1024, 1024, 10), (0.5, 0.5, 1.0)), info(1, (400, 400, 10), (1.28, 1.28, 1.0)), info(2, (400, 400, 10), (0.5, 0.5, 1.0))]
        self.assertEqual(judge(infos, {"um_per_unit": 1.0, "x": 512.0, "y": 512.0, "z": 10.0}), ["===", "??=", "XX="])

    def test_the_rounded_size_of_a_zeiss_recording(self):
        """Imaris keeps the recording block of an .lsm, 0.143 um; the length of the image is 146.248107910 um for 1024 pixels."""
        extent = {"um_per_unit": 1.0, "x": 146.248107910, "y": 146.248107910, "z": 35.689174652, "pixels": {"x": 1024, "y": 1024, "z": 98},
                  "rounded": {"x": "0.143", "y": "0.143", "z": "0.364"}}
        infos = [info(0, (1024, 1024, 98), (0.143, 0.143, 0.364)), info(1, (256, 256, 49), (0.143, 0.143, 0.364))]
        self.assertEqual(judge(infos, extent), ["XXX", "XXX"])
        self.assertEqual(judge(put_right(infos, P.of_ims(infos, extent)), extent), ["===", "==="])
        self.assertEqual([round(infos[s]["physical_size_x_um"], 6) for s in (0, 1)], [0.14282, 0.571282])
        for text, um in (("0.143", 0.15), ("0.150", 0.15), ("", 0.143), ("x", 0.143)):                   # another number, or one that is no rounding
            extent["rounded"]["x"] = text
            self.assertNotIn("x", P.of_ims([info(0, (1024, 1024, 98), (um, 0.143, 0.364))], extent)[0])

    def test_what_is_no_halving_or_right_already_stays(self):
        um = (0.5, 0.5, 1.0)
        for level, sizes in (((512, 512, 10), (1.0, 1.0, 1.0)), ((400, 400, 10), (1.28, 1.28, 1.0)), ((512, 512, 1), (1.0, 1.0, 10.0))):
            with self.subTest(level=level):
                self.assertEqual(P.of_ims([info(0, (1024, 1024, 10), um), info(1, level, sizes)], {}), {})
        self.assertEqual(P.of_ims([info(0, (1024, 1024, 10), (None,) * 3), info(1, (512, 512, 5), (None,) * 3)], {}), {})


@unittest.skipIf(h5py is None, "h5py is not installed")
class AndorFusion(unittest.TestCase):
    def extent(self, planes, ends, step, **more):
        with tempfile.TemporaryDirectory() as folder:
            return V.ims_extent(ims(folder, (2040, 2040, planes), ((0, 318.8), (0, 318.8), ends), step, **more))

    def test_the_step_that_the_settings_state_is_taken_when_the_length_agrees(self):
        for planes, ends, step in ((51, ("11657.5", "11667.5"), 0.2), (24, ("10159.1", "10170.5"), 0.5), (501, ("11750.4", "11850.4"), 0.2),
                                   (47, ("4737.8", "4757.12"), 0.42), (2, ("100", "105"), 5)):
            with self.subTest(planes=planes):
                extent = self.extent(planes, ends, step)
                self.assertEqual((extent["z_step"], extent["pixels"]["z"]), (step, planes))
                infos = [info(0, (2040, 2040, planes), (318.8 / 2040, 318.8 / 2040, extent["z"] / planes))]
                self.assertEqual(judge(infos, extent), ["==X"])
                right = P.of_ims(infos, extent)
                self.assertEqual({ax: v[0] for ax, v in right[0].items()}, {"z": step})
                self.assertEqual(judge(put_right(infos, right), extent), ["==="])
        self.assertEqual(self.extent(51, ("11657.5", "11667.5"), 0.2, as_data_set=True)["z_step"], 0.2)

    def test_nothing_is_guessed(self):
        """Without the settings, for one plane, for a length of as many steps as planes, and where the numbers do not agree."""
        for planes, ends, step in ((51, (0, 10), None), (1, (0, 0.2), 0.2), (50, (0, 10), 0.2), (51, (0, 10), 0.4), (51, (0, 10), 0), (51, (0, 10), "x")):
            with self.subTest(planes=planes, step=step):
                extent = self.extent(planes, ends, step)
                self.assertNotIn("z_step", extent)
                self.assertEqual(P.of_ims([info(0, (2040, 2040, planes), (0.1562745, 0.1562745, extent["z"] / planes))], extent), {})

    def test_the_levels_of_such_a_stack(self):
        extent = self.extent(51, ("11657.5", "11667.5"), 0.2)
        xy = 318.8 / 2040
        infos = [info(0, (2040, 2040, 51), (xy, xy, 10 / 51)), info(1, (1020, 1020, 51), (2 * xy, 2 * xy, 10 / 51)), info(2, (510, 510, 25), (4 * xy, 4 * xy, 0.4))]
        self.assertEqual(judge(infos, extent), ["==X", "==X", "==="])
        self.assertEqual({s: {ax: v[0] for ax, v in a.items()} for s, a in P.of_ims(infos, extent).items()}, {0: {"z": 0.2}, 1: {"z": 0.2}})


@unittest.skipIf(h5py is None, "h5py is not installed")
class SixDigits(unittest.TestCase):
    """Imaris writes the ends of an image with six digits (known issue 151); the first one is a public file, Zenodo record 17975750."""

    def note(self, x, y=("0", "100"), pixels=1000, z=("0", "1")):
        with tempfile.TemporaryDirectory() as folder:
            extent = V.ims_extent(ims(folder, (pixels, pixels, 1), (x, y, z)))
        full = info(0, (pixels, pixels, 1), (extent["x"] / pixels, extent["y"] / pixels, extent["z"]))
        return V.check_pixel_size(full, cat.ims_pixel_size(full, extent, full), ".ims")

    def test_how_far_the_size_is_known_is_said(self):
        for ends, says in ((("25636.2", "25663.4"), "up to 0.4 % larger or smaller in X"), (("123457", "123463"), "up to 16.7 % larger or smaller in X"),
                           (("-25663.4", "-25636.2"), "up to 0.4 % larger or smaller in X"), (("0", "318.8"), ""), (("0", "0.0123"), ""), (("1e+06", "1.0001e+06"), "up to 10.0 %"),
                           (("25636.2134", "25663.4192"), "")):
            with self.subTest(ends=ends):
                rec = self.note(ends)
                self.assertEqual(rec["axes"]["x"]["outcome"], "ok")
                outcome, said = V.bar_size_check(rec, {"x": {"um": 0.5}, "y": {"um": 0.5}})
                self.assertEqual((outcome, says in said, "true size" in said), (V.SIZE_CONFIRMED, True, bool(says)))
        self.assertIn("up to 0.4 % larger or smaller in X, 0.4 % larger or smaller in Y", self.note(("25636.2", "25663.4"), ("25636.2", "25663.4"))["vendor_source"])

    def test_a_file_that_names_no_unit_is_a_warning(self):
        from lmproc import convert as cv
        for unit, assumed in ((None, True), ("", True), ("um", False)):
            with self.subTest(unit=unit), tempfile.TemporaryDirectory() as folder:
                extent = V.ims_extent(ims(folder, (100, 100, 1), (("0", "50"),) * 2 + (("0", "1"),), unit=unit))
                full = info(0, (100, 100, 1), (0.5, 0.5, 1.0))
                said = V.bar_size_check(V.check_pixel_size(full, cat.ims_pixel_size(full, extent, full), ".ims"), {"x": {"um": 0.5}, "y": {"um": 0.5}})
                self.assertEqual((said[0], V.NO_UNIT in said[1]), (V.SIZE_CONFIRMED, assumed))
                with mock.patch.object(cv, "recorded_bar_size_check", lambda r: said), mock.patch.object(cv, "ims_not_compared", lambda r: False):
                    lines, _ = cv.pixel_size_lines([{"path": "a.ims", "out_folder": "s", "out_base": "a", "catalog_version": "1.4.1"}])
                self.assertEqual([x.partition(" of 1 ")[0] for x in lines if x.startswith("WARNING")], ["WARNING convert: the file"] * assumed)
                self.assertIn(f"reading of the file 1{' (1 of them without a unit in the file)' * assumed}, not compared 0", lines[0])

    def test_a_size_that_is_not_known_to_one_per_cent_is_a_warning(self):
        from lmproc import convert as cv
        rows = [{"path": p, "out_folder": "s", "out_base": p, "catalog_version": "1.4.1"} for p in ("rough.ims", "fine.ims", "small.oif")]
        said = {"rough.ims": self.note(("123457", "123463"))["vendor_source"], "fine.ims": self.note(("25636.2", "25663.4"))["vendor_source"],
                "small.oif": "it keeps three decimals only, so the true size can be up to 6.2 % larger"}
        with mock.patch.object(cv, "recorded_bar_size_check", lambda r: (V.SIZE_CONFIRMED, said[r["path"]])), mock.patch.object(cv, "ims_not_compared", lambda r: False):
            lines, wrong = cv.pixel_size_lines(rows)
        self.assertEqual((wrong, len([x for x in lines if x.startswith("WARNING")])), (0, 1))
        self.assertIn("2 image(s)", lines[-1])
        self.assertIn("s/rough.ims, s/small.oif", lines[-1])


class OnePlaneHasNoStep(unittest.TestCase):
    def test_the_setting_of_a_z_drive_is_no_step(self):
        """Known issue 617: images of one plane had the step that the software was set to. The fake format of Bio-Formats stands for .lif and .oir."""
        from lmproc.bf import Source
        with tempfile.TemporaryDirectory() as tmp:
            for planes, want in ((1, None), (3, 2.0)):
                path = os.path.join(tmp, f"a&sizeX=16&sizeY=16&sizeZ={planes}&physicalSizeX=0.5&physicalSizeY=0.5&physicalSizeZ=2.fake")
                open(path, "w").close()
                with self.subTest(planes=planes), Source(path) as src:
                    info = src.series_info(0)
                    self.assertEqual((info["physical_size_x_um"], info["physical_size_z_um"]), (0.5, want))
                    self.assertEqual(list(src.pixel_size_corrections.get(0, {})), [] if want else ["Pixels.PhysicalSizeZ(removed)"])


class StepOfAStack(unittest.TestCase):
    def test_a_step_that_is_not_confirmed_is_named(self):
        """A file that states two Z steps ended with `confirmed`, because X was, and no line said so (known issue 453)."""
        from lmproc import convert as cv
        with tempfile.TemporaryDirectory() as folder:
            rows, sizes = [], (0.2, 0.2, 0.6)
            for name, planes, vendor, z in (("same", 8, dict(z_um=0.6), 0.6), ("two", 8, dict(not_checked={"z": "the file states two Z steps"}), 0.6),
                                            ("none", 8, dict(no_length={"z": "the file states two sizes"}), None), ("flat", 1, dict(not_checked={"z": "a single plane"}), None)):
                its = info(0, (4, 4, planes), sizes)
                row = dict(path=name + ".oib", out_folder="s", out_base=name, out_tif=os.path.join(folder, "tif", name + ".ome.tif"), catalog_version="1.5.0")
                check = V.check_pixel_size(its, dict(x_um=0.2, y_um=0.2, source="the file", **vendor), ".oib")
                self.assertEqual(check["outcome"], "ok")
                os.makedirs(os.path.join(folder, "meta"), exist_ok=True)
                with open(os.path.join(folder, "meta", name + ".conversion.json"), "w", encoding="utf8") as fh:
                    json.dump(dict(status="ok", series_info=its, verification=dict(pixel_size_check=dict(check, catalog_version="1.5.0")), physical_size_written={ax: {"um": v} for ax, v in
                                                                                                                                 zip("xyz", (0.2, 0.2, z))}), fh)
                rows.append(row)
            said = [x for x in cv.pixel_size_lines(rows)[0] if "distance between the planes" in x]
            self.assertEqual(len(said), 1)
            self.assertIn("of 2 Z stack(s) is not confirmed by a second reading of the file: s/two (0.6 um is written; the file states two Z steps), "
                          "s/none (none is written; the file states two sizes). Compare", said[0])
            self.assertEqual([x for x in cv.pixel_size_lines(rows[::3])[0] if "distance between the planes" in x], [])


class NoSizeKnown(unittest.TestCase):
    def test_one_micrometre_on_every_axis_of_an_ims_is_the_number_of_pixels(self):
        for um, says in (((1.0, 1.0, 1.0), "---"), ((5574.994 / 5575, 0.999999, 1.0), "---"), ((1.0, 1.0, 2.0), "==="), ((1.0, 1.0, None), "==?"),
                         ((1.001, 1.001, 1.0), "===")):
            with self.subTest(um=um):
                full = info(0, (5575, 2086, 650), um)
                extent = {"um_per_unit": 1.0, **{ax: n * v for ax, n, v in zip("xyz", (5575, 2086, 650), um) if v}}
                level = info(1, (2787, 1043, 325), [v and 2 * v for v in um])
                self.assertEqual(judge([full, level], extent), [says, says])
        self.assertIn("no size is known", cat.ims_pixel_size(info(0, (4, 4, 1), (1.0,) * 3), {}, info(0, (4, 4, 1), (1.0,) * 3))["no_length"]["x"])


class ImagesOfAnEarlierVersion(unittest.TestCase):
    """What `convert` says of an image that 1.4.0 made: another size than the one stated now, so it makes the image again."""

    def said(self, written, infos, extent, series=0, version="1.4.0"):
        from lmproc import convert as cv
        vendor = cat.ims_pixel_size(infos[series], extent, infos[0])
        rec = {"status": "ok", "physical_size_written": {ax: {"um": um} for ax, um in zip("xyz", written)}, "series_info": infos[series], "versions": {"lmproc": version}}
        return cv.pixel_size_wrong({"path": "a.ims", "enrich": json.dumps({"vendor_pixel_size": vendor})}, rec)

    def test_the_z_step_of_fusion(self):
        xy = 318.8 / 2040
        infos = [info(0, (2040, 2040, 51), (xy, xy, 0.2))]
        extent = {"um_per_unit": 1.0, "x": 318.8, "y": 318.8, "z": 10.0, "z_step": 0.2, "pixels": {"z": 51}}
        self.assertIn("Z 0.196078 um, stated 0.2 um", self.said((xy, xy, 10 / 51), infos, extent))
        self.assertEqual(self.said((xy, xy, 0.2), infos, extent), "")

    def test_a_level_and_an_image_without_a_size(self):
        infos = [info(0, (1401, 971, 57), (0.65, 0.65, 1.0)), info(1, (350, 242, 14), (2.6, 2.6, 4.0))]
        extent = {"um_per_unit": 1.0, "x": 1401 * 0.65, "y": 971 * 0.65, "z": 57.0}
        self.assertIn("X 2.60186 um, stated 2.6 um", self.said((1401 * 0.65 / 350, 971 * 0.65 / 242, 57 / 14), infos, extent, 1))
        self.assertEqual(self.said((2.6, 2.6, 4.0), infos, extent, 1), "")
        self.assertEqual(self.said((0.65, 0.65, 1.0), infos, extent), "")
        # the file states no length: 1.3.1 gave a level the size of the image, 1.4.0 the length / its own pixels. Both are found, and the right size,
        # which rests on Bio-Formats alone, is not called confirmed
        no_length, unread = {"um_per_unit": 1.0}, {"reason": "h5py is not installed"}
        half = [info(0, (320, 300, 8), (0.1, 0.1, 0.5)), info(1, (160, 150, 4), (0.2, 0.2, 1.0))]
        odd = [info(0, (321, 241, 9), (0.2, 0.2, 1.0)), info(1, (160, 120, 4), (0.4, 0.4, 2.0))]
        for infos, was in ((half, (0.1, 0.1, 0.5)), (odd, (0.40125, 0.241 / 0.6, 2.25))):
            now = tuple(infos[1][f"physical_size_{ax}_um"] for ax in "xyz")
            self.assertIn(f"X {was[0]:.6g} um, stated {now[0]:.6g} um", self.said(was, infos, no_length, 1))
            self.assertEqual(self.said(now, infos, no_length, 1), "")
            self.assertEqual((judge(infos, no_length), judge(infos, unread)), (["???", "???"], ["???", "???"]))
        # without h5py the length cannot be read, but an earlier run can have read it: 1.4.0 or later, not 1.3.1. In the unit nm Bio-Formats takes 0.1 um for 100 um
        nm = [info(0, (320, 300, 8), (100.0, 100.0, 500.0)), info(1, (160, 150, 4), (200.0, 200.0, 1000.0))]
        for infos, was, version, says in ((nm, (0.2, 0.2, 1.0), "1.4.0", ""), (nm, (0.2, 0.2, 1.0), "1.4.1", ""), (half, (0.1, 0.1, 0.5), "1.4.0", ""),
                                          (half, (0.1, 0.1, 0.5), "1.3.1", "X 0.1 um, by the full image 0.2 um"), (odd, (0.40125, 0.4, 2.25), "1.3.1", "")):
            with self.subTest(was=was, version=version):
                self.assertIn(says or "", self.said(was, infos, unread, 1, version))
                self.assertEqual(bool(self.said(was, infos, unread, 1, version)), bool(says))
        x = V.check_pixel_size(half[0], cat.ims_pixel_size(half[1], unread, half[0]), ".ims")["axes"]["x"]              # 0.1 um for the level
        self.assertEqual((x["outcome"], x["expected_um"]), ("not_checked", 0.2))
        self.assertIn("By the size that Bio-Formats gives for the full image it would be 0.2 um: at least one of the two is wrong", x["reason"])
        # a length in the file outweighs every earlier size; one that states X only says so of X only
        self.assertIn("X 0.3 um, stated 0.2 um", self.said((0.3, 0.2, 1.0), half, {"um_per_unit": 1.0, "x": 32.0, "y": 30.0, "z": 4.0}, 1, "1.4.1"))
        self.assertEqual(cat.ims_pixel_size(half[1], {"um_per_unit": 1.0, "x": 32.0}, half[0])["source"],
                         "Imaris DataSetInfo/Image, ExtMin and ExtMax; Y, Z: the pixel size that Bio-Formats gives for the full image (series 0)")
        self.assertEqual(judge(half, {"um_per_unit": 1.0, "x": 32.0}), ["=??", "=??"])
        # a level whose pixels are not those of the image halved: its size is known to some percent, which finds a wrong one and confirms none
        infos = [info(0, (100, 100, 8), (0.2, 0.2, 1.0)), info(1, (40, 40, 8), (0.5, 0.5, 1.0))]
        extent = {"um_per_unit": 1.0, "x": 20.0, "y": 20.0, "z": 8.0}
        self.assertIn("X 0.2 um, stated 0.5 um", self.said((0.2, 0.2, 1.0), infos, extent, 1))
        self.assertEqual((self.said((0.49, 0.5, 1.0), infos, extent, 1), judge(infos, extent)), ("", ["===", "??="]))
        infos[1]["physical_size_x_um"] = None                              # such a size fills no empty field
        self.assertNotIn("x_um", cat.ims_pixel_size(infos[1], extent, infos[0]))
        one = [info(0, (64, 48, 8), (1.0, 1.0, 1.0))]
        self.assertIn("no size is known", self.said((1.0, 1.0, 1.0), one, {"um_per_unit": 1.0, "x": 64.0, "y": 48.0, "z": 8.0}))


class FormerCalibrationOfAnNd2(unittest.TestCase):
    OLD, NOW = 0.24449877750611268, 0.366748166259169

    def right(self, x, y, vx, vy):
        stated = {ax: v for ax, v in (("x_um", vx), ("y_um", vy)) if v is not None}
        return P.of_nd2([info(0, (15885, 13157, 1), (x, y, None))], [stated])

    def test_x_is_put_right_where_bio_formats_itself_reads_the_stated_size_for_y(self):
        self.assertEqual({ax: v[0] for ax, v in self.right(self.OLD, self.NOW, self.NOW, self.NOW)[0].items()}, {"x": self.NOW})

    def test_everything_else_is_left_to_the_check(self):
        for case in ((self.NOW,) * 4, (self.OLD, self.OLD, self.NOW, self.NOW), (self.OLD, self.NOW, None, None), (self.OLD, self.NOW, self.NOW, 0.5),
                     (None, self.NOW, self.NOW, self.NOW)):
            with self.subTest(case=case):
                self.assertEqual(self.right(*case), {})

    def test_it_is_put_into_the_metadata_of_the_open_file(self):
        import test_core_failure_reporting as core
        why = core.java_missing()
        if why:
            self.skipTest(why)
        from lmproc.bf import start_jvm
        start_jvm("512m")
        src = mock.Mock(path="a.ND2", series_count=2, series_info=lambda s: info(s, (100, 80, 1), ((self.OLD, self.NOW)[s], self.NOW, None)))
        with mock.patch("lmproc.nd2_pixel_size.nd2_pixel_sizes", return_value=[{"x_um": self.NOW, "y_um": self.NOW}] * 2):
            changes = P.correct_pixel_sizes(src)
        self.assertEqual(list(changes), [0])
        self.assertIn("0.24449877750611268 -> 0.366748166259169 um", changes[0]["Pixels.PhysicalSizeX(corrected)"])
        (length, series), _ = src.meta.setPixelsPhysicalSizeX.call_args
        self.assertEqual((float(length.value().doubleValue()), series, src.meta.setPixelsPhysicalSizeY.called), (self.NOW, 0, False))
        self.assertEqual(P.correct_pixel_sizes(mock.Mock(path="a.czi")), {})


if __name__ == "__main__":
    unittest.main()
