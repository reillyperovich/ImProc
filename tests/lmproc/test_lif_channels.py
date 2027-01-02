# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of what LmProc reads of the channels of a Leica .lif itself, because Bio-Formats (8.0.0 and 9.0.0) gives it wrong or not
at all (KNOWN_ISSUES 100 to 102).

Purpose
    These tests show that
      * the dye, the detector and the laser lines of each channel are read from the setting of its sequence, and nothing is said
        where the file does not show which channel is which (lmproc.lif_channels);
      * `convert` writes these dyes and excitation wavelengths into the OME-TIFF, states what it replaced in the conversion
        record and in run.log, and says when an archive holds .lif files that an earlier version converted;
      * `analyse` counts a voxel at the highest value of 12 bits as saturated, not when the image holds higher values, and
        gives each channel the laser lines of its own sequence;
      * tables of an earlier version that hold such a wrong value are made again once, and others are not;
      * the QC step takes the saturation value of the table that it compares with.
Inputs
    none: small .lif files with invented values (lif_files.py). The class WithBioFormats needs Java and Bio-Formats.
How to run
    python -m unittest discover -s tests/lmproc -p test_lif_channels.py -v    (repository root, environment lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import numpy as np
import pandas as pd
import tifffile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lif_files as lif  # noqa: E402
import test_analysis as ta  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import convert as cv  # noqa: E402
from lmproc import lif_channels as lc  # noqa: E402
from lmproc import spectral as spx  # noqa: E402
from lmproc import verify as V  # noqa: E402
from lmproc.qc import intensity_metrics as qm  # noqa: E402

DYES = ["Leica/DAPI", "Leica/ALEXA 488", "Leica/SiR"]
OPEN = lif.setting({5: ("Leica/SiR", "Red")}, {633: 8})


def element(image):
    """The <Element> of an image of lif_files.image, as liffile gives it."""
    return ET.fromstring(f'<Element Name="{image[0]}">{image[1]}</Element>')


def read(image):
    return lc.channel_settings(element(image))


class TestWhatTheFileSays(unittest.TestCase):
    def test_the_active_detectors_of_the_sequences_in_their_order(self):
        s = read(lif.sequential())
        self.assertEqual((s["status"], s["reading"], s["n_sequences"]), (lc.READ, "detectors", 3))
        self.assertEqual([c["dye"] for c in s["channels"]], DYES)
        self.assertEqual([c["sequence"] for c in s["channels"]], [0, 1, 2])
        self.assertEqual([c["lines"] for c in s["channels"]], [[(405.0, 2.0)], [(488.0, 5.0)], [(633.0, 8.0)]])

    def test_the_channels_of_las_x_4_name_their_sequence(self):
        """Taken as they are, also where the colours were changed and the order is another one."""
        order = [("HyD 5", "Leica/SiR", 2), ("PMT 1", "Leica/DAPI", 0), ("HyD 2", "None", 1)]
        s = read(lif.sequential(luts=("Cyan",) * 3, properties=[
            dict(DetectorName=d, DyeName=dye, SequentialSettingIndex=k) for d, dye, k in order]))
        self.assertEqual((s["status"], s["reading"]), (lc.READ, "property"))
        self.assertEqual([(c["detector"], c["dye"], c["sequence"]) for c in s["channels"]],
                         [("HyD 5", "Leica/SiR", 2), ("PMT 1", "Leica/DAPI", 0), ("HyD 2", "", 1)])
        self.assertEqual([c["lines"][0][0] for c in s["channels"]], [633, 405, 488])
        s = read(lif.sequential(properties=[dict(DetectorName="PMT 1", SequentialSettingIndex=k) for k in (0, 1, 3)]))
        self.assertEqual((s["status"], s["reason"]), (lc.NOT_CONFIRMED, "channel 2 names sequence 3 of 3"))

    def test_a_channel_that_names_a_detector_and_no_sequence(self):
        """Then the detectors of the sequences are read, unless there is one setting only."""
        named = [dict(DetectorName=d, DyeName=dye) for d, dye in (("PMT 1", "a"), ("HyD 2", "b"), ("HyD 5", "c"))]
        s = read(lif.sequential(properties=named))
        self.assertEqual((s["reading"], [c["sequence"] for c in s["channels"]]), ("detectors", [0, 1, 2]))
        one = lif.setting({1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}, {405: 1})
        s = read(lif.image("one", ("Blue", "Green"), one, properties=named[:2]))
        self.assertEqual((s["reading"], [c["dye"] for c in s["channels"]]), ("property", ["a", "b"]))

    def test_what_does_not_show_which_channel_is_which(self):
        derived = lif.sequential(luts=("Blue", "Green"))                     # a channel was left out
        coloured = lif.sequential(luts=("Blue", "Red", "Green"))             # colours changed, or channels in another order
        for image, reason in ((derived, "3 active detectors for 2 channels"),
                              (coloured, "channel 1 has the colour table 'Red', its detector 'Green'")):
            s = read(image)
            self.assertEqual((s["status"], s["reason"], s["channels"]), (lc.NOT_CONFIRMED, reason, []))
        xe = element(lif.sequential())
        xe.find("./Data/Image").append(ET.fromstring('<Attachment Name="HardwareSetting" />'))
        self.assertEqual(lc.channel_settings(xe)["reason"], "2 different hardware settings are stored with the image")

    def test_the_same_setting_stored_twice_is_one(self):
        """As LAS X does in an image that it merged from the tiles of a scan."""
        self.assertEqual(read(lif.sequential(twice=True)), read(lif.sequential()))
        self.assertEqual(read(lif.sequential(twice=True))["status"], lc.READ)

    def test_one_setting_needs_no_colours(self):
        two = {1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}
        s = read(lif.image("one", ("Red", "Gray"), lif.setting(two, {405: 1, 488: 2})))
        self.assertEqual([c["dye"] for c in s["channels"]], ["Leica/DAPI", "Leica/FITC"])
        self.assertEqual([len(c["lines"]) for c in s["channels"]], [2, 2])

    def test_an_image_of_a_camera_has_no_such_setting(self):
        xe = element(lif.sequential())
        hw = xe.find("./Data/Image/Attachment")
        for child in list(hw):
            hw.remove(child)
        s = lc.channel_settings(xe)
        self.assertEqual((s["status"], s["channels"]), (lc.NONE, []))
        self.assertEqual(lc.corrected(s, ["a", "", "None"], [488.0, None, None]), (["a", None, None], [488.0, None, None]))

    def test_older_las_af(self):
        def rec(cls, name, attribute, data="0", variant=""):
            return (f'<FilterSettingRecord ClassName="{cls}" ObjectName="{name}" Attribute="{attribute}" Data="{data}" '
                    f'Variant="{variant}" />')
        # by name, as LAS AF writes them; the channels follow the number of the detector
        records = "".join((rec("CDetectionUnit", "HyD 2", "State", "2", variant="Active"),
                           rec("CDetectionUnit", "PMT 1", "State", "1", variant="Active"),
                           rec("CDetectionUnit", "PMT 3", "State", "3", variant="Active"),
                           rec("CDetectionUnit", "PMT 4", "State", "4", variant="Inactive"),
                           rec("CDetectionUnit", "PMT NDD1", "State", "1000", variant="Active"),    # not the detector 1
                           rec("CDetectionUnit", "PMT Trans", "State", "100", variant="Active"),
                           rec("CSpectrophotometerUnit", "SP Mirror Channel 1", "Stain", variant="FITC"),
                           rec("CSpectrophotometerUnit", "SP Mirror Channel 2", "Stain", variant="Cy3"),
                           rec("CSpectrophotometerUnit", "SP Mirror Channel 3", "Stain", variant="None"),
                           rec("CAotf", "AOTF (488)", "Intensity", "488", "20"), rec("CAotf", "AOTF (561)", "Intensity", "561", "0")))
        xe = element(lif.image("old", ("Green", "Red", "Blue", "Gray", "Gray"), f"<FilterSetting>{records}</FilterSetting>"))
        s = lc.channel_settings(xe)
        self.assertEqual([(c["detector"], c["dye"]) for c in s["channels"]],
                         [("PMT 1", "FITC"), ("HyD 2", "Cy3"), ("PMT 3", ""), ("PMT Trans", ""), ("PMT NDD1", "")])
        self.assertEqual([c["lines"] for c in s["channels"]], [[(488.0, 20.0)]] * 5)

    def test_what_is_put_in_the_place_of_the_values_of_bio_formats(self):
        s = read(lif.sequential())
        wrong = [DYES[2], *DYES[:2]]
        self.assertEqual(lc.corrected(s, wrong, [633.0, 405.0, None]), (DYES, [405.0, 488.0, 633.0]))
        self.assertEqual(lc.corrected(s, [None, "", None], [None] * 3), ([None] * 3, [None] * 3))    # ImProc fills its own
        two = dict(s, channels=[dict(c, lines=[(405.0, 1.0), (488.0, 1.0)]) for c in s["channels"]])
        self.assertEqual(lc.corrected(two, wrong, [405.0] * 3), (DYES, [None] * 3))       # the file does not say which line
        unsure = read(lif.sequential(luts=("Blue", "Red", "Green")))
        self.assertEqual(lc.corrected(unsure, wrong, [405.0] * 3), ([None] * 3, [None] * 3))

    def test_the_bits_that_the_file_states(self):
        one = "Image|ChannelDescription|Resolution"
        many = "ChannelDescription #{}|Resolution"
        for keys, n, bits in (({many.format(k): "12" for k in range(3)}, 3, [12]),
                              ({"ChannelDescription|Resolution": "14"}, 1, [14]),
                              ({many.format(0): "12"}, 3, [12]),            # <Image> without attribute: the last one only
                              ({many.format(k): "12" for k in range(2)}, 3, []),                    # not stated for all
                              ({many.format(k): b for k, b in enumerate(("16", "12"))}, 2, [12, 16]),
                              ({"Image #0|ChannelDescription|Resolution": "8", "Image #1|ChannelDescription|Resolution": "12"}, 1, [8]),
                              ({one: "12"}, 1, []), ({}, 1, [])):
            for where in ("global", "series"):
                self.assertEqual(lc.stated_bits({where: keys}, n), bits, keys)

    def test_an_image_whose_sizes_cannot_be_read_does_not_hide_the_others(self):
        class Image:
            dims = ("Y", "X")

            @property
            def shape(self):
                raise ValueError("stride")
        self.assertEqual(V.lif_tiles(Image()), 1)
        self.assertEqual(V.lif_tiles(types.SimpleNamespace(dims=("M", "Y", "X"), shape=(4, 2, 2))), 4)


class TestSaturation(unittest.TestCase):
    def test_the_stated_bits_are_the_limit_unless_the_image_holds_more(self):
        value = an.saturation_value
        lif_, czi = an.STATES_BITS[".lif"], an.STATES_BITS[".czi"]
        self.assertEqual(value(np.uint16, 16, 12, 4095, lif_), (4095.0, "2^12-1 (Resolution in the .lif = 12)"))
        self.assertEqual(value(np.uint16, 16, 14, 4095, czi), (16383.0, "2^14-1 (ComponentBitCount in the .czi = 14)"))
        self.assertEqual(value(np.uint16, 16, 12, None)[0], 4095)
        self.assertEqual(value(np.uint16, 16, 12, 4096, lif_), (65535.0, "dtype uint16 maximum (SignificantBits = 16); "
                                                                "Resolution in the .lif = 12, but the image holds 4096"))
        for stated in (None, 0, 16, 32):
            self.assertEqual(value(np.uint16, 16, stated, 10), value(np.uint16, 16))
        self.assertEqual(value(np.uint16, 12, 16, 10)[0], 4095)
        self.assertEqual(value(np.uint16, 16, "why", 10), (65535.0, "dtype uint16 maximum (SignificantBits = 16); why"))
        self.assertIsNone(value(np.float32, 32, 12, 1)[0])

    def test_the_bits_that_other_formats_state(self):
        image, one, many = ("Information|Image|" + x for x in ("ComponentBitCount", "Channel|ComponentBitCount",
                                                               "Channel|ComponentBitCount #{}"))
        for keys, bits in (({image: "12"}, [12]), ({image: "14", one: "14"}, [14]), ({image: "8"}, [8]),
                           ({image: "12", many.format(1): "12", many.format(2): "12"}, [12]),
                           ({image: "16", many.format(1): "16", many.format(2): "12"}, [12, 16]),
                           ({image: ""}, []), ({"HardwareSetting|Camera|ValidBits": "12"}, []), ({}, [])):
            self.assertEqual(an.camera_bits({"global": keys, "series": {}}, ".czi"), bits, keys)
        camera = "Camera Actual Bit Depth"
        for keys, bits in (({camera: "14", "Microscope " + camera: "14"}, [14]), ({"Microscope " + camera: "12"}, [12]), ({}, []),
                           ({camera + " #1": "12", camera + " #2": "16"}, [12, 16])):
            self.assertEqual(an.camera_bits({"global": {}, "series": keys}, ".vsi"), bits, keys)
        self.assertEqual(an.camera_bits({"global": {"uiBpcSignificant": "12", "uiBpcInMemory": "16"}}, ".nd2"), [12])
        leica = {"BytesInc": "0", "BitInc": "0"}                            # KNOWN_ISSUES 592: an .ims that was made from a .lif
        for keys, bits in (({"Resolution": "12", **leica}, [12]), ({"Resolution": "12"}, []), (leica, [])):
            self.assertEqual(an.camera_bits({"global": keys, "series": {}}, ".ims"), bits, keys)

    def test_the_bits_of_the_reference_image_of_an_oif(self):
        """KNOWN_ISSUES 592: Bio-Formats gives 16 bits for it, the file states 12; for the image itself Bio-Formats passes them on."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.original_metadata.json"), "w", encoding="utf8") as fh:
                json.dump({"global": {"[Reference Image Parameter] ValidBitCounts": "12"}, "series": {}}, fh)
            with mock.patch.object(an, "meta_dir_of", return_value=d):
                for ext in (".oif", ".oib"):
                    for series, bits in ((0, None), ("0", None), (1, 12), ("1", 12)):
                        self.assertEqual(an.bits_of_the_file({"path": "a" + ext, "series": series, "out_base": "a"}, 2), bits)

    def test_a_czi_analysed_by_an_earlier_version_is_analysed_again_once(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        for d in ("meta", "analysis"):
            os.makedirs(os.path.join(folder, d))
        row = dict(path=os.path.join(folder, "a.CZI"), out_tif=os.path.join(folder, "tif", "a.ome.tif"), out_base="a", channels="[]")
        record = dict(inputs=dict(channel_names=["one"]))

        saved = os.path.join(folder, "meta", "a.original_metadata.json")
        table = os.path.join(folder, "analysis", "a__intensity_stats.csv")

        def early(value, bits, record=record, highest=4000, **changed):
            with open(saved, "w", encoding="utf8") as fh:
                json.dump({"global": {"Information|Image|ComponentBitCount": bits}, "series": {}} if bits else [], fh)
            pd.DataFrame(dict(channel=[0], saturation_value=[value], max=[highest])).to_csv(table, index=False)
            return an.of_an_earlier_reading({**row, **changed}, {}, record)
        self.assertTrue(early(65535, "12"))
        self.assertTrue(early(65535, "14"))
        self.assertFalse(early(65535, "16"))
        self.assertFalse(early(255, "8"))
        self.assertFalse(early(4095, "12"))
        self.assertFalse(early(65535, "12", path=os.path.join(folder, "a.nd2")))
        self.assertFalse(early(65535, "12", highest=4096))                  # right: the image holds more than 12 bits
        self.assertTrue(early(None, "12", highest=None))                    # the table has lost its values
        self.assertFalse(early(None, "16", highest=None))
        early(4095, "12")
        self.put(table, b"")
        self.assertTrue(an.of_an_earlier_reading(row, {}, record))
        self.assertTrue(early(65535, ""))                                   # the saved metadata cannot be read: the table says it
        self.assertFalse(early(4095, ""))                                   # Bio-Formats passed the bits on
        self.assertFalse(early(255, ""))
        unread = dict(inputs=dict(channel_names=["one"], stated_bits=an.BITS_NOT_KNOWN))
        self.assertFalse(early(65535, "", record=unread))
        self.assertTrue(early(65535, "16", record=unread))                  # it can be read again
        os.remove(saved)
        self.assertEqual([an.of_an_earlier_reading(row, {}, r) for r in (record, unread)], [True, False])
        with mock.patch.object(an, "bits_of_the_file", return_value="ComponentBitCount in the .czi differs"):
            self.assertEqual([an.of_an_earlier_reading(row, {}, r) for r in (record, unread)], [True, True])
        for stated in (12, None):                                           # as it is now
            self.assertFalse(early(65535, "12", record=dict(inputs=dict(channel_names=["one"], stated_bits=stated))))

    @staticmethod
    def put(path, content):
        with open(path, "wb") as fh:
            fh.write(content)

    def test_the_lifetimes_of_an_earlier_version_are_fitted_again_once(self):
        """The table of fits of 1.3.1 and earlier has no column other_solution (known issues 108 and 109)."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(folder, "analysis"))
        row = dict(path=os.path.join(folder, "a.lif"), out_tif=os.path.join(folder, "tif", "a.ome.tif"), out_base="a", channels="[]")
        stats = pd.DataFrame(dict(channel=[0], saturation_value=[255], max=[200]))
        stats.to_csv(os.path.join(folder, "analysis", "a__intensity_stats.csv"), index=False)
        record = dict(inputs=dict(channel_names=["one"]))
        fits = os.path.join(folder, "analysis", "a__flim_fits.csv")
        with mock.patch.object(an, "bits_of_the_file", return_value=8):
            self.assertFalse(an.of_an_earlier_reading(row, {}, record))      # not a FLIM image
            old = b"tau1_ns,quality\n1.0,ok\n"
            for table, again in ((old, True), (old[:15], True), (old[:4], True), (b"", True), (bytes(40), True),      # also a damaged one
                                 (b"tau1_ns,other_solution\n1.0,\n", False)):
                self.put(fits, table)
                for stated in ({}, {an.STATED_BITS: 8}):
                    with self.subTest(table=table, stated=stated):
                        of = dict(inputs=dict(record["inputs"], **stated))
                        self.assertEqual(an.of_an_earlier_reading(row, {}, of), again)
                        self.assertFalse(an.of_an_earlier_reading(dict(row, path="a.czi"), {}, of))

    def test_an_export_that_came_or_was_replaced_after_the_analysis(self):
        """Known issue 357: the lifetimes of the stored decay, or of the earlier export, stayed without a word."""
        from lmproc import flim
        folder = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(folder, "analysis"))
        acfg = dict(flim=dict(fit=dict(source="auto"), ptu=dict(search_dirs=[folder])))
        row = dict(path=os.path.join(folder, "a.lif"), out_tif=os.path.join(folder, "tif", "a.ome.tif"), out_base="a", channels="[]", series=0)
        ptu = os.path.join(folder, flim.settings(acfg["flim"])["ptu"]["name_pattern"].format(image_path_safe="one", lif_stem="a"))

        def analysed():
            """As `analyse` writes it."""
            self.put(os.path.join(folder, "analysis", "a__flim_summary.json"), json.dumps(dict(image_path="one", ptu_export=flim.export_there(
                row["path"], "one", flim.settings(acfg["flim"])))).encode())

        def why(**cfg):
            return an.another_export(row, dict(flim=dict(acfg["flim"], **cfg)), dict(outputs=["analysis/a__flim_summary.json"]))
        analysed()
        self.assertEqual(why(), "")                                          # none then, none now
        self.put(ptu, b"first")
        self.assertIn("was put into its folder after its lifetimes were fitted", why())
        self.assertIn("put into its folder", an.drawn_otherwise(row, acfg, dict(outputs=["a__flim_summary.json"])))
        self.assertEqual(why(fit=dict(source="lasx_stored_decay")), "")      # no export is used
        analysed()
        self.assertEqual(why(), "")
        os.utime(ptu, ns=(1, 1))
        self.assertEqual(why(), "")                                          # another time, the same file
        self.put(ptu, b"other")
        self.assertIn("was replaced after its lifetimes were fitted", why())
        os.remove(ptu)
        self.assertEqual(why(), "")                                          # what was made of it stays
        self.put(os.path.join(folder, "analysis", "a__flim_summary.json"), b'{"image_path": "one"}')
        self.put(ptu, b"other")
        self.assertEqual(why(), "")                                          # an earlier version: not known

    def test_lifetimes_from_a_ptu_export_stay_when_it_cannot_be_read(self):
        """Fitted again without it, the image had the lifetimes of another decay and no phasor of each pixel, without a message."""
        from lmproc import flim
        folder = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(folder, "analysis"))
        source = os.path.join(folder, "a.lif")
        lif.write_lif(source, [lif.image("one", ("Blue",), OPEN)])
        row = dict(path=source, out_tif=os.path.join(folder, "tif", "a.ome.tif"), out_base="a", channels="[]", series=0)
        exports = os.path.join(folder, "exports")
        os.makedirs(exports)
        acfg = dict(flim=dict(fit=dict(source="auto"), ptu=dict(search_dirs=[exports])))
        name = flim.settings(acfg["flim"])["ptu"]["name_pattern"].format(image_path_safe="one", lif_stem="a")
        self.put(os.path.join(folder, "analysis", "a__flim_summary.json"), json.dumps(dict(image_path="one")).encode())

        def again(of, **cfg):
            pd.DataFrame(dict(decay_source=[of])).to_csv(os.path.join(folder, "analysis", "a__flim_fits.csv"), index=False)
            self.assertTrue(an.of_an_earlier_reading(row, acfg, {}))
            return an.inputs_can_be_read(row, dict(flim=dict(acfg["flim"], **cfg)))
        stored, of_ptu = "LAS X whole-image decay histogram", f"{flim.OF_A_PTU_EXPORT} (PTU export {name} (ptufile 1)); mask: none"
        self.assertTrue(again(stored))
        self.assertFalse(again(of_ptu))                                      # no export
        self.assertTrue(again(of_ptu, fit=dict(source="lasx_stored_decay")))  # not wanted any more
        self.put(os.path.join(exports, name), b"x")
        with mock.patch.object(flim, "PtuHistogramSource", side_effect=ImportError("ptufile is required")):
            self.assertFalse(again(of_ptu))
        with mock.patch.object(flim, "PtuHistogramSource"):
            self.assertTrue(again(of_ptu))
            # a table that another program holds open is not a damaged one: nothing is known of it
            with mock.patch.object(pd, "read_csv", side_effect=PermissionError(13, "in use")):
                self.assertFalse(an.of_an_earlier_reading(row, acfg, {}))
                self.assertFalse(an.inputs_can_be_read(row, acfg))

    def test_what_has_to_be_there_to_analyse_an_image_again(self):
        """The detection bands of a .vsi are in the saved metadata: without these its table would lose them. A .lif has to be
        there itself, and for a .czi the archive holds everything."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        for d in ("meta", "analysis"):
            os.makedirs(os.path.join(folder, d))
        saved = os.path.join(folder, "meta", "a.original_metadata.json")
        pd.DataFrame(dict(channel=[0], saturation_value=[65535], max=[4000])).to_csv(
            os.path.join(folder, "analysis", "a__intensity_stats.csv"), index=False)
        for content, possible in ((b'{"global": {}, "series": {"Camera Actual Bit Depth": "12"}}', [".vsi", ".czi", ".nd2"]),
                                  (b'{"global": {"cut', [".czi", ".nd2"]), (None, [".czi", ".nd2"])):
            os.remove(saved) if content is None else self.put(saved, content)
            rows = {ext: dict(path=os.path.join(folder, "gone" + ext), out_tif=os.path.join(folder, "tif", "a.ome.tif"),
                              out_base="a", channels="[]") for ext in an.STATES_BITS}
            self.assertEqual([ext for ext in (".vsi", ".czi", ".nd2", ".lif") if an.inputs_can_be_read(rows[ext], {})], possible)
            # and the .vsi that keeps its table is named
            self.assertTrue(an.of_an_earlier_reading(rows[".vsi"], {}, dict(inputs=dict(channel_names=["one"]))))
        # a projection of 1.3.1 that is damaged is made again from the OME-TIFF: its tables are not lost for it
        proj = os.path.join(folder, "meta", "a.proj.npz")
        np.savez(proj, t0=np.ones((1, 2, 2)), bin=1)
        self.assertEqual(an.load_projection(rows[".czi"], None, "z_and_t")[2], "a.proj.npz[t0]")
        with open(proj, "rb") as fh:
            whole = fh.read()
        for content in (b"", whole[:100], whole[:60] + b"\0" * 60 + whole[120:]):
            self.put(proj, content)
            P, _, text = an.load_projection(rows[".czi"], None, "z_and_t")
            self.assertIsNone(P)
            self.assertIn("recomputed from OME-TIFF (proj.npz cannot be read: ", text)
        said = an.kept_texts([rows[".vsi"], dict(rows[".lif"], out_base="b"), dict(rows[".lif"], out_base="c")])
        self.assertEqual([n for n, _ in said], [2, 1])
        self.assertIn("is not the file that was converted; or its decays were fitted from a PTU export", said[0][1])
        self.assertIn("in another program: b, c. Put the .lif", said[0][1])
        self.assertIn('cannot be read: a. With the source file in its place, run --steps catalog,convert --match "[.]vsi$" --force', said[1][1])

    def test_what_the_table_says_when_there_is_not_one_number(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(folder, "meta"))
        row = dict(path="a.czi", out_tif=os.path.join(folder, "tif", "a.ome.tif"), out_base="a")
        key = "Information|Image|Channel|ComponentBitCount #{}"
        for bits, found in ((("12", "12"), 12), (("16", "12"), "ComponentBitCount in the .czi differs between the channels (12, 16)"),
                            ((), None)):
            with open(os.path.join(folder, "meta", "a.original_metadata.json"), "w", encoding="utf8") as fh:
                json.dump({"global": {key.format(k): b for k, b in enumerate(bits)}}, fh)
            self.assertEqual(an.bits_of_the_file(row, 2), found)

    def test_bits_that_are_not_known_are_named_only_where_they_matter(self):
        """An .nd2 of 12 bits has them from Bio-Formats: its value is right without the saved metadata."""
        self.assertEqual(an.saturation_value("uint16", 12, an.BITS_NOT_KNOWN), (4095, "2^12-1 (OME SignificantBits = 12)"))
        value, rule = an.saturation_value("uint16", 16, an.BITS_NOT_KNOWN)
        self.assertEqual(value, 65535)
        self.assertIn(an.BITS_NOT_KNOWN, rule)

    def test_the_highest_value(self):
        for dtype, values in ((np.uint16, [3, 9, 4]), (np.int16, [-7, -3, -5]), (np.uint32, [3, 70000]), (np.float32, [0.5, 2])):
            h = an.Hist(dtype)
            self.assertIsNone(h.highest())
            h.add(np.array(values, dtype))
            self.assertEqual(h.highest(), max(values))

    def test_the_qc_step_takes_the_value_of_the_table(self):
        self.assertEqual(qm.recorded_saturation(pd.DataFrame(dict(saturation_value=[None, 4095.0]))), 4095)
        for table in (pd.DataFrame(dict(saturation_value=[None])), pd.DataFrame(dict(channel=[0]))):
            self.assertIsNone(qm.recorded_saturation(table))


class TestLaserLines(unittest.TestCase):
    def windows(self, image):
        import liffile

        class Lif:
            images = [types.SimpleNamespace(path=image[0], xml_element=element(image), parent_image=None)]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        acfg = an.settings(ta.base_cfg(tempfile.gettempdir()))
        with mock.patch.object(liffile, "LifFile", lambda p: Lif()):
            return spx.lif_windows("a.lif", image[0], 0, [dict(index=k, name=f"ch{k}", role="FL") for k in range(3)], acfg)

    def test_each_channel_has_those_of_its_own_sequence(self):
        w = self.windows(lif.sequential())
        self.assertEqual([[x["nm"] for x in json.loads(r["excitation"])] for r in w["channels"]], [[405], [488], [633]])
        self.assertEqual([r["sequence"] for r in w["channels"]], [0, 1, 2])
        self.assertEqual(sorted((x["wavelength_nm"], x["sequence"]) for x in w["lasers"]), [(405, 0), (488, 1), (633, 2)])

    def test_none_when_the_sequence_is_not_known(self):
        w = self.windows(lif.sequential(luts=("Blue", "Red", "Green")))
        self.assertEqual([(json.loads(r["excitation"]), r["sequence"]) for r in w["channels"]], [([], None)] * 3)
        self.assertEqual(w["lasers"], [])
        why = [m["reason"] for m in w["missing"] if m["field"] == "excitation"]
        self.assertEqual(len(why), 3)
        self.assertIn("does not show in which sequence it was scanned: channel 1 has the colour table 'Red'", why[0])

    def test_no_reason_that_is_not_true_when_the_setting_is_not_read(self):
        name, xml, pixels = lif.sequential()
        w = self.windows((name, xml.replace("ATLConfocalSettingDefinition", "ATLCameraSettingDefinition"), pixels))      # a camera: up to 1.4.2 "no HardwareSetting attachment"
        self.assertEqual({m["reason"] for m in w["missing"] if m["field"] in ("hardware_setting", "detection_band")},
                         {"the HardwareSetting attachment has no settings of a confocal scanner; those of a camera or another kind are not read for this table"})
        w = self.windows((name, re.sub(r'IntensityDev="[^"]*"', 'IntensityDev="0"', xml), pixels))
        why = [m["reason"] for m in w["missing"] if m["field"] == "excitation"]
        self.assertTrue(why and all("in AotfList" in x and "LaserArray" in x for x in why), w["missing"])
        w = self.windows((name, xml.replace('Name="HardwareSetting"', 'Name="HardwareSettingList"'), pixels))
        self.assertEqual([m["reason"] for m in w["missing"] if m["field"] == "hardware_setting"],
                         ["no HardwareSetting attachment; the HardwareSettingList of older files is not read for this table"])
        self.assertFalse([m for m in w["missing"] if m["field"] == "excitation"], w["missing"])
        self.assertEqual({m["reason"] for m in w["missing"] if m["field"] == "detection_band"}, {"no HardwareSetting attachment"})

    def test_a_channel_without_a_detector_is_said_to_have_none(self):
        """The reason was "detector 'None' not in DetectorList" (known issue 442)."""
        w = self.windows(lif.sequential())
        self.assertEqual({m["reason"] for m in w["missing"] if m["field"] == "detection_band"}, {"the file names no detector beside this channel"})


class TestTheNoteOfTheRun(unittest.TestCase):
    def test_it_says_replaced_only_of_what_was_replaced(self):
        def note(reason="", **new):
            return cv.lif_channel_note({cv.LIF_CHECK: dict(status="", reason=reason), "enriched": {
                f"Channel[{k}].{field}(corrected)": v for k, (field, v) in enumerate(new.items())}})
        self.assertEqual(note(), "")
        self.assertIn("were replaced by those that the file states for each channel; see", note(Name="none -> Leica/DAPI"))
        self.assertIn("were left out, because the file states no dye or more than one laser line", note(ExcitationWavelength="555.0 -> none nm"))
        self.assertIn("for each channel, or left out where", note(Name="a -> b", ExcitationWavelength="555.0 -> none nm"))
        self.assertIn("were left out, because the setting in the file does not confirm them (why)", note("why", Name="a -> none"))


class WithBioFormats(unittest.TestCase):
    """catalog, convert, render, analyse and report on one .lif with five images."""

    @classmethod
    def setUpClass(cls):
        why = core.java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        tmp = os.path.realpath(d.name)
        self.src, self.out = os.path.join(tmp, "src", "2030_01_01_test"), os.path.join(tmp, "out")
        for folder in (self.src, os.path.join(tmp, "cfg")):
            os.makedirs(folder)
        full = np.arange(3 * 16 * 24).reshape(3, 16, 24) % 4000
        full[1, 4:8, :5] = 4095                                         # 20 voxels at the highest value of 12 bits
        summed = full.copy()
        summed[0, 0, 0] = 5000                                          # more than 12 bits can hold
        single = {1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}
        lif.write_lif(os.path.join(self.src, "a.lif"), [
            lif.sequential("scan"), lif.sequential("twelve", bits=12, pixels=full, plain=True),
            lif.sequential("sum", bits=12, pixels=summed, twice=True),
            lif.sequential("colours", luts=("Blue", "Red", "Green")),
            lif.image("one", ("Blue", "Green"), lif.setting(single, {405: 1}))])
        self.cfg = ta.base_cfg(self.out)
        self.cfg.update(sources=[os.path.join(tmp, "src")], config_dir=os.path.join(tmp, "cfg"))
        self.cfg["undated"]["action"] = "convert"

    def run_steps(self, *steps, **opts):
        from improc import provenance as pv
        from lmproc import cli
        logs = []
        pv.start_run(None)
        failed = cli.run_steps(core.ns(**opts), self.cfg, self.cfg["work_dir"], list(steps), core.VERSIONS,
                               lambda *x, at=None: logs.append(" ".join(map(str, x))))
        self.assertFalse([k for k, v in failed.items() if v and k in steps], logs)
        # the pixel size of an image that is not found in the .lif by its name is not compared either: not looked at here
        # nor is it that the made-up images hold the same pixels (test_repeated_planes.py)
        return [x for x in logs if not x.startswith("WARNING convert: the pixel size of ") and "hold exactly the same pixels" not in x]

    def files(self, end):
        """name of the image -> path of its file <base><end>."""
        found = {}
        for d, _, names in os.walk(self.out):
            for n in names:
                if n.endswith(end) and "_superseded" not in d:
                    base = n[:-len(end)]
                    found[next(k for k in ("scan", "twelve", "sum", "colours", "one") if base.endswith(k))] = os.path.join(d, n)
        return found

    def table(self, name, kind):
        return pd.read_csv(self.files(f"__{kind}.csv")[name])

    def json_of(self, name, end):
        with open(self.files(end)[name], encoding="utf8") as fh:
            return json.load(fh)

    def edit(self, name, end, change):
        j = self.json_of(name, end)
        change(j)
        with open(self.files(end)[name], "w", encoding="utf8") as fh:
            json.dump(j, fh)

    def rows(self):
        t = pd.read_csv(os.path.join(self.cfg["work_dir"], "catalog_series.csv"))
        return {r["name"]: r for r in t.to_dict("records")}

    def methods(self):
        with open(os.path.join(self.cfg["work_dir"], "reports", "METHODS_batch_conversion.md"), encoding="utf8") as fh:
            return " ".join(fh.read().split())

    def statuses(self):
        return {k: an.analysis_status(r, an.settings(self.cfg))[0] for k, r in self.rows().items()}

    def ome(self, name):
        """(dye, excitation wavelength) of each channel in the OME-TIFF."""
        with tifffile.TiffFile(self.files(".ome.tif")[name]) as tf:
            tags = re.findall(r"<Channel .*?>", tf.ome_metadata)
        return [tuple((re.findall(f'{k}="(.*?)"', t) or [None])[0] for k in ("Name", "ExcitationWavelength")) for t in tags]

    def test_bio_formats_gives_the_names_to_the_wrong_channels(self):
        """The reason for all this. When this test fails after a change of Bio-Formats, look whether it is still needed."""
        from lmproc.bf import Source, jstr
        with mock.patch.object(Source, "_correct_lif_channels", lambda self: {}), Source(os.path.join(self.src, "a.lif")) as src:
            names = [jstr(src.meta.getChannelName(0, c)) for c in range(3)]
            bits = int(src.meta.getPixelsSignificantBits(1).getValue())
        self.assertEqual((names, bits), ([DYES[2], *DYES[:2]], 16))

    def test_the_laser_of_a_wrong_wavelength_is_taken_out_and_listed(self):
        from java.lang import Double, Float
        from lmproc.bf import Source
        from ome.units import UNITS
        from ome.units.quantity import Length
        from ome.xml.model.primitives import PercentFraction
        with Source(os.path.join(self.src, "a.lif")) as src:
            for c, nm in enumerate((488, 488)):                         # channel 0: 405 nm in the file; channel 1: 488 nm
                src.meta.setChannelExcitationWavelength(Length(Double(nm), UNITS.NANOMETER), 0, c)
                src.meta.setChannelLightSourceSettingsID(f"LightSource:0:{c}", 0, c)
                src.meta.setChannelLightSourceSettingsAttenuation(PercentFraction(Float(0.25)), 0, c)
            changes = src._set_lif_channels(0, read(lif.sequential()))
            self.assertEqual(changes, {"Channel[0].ExcitationWavelength(corrected)": "488.0 -> 405.0 nm",
                                       "Channel[0].LightSourceSettings(removed)": "LightSource:0:0, attenuation 0.25"})
            pixels = src.meta.getRoot().getImage(0).getPixels()
            self.assertEqual([pixels.getChannel(c).getLightSourceSettings() is None for c in (0, 1)], [True, False])

    def test_a_name_with_letters_that_bio_formats_does_not_know(self):
        """It gives them as other characters. The image is found all the same, and the right one of two."""
        from lmproc.bf import Source, jstr
        path = os.path.join(self.src, "letters.lif")
        other = lif.image("\u03b2 2", ("Blue", "Green"), lif.setting({1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}, {405: 1}))
        lif.write_lif(path, [lif.sequential("\u03b2 1 \u2019x\u2019 \u03a9"), other, lif.sequential("caf\u00e9 \u00b5m")])
        with Source(path) as src:
            self.assertEqual({k: v["status"] for k, v in src.lif_channels.items()}, dict.fromkeys(range(3), lc.READ))
            names = [[jstr(src.meta.getChannelName(s, c)) for c in range(int(src.meta.getChannelCount(s)))] for s in range(3)]
        self.assertEqual(names, [DYES, ["Leica/DAPI", "Leica/FITC"], DYES])

    def test_an_image_with_such_a_name_has_its_own_channels_in_every_step(self):
        """Known issue 439: up to 1.4.2 its channels were UNKNOWN and grey, and no table of spectral windows and no lifetimes were made of it. When only
        the letter tells two images apart, each gets its own, not those of the other one."""
        from lmproc import naming as nm
        from lmproc.catalog import lif_block_sha256, probe_file
        import test_published_promises_analysis as promises
        from test_lif_sizes import row_of
        path = os.path.join(self.src, "letters.lif")
        both = lif.setting({1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}, {405: 1})
        images = [lif.sequential("\u0394recA"), lif.image("recA", ("Blue", "Green"), both), lif.image("H2B\u2019mCherry", ("Red", "Blue"), both, pixels=np.ones((2, 16, 24)))]
        decays = promises.flim_image([promises.decay(3000, [(1, 2.0)])], 0.1, 8e7, 0.1, 12.5)
        with_decays = os.path.join(self.src, "decays.lif")
        promises.write_lif(with_decays, images, {0: decays, 2: decays})
        lif.write_lif(path, images)
        rows = probe_file(row_of(path), {})[0]
        self.assertEqual([(r["name"], r["lif_entry"], r["lif_uuid"][-1]) for r in rows], [("recA", 0, "0"), ("recA", 1, "1"), ("H2B  mCherry", 0, "2")])
        chans = [json.loads(r["channels"]) for r in rows]
        self.assertEqual([[c["colour"] for c in cs] for cs in chans], [["blue", "green", "red"], ["blue", "green"], ["red", "blue"]])
        self.assertFalse([c for cs in chans for c in cs if "lif-xml-mismatch" in c["rule"]])
        for r, cs, (name, _, pixels) in zip(rows, chans, images):
            self.assertEqual(spx.lif_windows(path, r["name"], r["lif_entry"], cs, {"spectral": {}})["meta"]["image_path"], name)
            self.assertEqual(an.flim_images_of(with_decays, r["name"], r["lif_entry"]), [name + "/FLIM"] if name != "recA" else [])
            self.assertEqual(lif_block_sha256(path, r["name"], r["lif_entry"]), hashlib.sha256(pixels).hexdigest())
        with self.assertRaises(nm.NotFound):
            an.flim_images_of(path, "recA", 2)
        # a Bio-Formats that spells some letters right: nothing is taken where two images fit one series
        lif.write_lif(path, [lif.image("\u00e9recA", ("Red", "Blue"), both), images[1]])
        with mock.patch.object(nm, "as_bioformats_spells", lambda p: str(p).replace("\u00e9", "")):
            rows = probe_file(row_of(path), {})[0]
        self.assertEqual([(r["name"], r["lif_entry"]) for r in rows], [("\u00e9recA", 0), ("recA", -1)])
        self.assertEqual(nm.images_named(["\u03b2 1", "b"], "\u03b2 1"), [0])
        self.assertEqual(nm.images_named(["a\tb", "a b"], "a b"), [1])

    def test_an_archive_without_these_names_is_converted_again(self):
        """Known issue 439: the record of an earlier version has channels without names, so the PNGs are grey."""
        lif.write_lif(os.path.join(self.src, "a.lif"), [lif.sequential("\u03b2 one"), lif.sequential("scan")])
        self.run_steps("catalog", "convert")
        named = self.json_of("one", ".conversion.json")["channels"]

        def as_142(j):
            j["channels"] = [dict(index=c, name=None, role="UNKNOWN", colour=None, rule="no-name;lif-xml-mismatch(0 descriptions vs 3 channels)")
                             for c in range(3)]
        self.edit("one", ".conversion.json", as_142)
        logs = self.run_steps("convert")
        self.assertEqual(len([x for x in logs if "NOT ACCEPTED AS DONE" in x and "a__s00" in x and "known issue 439" in x]), 1, logs)
        self.assertEqual(self.json_of("one", ".conversion.json")["channels"], named)
        self.assertFalse([x for x in self.run_steps("convert") if "NOT ACCEPTED" in x])

    def names_of(self, *images):
        """(status of the setting, [name of each channel]) per series of a .lif with these images, as `convert` takes them."""
        from lmproc.bf import Source, jstr
        path = os.path.join(self.src, "names.lif")
        lif.write_lif(path, images)
        with Source(path) as src:
            return [(src.lif_channels[s]["status"], [jstr(src.meta.getChannelName(s, c)) for c in
                                                     range(int(src.meta.getChannelCount(s)))]) for s in range(src.series_count)]

    def test_an_image_is_not_taken_for_another_one_of_its_name(self):
        """liffile before 2026.10.3 keeps the last of two images of one name, then nothing is said of either; a later one keeps
        both, and each has its own dyes. Bio-Formats writes the line break of a name in another way."""
        import liffile
        two = lif.image("a b", ("Blue", "Green"), lif.setting({1: ("Leica/HOECHST", "Blue"), 2: ("Leica/EGFP", "Green")}, {405: 1}))
        named, left_out = ["Leica/HOECHST", "Leica/EGFP"], (lc.NOT_CONFIRMED, [None] * 3)
        for name in ("a&#10;b", "a&#xA;b", "a&#9;b", "a&#13;b"):
            self.assertEqual(self.names_of(lif.sequential(name), two), [left_out, (lc.READ, named)], name)
        lif.write_lif(os.path.join(self.src, "names.lif"), (two, two))
        with liffile.LifFile(os.path.join(self.src, "names.lif")) as f:
            both = len(f.images) == 2
        self.assertEqual(self.names_of(two, two), [(lc.READ, named) if both else (lc.NOT_CONFIRMED, [None] * 2)] * 2)
        self.assertEqual(self.names_of(lif.sequential("a b"), two),
                         [(lc.READ, DYES), (lc.READ, named)] if both else [left_out, (lc.NOT_CONFIRMED, [None] * 2)])
        self.assertEqual(self.names_of(lif.sequential("a  b"), two), [(lc.READ, DYES), (lc.READ, named)])

    def test_two_images_of_one_name_do_not_get_the_dyes_or_the_place_of_each_other(self):
        """Up to 1.4.0 the first one got the names, the colours and the identifiers of the last (known issue 166). liffile before 2026.10.3 keeps
        one of the two, then nothing is said of either; a later one keeps both, and each has its own."""
        import liffile
        from lmproc import catalog
        from lmproc.convert import RESUME_OTHER_NAMES, resume_state

        def named(name, dyes, **more):
            return lif.image(name, ("Blue", "Green"), lif.setting({1: ("", "Blue"), 2: ("", "Green")}, {405: 1}), properties=[
                dict(DetectorName=f"HyD S {k + 1}", DyeName=d) for k, d in enumerate(dyes)], **more)
        path = os.path.join(self.src, "a.lif")
        lif.write_lif(path, [named("one", ("DAPI", "GFP")), named("one", ("mCherry", "Cy5"), xy=(20, 12)), named("scan", ("DAPI", "GFP"))])
        rows, _ = catalog.probe_file(pd.Series(dict(path=path, name="a.lif", ext=".lif")), self.cfg)
        with liffile.LifFile(path) as f:
            both = len(f.images) == 3
        names = [[c["name"] for c in json.loads(r["channels"])] for r in rows]
        if both:
            self.assertEqual(names, [[f"HyD S {k} ({d})" for k, d in enumerate(dyes, 1)] for dyes in (("DAPI", "GFP"), ("mCherry", "Cy5"), ("DAPI", "GFP"))])
            self.assertEqual([r["lif_entry"] for r in rows[:2]], [0, 1])
            self.assertEqual(len({r["lif_uuid"] for r in rows}), 3)
        else:
            self.assertEqual([[not n for n in x] for x in names], [[True] * 2, [True] * 2, [False] * 2])
            self.assertEqual([(r["lif_entry"], r.get("lif_uuid")) for r in rows[:2]], [(-1, None)] * 2)
        self.assertEqual(rows[2]["lif_entry"], 0)
        self.run_steps("catalog", "convert")
        listed = pd.read_csv(os.path.join(self.cfg["work_dir"], "catalog_series.csv"))
        row = dict(listed[listed.series == 0].iloc[0])
        self.assertTrue(resume_state(row)[0], resume_state(row))
        folder, base = os.path.dirname(os.path.dirname(row["out_tif"])), row["out_base"]
        record = os.path.join(folder, "meta", base + ".conversion.json")
        with open(record, encoding="utf8") as fh:
            earlier = json.load(fh)
        earlier["channels"][0]["name"] = "HyD S 1 (mCherry)"
        earlier["versions"]["lmproc"] = "1.4.1"
        with open(record, "w", encoding="utf8") as fh:
            json.dump(earlier, fh)
        if both:                                              # 1.4.1 and later never gave such names: one that a person typed since then stays
            self.assertTrue(resume_state(row)[0], resume_state(row))
        earlier["versions"]["lmproc"] = "1.4.0"
        with open(record, "w", encoding="utf8") as fh:
            json.dump(earlier, fh)
        self.assertEqual(resume_state(row), (False, RESUME_OTHER_NAMES))
        logs = self.run_steps("catalog", "convert")
        self.assertTrue([x for x in logs if base in x and RESUME_OTHER_NAMES in x], logs)
        self.assertTrue(resume_state(row)[0], resume_state(row))

    def test_lmproc_verify_names_the_dyes_that_bio_formats_does_not_give(self):
        """LAS X 4 with detectors whose dye stands only beside the channel."""
        from lmproc import verify_cli
        none = [lif.setting({k: ("", lut)}, {nm: 2}) for k, lut, nm in ((1, "Blue", 405), (2, "Green", 488))]
        dyes = [dict(DetectorName=f"HyD S {k + 1}", DyeName=d, SequentialSettingIndex=k) for k, d in enumerate(DYES[:2])]
        lif.write_lif(os.path.join(self.src, "a.lif"), [lif.image("one", ("Blue", "Green"), none[1], none, properties=dyes),
                                                         lif.sequential("scan")])
        self.run_steps("catalog", "convert")
        with mock.patch("builtins.print") as shown:
            code = verify_cli.main(["--source", os.path.join(self.src, "a.lif"), "--series", "0", "--ome-tiff",
                                    self.files(".ome.tif")["one"], "--out", os.path.join(os.path.dirname(self.out), "checked")])
        self.assertEqual(code, 0)
        self.assertEqual([x for x in (str(c.args[0]) for c in shown.call_args_list) if "channel names" in x], [
            "  channel names: channels [0, 1] not compared: Bio-Formats gives no name for them; the setting in the source states "
            "0: Leica/DAPI, 1: Leica/ALEXA 488"])

    def test_pictures_with_the_names_of_other_channels_are_made_again(self):
        """Up to 1.3.1 an image with a Greek letter in its name got the names of Bio-Formats in its PNGs and tables too. It is converted again (known issue
        439), and its pictures and tables are made again with the names that the file states."""
        lif.write_lif(os.path.join(self.src, "a.lif"), [lif.sequential("\u03b2 one"), lif.sequential("scan")])
        self.run_steps("catalog", "convert", "render", "analyse", "report")

        def pngs():
            return sorted(n for d, _, names in os.walk(self.out) for n in names if d.endswith("png") and "s00_one" in n)
        right = pngs()
        self.assertTrue([n for n in right if "ch00_ch0_blue" in n], right)
        shifted = [DYES[2], *DYES[:2]]
        names = [c["name"] for c in self.json_of("one", ".conversion.json")["channels"]]
        self.assertEqual([c["name"] for c in self.json_of("scan", ".conversion.json")["channels"]], names)

        def as_131(j):
            j.pop(cv.LIF_CHECK)
            for c, name in zip(j["channels"], shifted if j["source_series"] == 0 else ()):
                c.update(name=name, rule=c["rule"] + ";lif-xml-mismatch(0 descriptions vs 3 channels)")
        for k in ("one", "scan"):
            self.edit(k, ".conversion.json", as_131)
        logs = self.run_steps("catalog", "convert", "render", "analyse", "report")
        self.assertEqual([re.search(r"a__s\d+", x)[0] for x in logs if "NOT ACCEPTED AS DONE" in x], ["a__s00"], logs)
        self.assertEqual(self.table("one", "intensity_stats")["name"].unique().tolist(), names)
        self.assertEqual(pngs(), right)
        self.assertFalse([x for x in self.run_steps("catalog", "convert") if "too can show" in x or "NOT ACCEPTED" in x])

    def test_a_catalogue_of_an_earlier_version(self):
        """`convert` run without `catalog` after the update: the names that it puts right or takes out are not filled in again from
        the catalogue, and the images whose pictures will have the names of the catalogue are named."""
        lif.write_lif(os.path.join(self.src, "a.lif"), [lif.sequential("line&#10;one"), lif.sequential(
            "line&#10;colours", luts=("Blue", "Red", "Green")), lif.sequential("scan")])
        self.run_steps("catalog")
        path = os.path.join(self.cfg["work_dir"], "catalog_series.csv")
        t = pd.read_csv(path)
        for i, name in t["name"].items():
            if name != "scan":
                channels = json.loads(t.loc[i, "channels"])
                self.assertTrue(all("lif-xml-mismatch" in c["rule"] for c in channels), channels)
                t.loc[i, "channels"] = json.dumps([dict(c, name=n) for c, n in zip(channels, (DYES[2], *DYES[:2]))])
        t.to_csv(path, index=False)
        said = [x for x in self.run_steps("convert") if x.startswith("WARNING convert") and "can show" in x]
        self.assertEqual(len(said), 1, said)
        self.assertIn("2 .lif image(s) too can show the names", said[0])
        self.assertIn("a__s00_line_10_one, a__s01_line_10_colours. Run", said[0])
        self.assertEqual([self.ome("one"), self.ome("colours")], [[(None, None)] * 3] * 2)
        for name in ("one", "colours"):
            self.assertFalse([k for k in self.json_of(name, ".conversion.json")["enriched"] if k.endswith("].Name")])
        self.assertFalse([x for x in self.run_steps("catalog") if "WARNING" in x])
        self.run_steps("catalog", "convert", match="[.]lif$", force=True)
        self.assertFalse([x for x in self.run_steps("render", "convert") if "too can show" in x])

    def test_lmproc_verify_says_which_names_it_did_not_compare(self):
        from lmproc import verify_cli
        self.run_steps("catalog", "convert")
        out = os.path.join(os.path.dirname(self.out), "checked")
        for series, name, said in ((3, "colours", True), (0, "scan", False)):
            with mock.patch("builtins.print") as shown:
                code = verify_cli.main(["--source", os.path.join(self.src, "a.lif"), "--series", str(series),
                                        "--ome-tiff", self.files(".ome.tif")[name], "--out", out])
            lines = [str(c.args[0]) for c in shown.call_args_list]
            self.assertEqual(code, 0, lines)
            self.assertEqual([x for x in lines if "channel names" in x], [
                "  channel names: channels [0, 1, 2] not compared: the setting in the source does not confirm the names that "
                "Bio-Formats gives (channel 1 has the colour table 'Red', its detector 'Green')"] if said else [])

    def test_saved_metadata_that_is_gone_or_damaged(self):
        """The bits are read from it. Without it `analyse` says that they are not known, and reads them when it is back."""
        self.run_steps("catalog", "convert", "render", "analyse", "report")
        saved = self.files(".original_metadata.json")["twelve"]
        with open(saved, "rb") as fh:
            whole = fh.read()
        for damage in (lambda: os.remove(saved), lambda: self.put(saved, whole[:500])):
            damage()
            logs = self.run_steps("analyse", match_base="twelve", force=True)
            said = [x for x in logs if "the bits that the source file states are not known" in x]
            self.assertEqual(len(said), 1, logs)
            t = self.table("twelve", "intensity_stats")
            self.assertTrue(t.saturation_rule.str.contains(an.BITS_NOT_KNOWN).all())
            self.assertFalse([x for x in self.run_steps("analyse") if "WARNING" in x or "analysed again" in x])
            self.put(saved, whole)
            self.assertEqual(self.statuses()["twelve"], an.STATUS_OF_AN_EARLIER_READING)
            said = [x for x in self.run_steps("analyse") if "analysed again" in x]
            self.assertEqual([("could not be read then" in x) for x in said], [True], said)
            self.assertEqual(set(self.table("twelve", "intensity_stats").saturation_value), {4095})
            self.assertEqual(set(self.statuses().values()), {"ok"})

    @staticmethod
    def put(path, content):
        with open(path, "wb") as fh:
            fh.write(content)

    def test_a_whole_run_and_an_archive_of_an_earlier_version(self):
        logs = self.run_steps("catalog", "convert", "render", "analyse", "report")
        # the OME-TIFF
        right = list(zip(DYES, ("405.0", "488.0", "633.0")))
        self.assertEqual({k: self.ome(k) for k in ("scan", "twelve", "sum")}, dict.fromkeys(("scan", "twelve", "sum"), right))
        self.assertEqual([n for n, _ in self.ome("one")], ["Leica/DAPI", "Leica/FITC"])
        self.assertFalse([x for x in self.ome("colours") if x[0] in DYES or x[1]], self.ome("colours"))
        rec = {k: self.json_of(k, ".conversion.json") for k in self.files(".conversion.json")}
        self.assertEqual(len(rec), 5)
        self.assertEqual({r["status"] for r in rec.values()}, {"ok"})
        self.assertEqual({k: r[cv.LIF_CHECK]["status"] for k, r in rec.items()},
                         dict(scan=lc.READ, twelve=lc.READ, sum=lc.READ, one=lc.READ, colours=lc.NOT_CONFIRMED))
        self.assertEqual(rec["scan"]["enriched"]["Channel[0].Name(corrected)"], "Leica/SiR -> Leica/DAPI")
        said = {k: [x for x in logs if x.startswith("note ") and re.search(rf"{k}: channel names", x)] for k in rec}
        self.assertEqual({k: len(v) for k, v in said.items()}, dict(scan=1, twelve=1, sum=1, colours=1, one=0), logs)
        self.assertIn("replaced by those that the file states", said["scan"][0])
        self.assertIn("left out, because the setting in the file does not confirm them (channel 1 has", said["colours"][0])
        self.assertFalse([x for x in logs if "known issue 101" in x])
        compared, early = "were taken from the stored setting of each channel", "version 1.3.1 or earlier"
        self.assertIn(compared, self.methods())
        self.assertNotIn(early, self.methods())
        # saturation and laser lines
        stats = {k: self.table(k, "intensity_stats") for k in rec}
        self.assertEqual({k: set(t.saturation_value) for k, t in stats.items()},
                         dict(scan={65535}, twelve={4095}, sum={65535}, colours={65535}, one={65535}))
        t = stats["twelve"]
        self.assertEqual(t[t.population == "all_voxels"].saturated_n.tolist(), [0, 20, 0])
        self.assertTrue(t.saturation_rule.str.contains("Resolution in the .lif = 12").all())
        self.assertTrue(stats["sum"].saturation_rule.str.contains("= 12, but the image holds 5000").all())
        t = self.table("scan", "spectral_windows")
        lines = [[v["nm"] for v in json.loads(x)] for x in t[t.record == "detection_band"].excitation]
        self.assertEqual(lines, [[405], [488], [633]])
        self.assertEqual(set(self.statuses().values()), {"ok"})
        self.assertFalse([x for x in self.run_steps("convert", "analyse") if "analysed again" in x or "known issue" in x])

        # the archive as 1.3.1 left it: no word of these checks, the saturation value of the 16 bits in which the values are stored
        for k in rec:
            self.edit(k, ".conversion.json", lambda j: j.pop(cv.LIF_CHECK))
            self.edit(k, "__analysis.json", lambda j: j["inputs"].pop(an.STATED_BITS))
        wrong = stats["twelve"].assign(saturation_value=65535, saturated_n=0)
        wrong.to_csv(self.files("__intensity_stats.csv")["twelve"], index=False)
        old = an.STATUS_OF_AN_EARLIER_READING
        self.assertEqual(self.statuses(), dict(scan=old, twelve=old, sum=old, colours=old, one="ok"))
        logs = self.run_steps("analyse", combine=True)
        self.assertEqual(len([x for x in logs if f"not-verified (analysis status {old}, run the step analyse)" in x]), 4, logs)
        logs = self.run_steps("convert", "render", "analyse", "report")
        warned = [x for x in logs if x.startswith("WARNING convert: 1 .lif file(s) were converted by an earlier version")]
        self.assertEqual(len(warned), 1, logs)
        self.assertNotIn(compared, self.methods())                          # a text for a paper says what is in the files
        self.assertIn(f"TODO: 5 of the 5 verified OME-TIFFs were made of `.lif` files by {early}", self.methods())
        again = [x for x in logs if "known issues 100, 102, 108 and 109" in x]
        self.assertEqual(len(again), 4, logs)
        self.assertEqual(self.table("twelve", "intensity_stats").saturated_n.tolist(), stats["twelve"].saturated_n.tolist())
        self.assertEqual(set(self.statuses().values()), {"ok"})
        self.assertFalse([x for x in self.run_steps("analyse") if "known issues 100, 102, 108 and 109" in x])      # once
        # what the warning says to do
        command = re.search(r'--steps catalog,convert --match "(.*?)" --force', warned[0])
        self.run_steps("catalog", "convert", match=command.group(1), force=True)
        logs = self.run_steps("render", "analyse", "report")
        self.assertFalse([x for x in self.run_steps("convert") if "known issue 101" in x], logs)
        self.assertEqual({r["status"] for r in map(lambda k: self.json_of(k, ".conversion.json"), rec)}, {"ok"})

    def test_a_source_that_is_another_file_now(self):
        """The figures are not those of the file that stands under the name now (known issue 142): moved aside, until the file is back."""
        self.run_steps("catalog", "convert", "render", "analyse", "report")
        source = os.path.join(self.src, "a.lif")
        with open(source, "rb") as fh:
            whole = fh.read()
        lif.write_lif(os.path.join(self.src, "b.lif"), [lif.sequential("scan", luts=("Red", "Green", "Blue")), *[
            lif.image(k, ("Blue", "Green"), OPEN) for k in ("twelve", "sum", "colours", "one")]])
        with open(os.path.join(self.src, "b.lif"), "rb") as fh:
            another = fh.read()                                         # a whole file with images of the same names
        os.remove(os.path.join(self.src, "b.lif"))
        for state in (whole[:200] + b"\xff\xdc" * 50 + whole[300:], another):
            self.put(source, state)
            logs = self.run_steps("render", "analyse")
            self.assertEqual(len([x for x in logs if x.startswith("WARNING: the source file of 5 image(s) is not the file")]), 1, logs)
            self.assertEqual(self.files("__analysis.json"), {})
            self.assertEqual({r["status"] for r in map(lambda k: self.json_of(k, ".conversion.json"), ("scan", "one"))}, {"ok"})
            self.put(source, whole)
            logs = self.run_steps("render", "analyse")
            self.assertFalse([x for x in logs if x.startswith("WARNING: the source file")], logs)
            self.assertEqual(set(self.statuses().values()), {"ok"})

    def test_without_the_source_the_tables_stay(self):
        """The laser lines are read from the source: without a whole one `analyse` cannot make them again, and says so."""
        self.run_steps("catalog", "convert", "render", "analyse", "report")
        self.edit("scan", "__analysis.json", lambda j: j["inputs"].pop(an.STATED_BITS))
        self.assertEqual(self.statuses()["scan"], an.STATUS_OF_AN_EARLIER_READING)
        source = os.path.join(self.src, "a.lif")
        with open(source, "rb") as fh:
            whole = fh.read()
        os.remove(source)
        for state in (None, b"", whole[:5000], whole[:-100]):
            if state is not None:
                self.put(source, state)
            self.assertEqual(self.statuses()["scan"], "ok")
            table = self.table("scan", "spectral_windows").to_csv()
            for step, more in ((("analyse",), {}), (("analyse",), dict(combine=True))):
                logs = self.run_steps(*step, **more)
                said = [x for x in logs if x.startswith(("WARNING analyse: 1 series keep a saturation value, laser lines or lifetimes",
                                                         "WARNING combine: the figures of 1 item(s) show a saturation value"))]
                self.assertEqual(len(said), 1, logs)
            self.assertEqual(self.table("scan", "spectral_windows").to_csv(), table)
        self.put(source, whole)
        with mock.patch.object(V, "_open_lif", side_effect=PermissionError(13, "open in another program")):
            self.assertEqual(self.statuses()["scan"], "ok")
        self.assertEqual(self.statuses()["scan"], an.STATUS_OF_AN_EARLIER_READING)             # a moment later
        logs = self.run_steps("analyse")
        self.assertEqual(len([x for x in logs if "analysed again" in x]), 1, logs)
        self.assertFalse([x for x in logs if "WARNING analyse" in x])
        # lifetimes from a PTU export that is gone: they stay, and where they cannot, a line says so
        fits = self.files("__intensity_stats.csv")["scan"].replace("intensity_stats", "flim_fits")
        self.put(fits, b"decay_source,tau1_ns\nraw per-pixel histograms (PTU export scan.ptu),1.0\n")
        self.put(fits.replace("fits.csv", "summary.json"), b'{"image_path": "scan"}')
        logs = self.run_steps("analyse")
        self.assertEqual(len([x for x in logs if "the package ptufile reads it" in x and "keep a saturation value" in x]), 1, logs)
        self.assertTrue(os.path.exists(fits))
        logs = self.run_steps("analyse", force=True)
        self.assertEqual(len([x for x in logs if "lifetimes were fitted from a PTU export, and now none could be found" in x]), 1, logs)
        self.assertFalse(os.path.exists(fits))


if __name__ == "__main__":
    unittest.main()
