# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the second reading of the pixel size of a Nikon .nd2 (lmproc.nd2_pixel_size, since 1.4.1).

Purpose
    The size that the package nd2 reads is compared with that of Bio-Formats, an image that was never calibrated gets none, and what
    cannot be read is named as not checked, never as equal.
Inputs
    none: the package nd2 is replaced by an object that gives invented metadata
How to run
    python -m unittest discover -s tests/lmproc -p test_nd2_pixel_size.py -v    (repository root, environment lmproc; no Java)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import sys
import types
import unittest
from unittest import mock

from lmproc.nd2_pixel_size import nd2_pixel_sizes
from lmproc.verify import check_pixel_size

INFO = {"size_x": 64, "size_y": 48, "size_z": 5, "physical_size_x_um": 0.25, "physical_size_y_um": 0.25, "physical_size_z_um": 0.3}


def read(infos=(INFO,), size=(0.25, 0.25, 1.0), calibrated=(True, True, True), axes=("distance",) * 3, step=0.3, legacy=False, error=None,
         shape=None):
    """nd2_pixel_sizes of a file with this metadata."""
    class File:
        def __init__(self, path):
            if error:
                raise error
            volume = types.SimpleNamespace(axesCalibration=size, axesCalibrated=calibrated, axesInterpretation=axes)
            self.is_legacy, self.sizes = legacy, shape or {"Z": 5, "Y": 48, "X": 64}
            self.metadata = types.SimpleNamespace(channels=[types.SimpleNamespace(volume=volume)])
            self.experiment = [types.SimpleNamespace(type="ZStackLoop", parameters=types.SimpleNamespace(stepUm=step))] if step is not None else []

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False
    with mock.patch.dict(sys.modules, {"nd2": types.SimpleNamespace(ND2File=File)}):
        return nd2_pixel_sizes("a.nd2", list(infos))


def outcomes(vendor, info=INFO):
    return "".join({"ok": "=", "mismatch": "X", "not_checked": "?", "no_length": "-"}[a["outcome"]]
                   for a in check_pixel_size(info, vendor, ".nd2")["axes"].values())


class Nd2PixelSize(unittest.TestCase):
    def test_the_stated_size_is_compared_on_every_axis(self):
        self.assertEqual(outcomes(read()[0]), "===")
        self.assertEqual(outcomes(read(step=-0.3)[0]), "===")                              # a stack that was recorded downwards
        self.assertEqual(outcomes(read(size=(0.5, 0.25, 1.0), step=0.6)[0]), "X=X")
        self.assertEqual(len(read(infos=[INFO] * 3)), 3)                                  # one per position

    def test_an_image_that_was_never_calibrated_has_no_size(self):
        v = read(size=(1.0, 1.0, 1.0), calibrated=(False, False, True))[0]
        info = {**INFO, "physical_size_x_um": 1.0, "physical_size_y_um": 1.0}
        self.assertEqual(outcomes(v, info), "--=")
        self.assertIn("not calibrated", v["no_length"]["x"])
        self.assertIn("not a length", read(axes=("distance", "time", "distance"))[0]["no_length"]["y"])

    def test_time_points_that_bio_formats_takes_for_planes_have_no_distance(self):
        """A public file of 11 time points and 7 planes comes as 7 images of 11 planes, with the step of the Z loop."""
        v = read(shape={"T": 11, "Z": 7, "Y": 48, "X": 64}, infos=[{**INFO, "size_z": 11}] * 7)
        self.assertEqual({outcomes(r) for r in v}, {"==-"})
        self.assertIn("a stack of 7 planes and Bio-Formats gives 11", v[0]["no_length"]["z"])

    def test_a_step_that_bio_formats_leaves_out_is_filled_in(self):
        """CZ.nd2 of Zenodo record 24363428: every plane of one channel, then the next channel. Bio-Formats 8.0.0 gives no step."""
        from lmproc import catalog
        for more, filled in (({"physical_size_z_um": None}, {"physical_size_z_um": 0.3}), ({}, {}), ({"physical_size_z_um": None, "size_z": 1}, {})):
            i = {**INFO, "series": 0, "name": "a", "size_c": 1, "size_t": 1, "image_count": 5, "is_rgb": False, "rgb_channel_count": 1, "pixel_type": "uint16", "acquisition_date": "2026-01-01T00:00:00",
                 **more}
            src = mock.MagicMock(series_count=1)
            src.series_info.return_value, src.series_metadata.return_value, src.global_metadata.return_value = i, {}, {}
            row = types.SimpleNamespace(path="a.nd2", ext=".nd2", name="a.nd2")
            with mock.patch.object(catalog, "nd2_pixel_sizes", lambda path, infos: read(infos)), mock.patch.object(catalog.ch, "classify_generic", return_value=[]):
                rows, _ = catalog.probe_file(row, {}, src)
            enrich = json.loads(rows[0]["enrich"])
            self.assertEqual(enrich.pop("modality"), [])               # this file does not say how it was recorded (known issue 671)
            self.assertEqual({k: v for k, v in enrich.items() if k != "vendor_pixel_size"}, filled)
            if filled:
                z = check_pixel_size(i, enrich["vendor_pixel_size"], ".nd2")["axes"]["z"]
                self.assertEqual((z["outcome"], "only value" in z["reason"]), ("not_checked", True))

    def test_what_cannot_be_read_is_not_checked(self):
        for more, says in (({"error": ValueError("no map")}, "no map"), ({"shape": {"X": 32, "Y": 48}}, "another than this series"),
                           ({"size": (0.0, float("nan"), 1.0), "step": None}, "no positive calibration")):
            v = read(**more)[0]
            self.assertEqual(outcomes(v), "???", more)
            self.assertIn(says, v["not_checked"]["x"])
        self.assertEqual(outcomes(read(legacy=True)[0]), "==?")
        self.assertEqual(read(infos=[{**INFO, "size_z": 1}])[0]["not_checked"], {"z": "a single plane"})
        with mock.patch.dict(sys.modules, {"nd2": None}):
            self.assertIn("nd2 is not installed", nd2_pixel_sizes("a.nd2", [INFO])[0]["not_checked"]["y"])


if __name__ == "__main__":
    unittest.main()
