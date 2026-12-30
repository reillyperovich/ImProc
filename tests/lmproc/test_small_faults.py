# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Places of LmProc where a small fault in the code was noticed by no test.

Purpose
    105 places of the modules that calculate something were chosen by chance, one small fault was put into each (a number one higher, a < that became
    a <=), and the tests of that module were run. Each test here is for a fault that none of them noticed, and it was seen to fail with that fault:
    * a stack of exactly two planes has a distance between its planes (.oif, and a TIFF file named .nd2);
    * the axes of a .vsi are found without the number of the folder, when it holds one image with pixels;
    * an .ets file that states a width or a height of zero states no size; an image without a number of samples has one;
    * the last bytes of an .oir that was cut short are missing;
    * a JPEG colour image of a .czi with red and blue exchanged is not compared, and not a mismatch;
    * each channel of a cellSens image has the filters of its own light path;
    * the last step of a lifetime fit finds the lifetime by itself, also from a start that is far away;
    * a list of names that was cut says how many it left out.
Inputs
    Files that are made here; no Bio-Formats and no Java
How to run
    python -m unittest discover -s tests/lmproc -p test_small_faults.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_oif_pixel_size as oif  # noqa: E402
import test_flim as flim  # noqa: E402
import test_second_decoder_vendors as vendors  # noqa: E402
import test_second_decoder_vsi as vsi  # noqa: E402
import vendor_files as vf  # noqa: E402
from lmproc import flim as F, second_decode as sd, spectral, verify as V, vsi_pixel_size as vp  # noqa: E402
from lmproc.nd2_pixel_size import nd2_pixel_sizes  # noqa: E402


class Folder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = os.path.realpath(d.name)


class TwoPlanes(Folder):
    """One plane has no distance to a next one. Two planes have one, and it must be compared."""

    def test_an_oif(self):
        got = oif.stated("XYCZ", oif.image(8, 8, 2), X=(8, 0.0, 3.5), Y=(8, 0.0, 3.5), Z=(2, 0.0, 600.0, {"Interval": 600}))
        self.assertAlmostEqual(got["z_um"], 0.6, places=9)
        self.assertNotIn("z", got["not_checked"])

    def test_a_tiff_file_named_nd2(self):
        path = os.path.join(self.tmp, "a.nd2")
        for planes, z in ((2, 0.7), (1, None)):
            tifffile.imwrite(path, np.zeros((planes, 6, 8), "uint16"), imagej=True, resolution=(4.0, 2.0), metadata={"axes": "ZYX", "unit": "um", "spacing": 0.7})
            got, = nd2_pixel_sizes(path, [{"size_x": 8, "size_y": 6, "size_z": planes}])
            self.assertEqual((round(got["x_um"], 9), round(got["y_um"], 9), got.get("z_um")), (0.25, 0.5, z), got)
            self.assertEqual(got["not_checked"], {} if z else {"z": "a single plane"})


class Vsi(vsi.Vsi):
    """The files are made as in test_second_decoder_vsi, whose own tests are not run again."""

    def test_the_axes_when_the_number_of_the_folder_is_not_known(self):
        self.put([vsi.image(7, 30, 20, "ZCT")], {})
        self.assertEqual(vp.further_axes(self.path, 7), {0: 1, 1: 4, 2: 2})
        self.assertEqual(vp.further_axes(self.path, None), {0: 1, 1: 4, 2: 2})
        self.put([vsi.image(7, 30, 20, "ZCT"), vsi.image(8, 30, 20, "T")], {})
        self.assertEqual(vp.further_axes(self.path, None), {}, "two images: it is not known which one is meant")

    def test_a_size_of_zero_is_no_size(self):
        a = self.r.integers(0, 60000, (20, 30), "uint16")
        for own in ((0, 20), (30, 0), (0, 0), (30, 20)):
            with self.subTest(own=own):
                self.put([vsi.image(1, 30, 20)], {1: vsi.ets({(): a}, own=own)})
                self.assertEqual(sd.ets_layout(self.files[0])["size"], own if all(own) else None)
                self.assertEqual(self.decode([a])["status"], "identical")

    def test_an_image_without_a_number_of_samples_has_one(self):
        a = self.r.integers(0, 60000, (20, 30), "uint16")
        self.put([vsi.image(1, 30, 20)], {1: vsi.ets({(): a})})
        info = dict(series=0, size_x=30, size_y=20, size_z=1, size_c=1, size_t=1, pixel_type="uint16")
        for more in ({}, {"rgb_channel_count": None}):
            rec = V.second_decoder_check(self.path, ".vsi", {**info, **more}, [(0, 0, 0)], [vsi.sha(a)], source_facts={"pixel_files": self.files})
            self.assertEqual(rec["status"], "identical", rec)


for _name in [n for n in dir(vsi.Vsi) if n.startswith("test")]:
    setattr(Vsi, _name, None)                                  # only the tests of this file


class CutOir(vendors.Case):
    def test_the_last_bytes_of_the_last_block(self):
        """Some bytes fewer than a block says: they are not in the file, also when they are fewer than the eight bytes of the head of a block."""
        a = vf.image((1, 1, 1, 24, 20))
        path = self.path("a.oir")
        vf.write_oir(path, vf.oir_blocks([("", 0, a[0, 0, 0])], 24), (24, 20))
        with open(path, "rb") as fh:
            whole = fh.read()
        end = whole.index(a[0, 0, 0].astype("<u2").tobytes()) + a[0, 0, 0].nbytes
        for lost in (1, 2, 7, 8, 100):
            with self.subTest(lost=lost):
                with open(path, "wb") as fh:
                    fh.write(whole[:end - lost])
                vf.own_time(path)
                block, = [b for blocks in sd.oir_planes([path])[0].values() for b in blocks]
                self.assertEqual((block[1], block[2]), (a[0, 0, 0].nbytes, a[0, 0, 0].nbytes - lost))


@unittest.skipUnless(vendors.installed("czifile"), "czifile is not installed")
class JpegCzi(vendors.Case):
    def test_red_and_blue_exchanged(self):
        """The file does not say which of the two is right, so it is no mismatch and no proof either."""
        import imagecodecs
        a = np.zeros((24, 20, 3), "uint8")
        a[..., 0], a[..., 1], a[..., 2] = 200, 90, 30
        jpeg = bytes(imagecodecs.jpeg8_encode(a, 100, subsampling="444"))
        path = self.path("a.czi")
        vf.write_czi(path, [vf.czi_block(jpeg, "BGR24", compression=1, size=(24, 20))])
        decoded = imagecodecs.jpeg8_decode(jpeg)[None, None, None]
        records = [self.decode(path, x) for x in (decoded, decoded[..., ::-1])]
        self.assertEqual(sorted(r["status"] for r in records), ["identical", "not compared"], [r["reason"] for r in records])
        other = next(r for r in records if r["status"] == "not compared")
        self.assertIn("with red and blue exchanged", other["reason"])
        self.assertIn("look at the colours", other["warning"])
        self.assertEqual(self.decode(path, decoded, edit=lambda x: x.__setitem__((0, 0, 0, 3, 3, 1), 0))["status"], "MISMATCH")


class LightPath(Folder):
    def test_each_channel_has_the_filters_of_its_own_light_path(self):
        """cellSens lists the objective, and then the same number of parts for each channel."""
        parts = ["UPLSAPO 40x", "D405/488", "B447/60", "D405/488", "B525/50"]
        with open(os.path.join(self.tmp, "a.original_metadata.json"), "w", encoding="utf8") as fh:
            json.dump({"global": {f"Microscope Objective Name #{k + 1}": v for k, v in enumerate(parts)}, "series": {}}, fh)
        config = {"spectral": {"cellsens_band_regex": r"^B(\d+)/(\d+)$", "cellsens_dichroic_regex": r"^D\d+"}}
        state = types.SimpleNamespace(channels=[{}, {}], planes={})
        with mock.patch.object(spectral.an, "meta_dir_of", return_value=self.tmp):
            got = spectral.cellsens_windows({"out_base": "a"}, state, [{"name": "blue", "role": "FL"}, {"name": "green", "role": "FL"}], config)
        self.assertIn("objective + 2 groups of 2", json.dumps(got["meta"]))
        self.assertEqual([json.loads(r["light_path_group"]) for r in got["channels"]], [parts[1:3], parts[3:5]])


class LastStepOfAFit(unittest.TestCase):
    def test_it_finds_the_decay_from_a_start_that_is_far_away(self):
        """Two other searches come before it, and they hide it when it does not move at all."""
        counts, settings, step = flim.simulate([2.0e-9], [1.0]), flim.fc(), flim.STEP * 1e9
        model = F.DecayModel(flim.TC * 1e9, step, 1e9 / flim.FREQ, 1, background=True, nodes=settings["bin_nodes"])
        self.assertEqual([n.split("_")[0].rstrip("0123456789") for n in model.names()][1:4], ["tau", "t", "sigma"], model.names())
        right = np.array([1e6, 2.0, 1.6, 0.08, 5.0])
        low, high = np.array([1e-6, 0.05, 0.0, 0.01, 0.0]), np.array([1e15, 20.0, 12.0, 1.0, 1e4])
        best = F._lm_poisson(model, counts, right, low, high, 200, 1e-10)
        for by in (0.8, 1.2):
            found = F._lm_poisson(model, counts, right * [by, by, 1.0, by, by], low, high, 200, 1e-10)
            self.assertTrue(found[3], "it did not end")
            self.assertAlmostEqual(found[0][1], 2.0, delta=0.01)
            self.assertAlmostEqual(found[0][3], 0.08, delta=0.003)
            self.assertAlmostEqual(found[1], best[1], delta=0.01)


class ShortenedLists(Folder):
    def test_every_name_is_there_or_counted(self):
        from lmproc.qc.averages_summary import copies_sentence
        os.makedirs(os.path.join(self.tmp, "duplicates"))
        for n in (2, 12, 13, 14, 40):
            ids = [f"item{k:02d}" for k in range(n)]
            pd.DataFrame([dict(item_id=i, dup_set=1) for i in ids]).to_csv(os.path.join(self.tmp, "duplicates", "duplicate_sets_raw.csv"), index=False)
            table = pd.DataFrame([dict(item_id=i, independent_observation=True) for i in ids])
            text, _ = copies_sentence(self.tmp, table, pd.DataFrame(columns=["item_id", "dup_set", "action"]))
            more = re.search(r"and (\d+) more", text)
            self.assertEqual(len(re.findall(r"item\d\d", text)) + (int(more[1]) if more else 0), n, text)


if __name__ == "__main__":
    unittest.main()
