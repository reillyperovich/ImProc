# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""cellSens .vsi: values of a channel stay with that channel, and a small colour image is an image (known issues 707 and 708).

What is tested, on small .vsi and .ets files that are made here
    without Java: the names, wavelengths and exposure times by the number of the channel, in any order of the file; a list that does not show which channel is which;
    which pictures of a .vsi have pixels of their own; an image of an earlier version whose channels were exchanged is made again;
    with Bio-Formats: what it gives for these files, and that the OME metadata, the channel table of the catalogue and the actions of the series are right after it.

    python -m unittest discover -s tests/lmproc -p test_vsi_channels.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lmproc import catalog as cat, channels as ch, convert as cv, vsi_channels as vc, vsi_pixel_size as vp  # noqa: E402
from test_second_decoder_vsi import ets, vsi as with_pages  # noqa: E402
from test_vsi_pixel_size import MICRON, VOLUME, text  # noqa: E402

try:
    from lmproc.bf import Source, find_bioformats_jar, start_jvm
    JAR = find_bioformats_jar()
except Exception:                                                # no Bio-Formats here: the other tests run
    JAR = None
DAPI, GFP, MCHERRY = ("DAPI", 455.0, 50000), ("GFP", 509.0, 20000), ("mCherry", 610.0, 10000)


def volume(*fields) -> bytes:
    """A volume of fields (tag, type, data[, number]). As in test_vsi_pixel_size, with the length of a volume of type 0: Bio-Formats skips one that states none."""
    out = b""
    for i, (tag, kind, data, *number) in enumerate(fields):
        head = 16 + 4 * len(number)
        length = 24 + len(out) + head + len(data)
        length += -length % 4
        stated = 0 if kind & VOLUME and kind & 0xFFFFFF else len(data)
        body = struct.pack("<IiIi", kind | (1 << 27 if number else 0), tag, length if i < len(fields) - 1 else 0, stated) + b"".join(struct.pack("<i", n) for n in number) + data
        out += body.ljust(length - 24 - len(out), b"\0")
    return struct.pack("<hhiqii", 24, 21321, 1, 24, len(fields), 0) + out


def value(unit, number):
    return VOLUME | 2, volume((268435456, 13, text(unit)), (268435458, 10, struct.pack("<d", number)))


def vsi(images, pages) -> bytes:
    """The .vsi of these images with its TIFF pages."""
    with mock.patch("test_second_decoder_vsi.volume", volume):
        return with_pages(images, pages)


def channel(c, name=None, wavelength=None, exposure=None, kind=True):
    """Entry c of the axis of channels, as in a public file."""
    fields = [(2023, 5, struct.pack("<i", 4))] if kind else []
    if exposure is not None:
        fields.append((2043, VOLUME, volume((1, VOLUME, volume((120114, VOLUME, volume((100002, 5, struct.pack("<i", exposure)))))))))
    if wavelength is not None:
        fields.append((2417, *value("10^-9m^1", wavelength)))
    if name is not None:
        fields.append((2419, 8192, text(name)))
    return 2008, VOLUME | 1, volume(*fields), c


def image(stack, width, height, entries=(), pixels=True, page=None, copy=None):
    box = [(2018, VOLUME | 1, volume((2053, 259, struct.pack("<4i", 0, 0, width, height)), (20005, 12, b"\1")))] if pixels else []
    box += [(2016, 10, bytes(40), page)] if page is not None else []
    box += [(2019, 10, b"", copy)] if copy is not None else []
    said = (2005, VOLUME | 1, volume((2019, 260, struct.pack("<2d", 0.5, 0.5)), (2020, 13, text(MICRON)), (2030, 8192, text(f"image {stack}"))))
    return 2001, VOLUME, volume((2002, VOLUME, volume(*box), 0), said, *([(2007, VOLUME, volume(*entries), 0)] if entries else [])), stack


class Made(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.r = tmp.name, np.random.default_rng(5)

    def put(self, images, stacks, pages=(), name="s.vsi"):
        """The .vsi with these images and the pixel files {stack: planes}."""
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(vsi(images, pages))
        for n, planes in stacks.items():
            d = os.path.join(self.folder, f"_{name[:-4]}_", f"stack{n}")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "frame_t.ets"), "wb") as f:
                f.write(ets(planes))
        return path

    def three(self, *entries, name="s.vsi"):
        """An image of three channels; the grey values of channel c are 1000 (c + 1)."""
        return self.put([image(1, 32, 24, entries)], {1: {(c,): np.full((24, 32), 1000 * (c + 1), "uint16") for c in range(3)}},
                        [self.r.integers(0, 255, (18, 30, 3), "uint8")], name)

    def colour(self, w, h):
        return self.r.integers(0, 255, (h, w, 3), "uint8")


class WithoutJava(Made):

    def test_the_number_of_the_channel_counts_and_not_its_place(self):
        entries = [channel(2, *MCHERRY, kind=False), channel(0, "", *DAPI[1:]), channel(1, *GFP, kind=False)]
        self.assertEqual(vc.channels_of(self.three(*entries)), {1: {
            2: dict(name="mCherry", emission_nm=610.0, exposure_s=0.01), 0: dict(name=None, emission_nm=455.0, exposure_s=0.05),
            1: dict(name="GFP", emission_nm=509.0, exposure_s=0.02)}})

    def test_a_list_that_does_not_show_which_channel_is_which(self):
        self.assertEqual(vc.channels_of(self.three(channel(0, "a"), channel(1, "b"), channel(1, "c"))), {})          # one number twice
        self.assertEqual(vc.channels_of(self.three(channel(0, "a", kind=False), channel(1, "b", kind=False))), {})   # an axis that is not named
        path = self.three(channel(0, "a"), channel(1, "b"))
        with open(path, "r+b") as f:
            f.truncate(120)
        self.assertEqual(vc.channels_of(path), {})
        for data in (b"", b"II*\0", b"MM\0*" + bytes(200)):
            with open(path, "wb") as f:
                f.write(data)
            self.assertEqual(vc.channels_of(path), {})
        self.assertEqual(vc.channels_of(os.path.join(self.folder, "none.vsi")), {})

    def test_which_pictures_have_pixels_of_their_own(self):
        def own(path, *shapes):
            files = [os.path.join(self.folder, "_s_", f"stack{n}", f) for n, fs in vp.stack_files(path) for f in fs]
            src = types.SimpleNamespace(reader=types.SimpleNamespace(getUsedFiles=lambda no_pixels: [*files, path]))
            return vp.with_own_pixels(path, src, [dict(series=i, size_x=w, size_y=h, size_c=3, is_rgb=True) for i, (w, h) in enumerate(shapes)])
        small, macro = self.colour(40, 30), self.colour(18, 10)
        self.assertEqual(own(self.put([image(1, 40, 30)], {}, [macro]), (18, 10)), set())                                  # its folder is missing
        self.assertEqual(own(self.put([image(1, 40, 30, pixels=False, copy=1)], {}, [macro, small]), (40, 30), (18, 10)), set())   # a small copy
        self.assertEqual(own(self.put([image(1, 40, 30, pixels=False, page=1)], {}, [macro, small]), (40, 30), (18, 10)), {0})     # the image itself
        self.assertEqual(own(self.put([image(1, 40, 30), image(2, 40, 30)], {1: {(): small}, 2: {(): small}}, [macro]), (40, 30), (40, 30), (18, 10)), {0, 1})
        self.assertEqual(own(os.path.join(self.folder, "s.vsi"), (18, 10)), set())      # damaged pixel files: Bio-Formats gives the preview as the first series

    def test_an_image_of_an_earlier_version_is_made_again(self):
        row = dict(enrich=json.dumps({"channels_put_right": ["Channel[0].Name(corrected)"]}))
        self.assertTrue(cv.vsi_channels_were_exchanged({}, row))
        self.assertTrue(cv.vsi_channels_were_exchanged({"enriched": {"Image.Name": "a"}}, row))
        self.assertFalse(cv.vsi_channels_were_exchanged({"enriched": {"Channel[0].Name(corrected)": "GFP -> none"}}, row))
        for other in ({}, {"enrich": float("nan")}, {"enrich": "{}"}):
            self.assertFalse(cv.vsi_channels_were_exchanged({}, other))

    def test_names_by_number_are_taken_before_the_list_of_bio_formats(self):
        info = dict(is_rgb=False, size_c=3, ome_channel_names=[None, "GFP", "mCherry"])
        listed = {"Channel name #1": "GFP", "Channel name #2": "mCherry", "Channel name #3": "of another image"}
        self.assertEqual([(c["name"], c["role"], c["colour"]) for c in ch.classify_vsi(info, listed, by_number=True)],
                         [(None, "UNKNOWN", None), ("GFP", "FL", "green"), ("mCherry", "FL", "red")])
        self.assertEqual([c["name"] for c in ch.classify_vsi(info, listed)], ["GFP", "mCherry", "of another image"])


@unittest.skipUnless(JAR, "Bio-Formats is not installed")
class WithBioFormats(Made):

    @classmethod
    def setUpClass(cls):
        start_jvm()

    def probe(self, path):
        import pandas as pd
        row = pd.Series(dict(path=path, name=os.path.basename(path), ext=".vsi"))
        return cat.probe_file(row, {"lasx_derived": {"enabled": False}, "cs_projection": {"enabled": False}, "deconvolved_suffixes": []})

    def seen(self, path):
        """(names, wavelengths, exposure times by channel, grey value by channel) after the corrections."""
        from ome.units import UNITS
        with Source(path) as src:
            m, n = src.meta, 3
            wave = [m.getChannelEmissionWavelength(0, c) for c in range(n)]
            times = [m.getPlaneExposureTime(0, p) for p in range(n)]
            self.assertEqual([int(m.getPlaneTheC(0, p).getValue().intValue()) for p in range(n)], [0, 1, 2])
            return (src.series_info(0)["ome_channel_names"], [None if w is None else float(w.value(UNITS.NANOMETER).doubleValue()) for w in wave],
                    [None if t is None else round(float(t.value(UNITS.SECOND).doubleValue()), 9) for t in times], src.vsi_channels)

    def test_channels_that_the_file_lists_in_order_stay_as_they_are(self):
        names, waves, times, found = self.seen(self.three(channel(0, *DAPI), channel(1, *GFP, kind=False), channel(2, *MCHERRY, kind=False)))
        self.assertEqual((names, waves, times), (["DAPI", "GFP", "mCherry"], [455.0, 509.0, 610.0], [0.05, 0.02, 0.01]))
        self.assertEqual(found, {0: dict(changes={}, undecided="", emission=True)})

    def test_a_channel_without_a_name_moves_no_other(self):
        for c in range(3):
            three = [list(x) for x in (DAPI, GFP, MCHERRY)]
            three[c][0] = ""
            path = self.three(*(channel(k, *x, kind=not k) for k, x in enumerate(three)), name=f"n{c}.vsi")
            names, waves, times, _ = self.seen(path)
            self.assertEqual([n or "" for n in names], [x[0] for x in three], c)
            self.assertEqual((waves, times), ([455.0, 509.0, 610.0], [0.05, 0.02, 0.01]))
            rows, facts = self.probe(path)
            self.assertEqual([x["name"] or "" for x in json.loads(rows[0]["channels"])], [x[0] for x in three])
            self.assertEqual(bool(json.loads(rows[0]["enrich"]).get("channels_put_right")), c < 2)      # Bio-Formats is right when the last one has no name
            self.assertFalse(facts.get("reason"))

    def test_channels_in_another_order(self):
        path = self.three(channel(2, *MCHERRY), channel(1, *GFP, kind=False), channel(0, *DAPI))
        names, waves, times, found = self.seen(path)
        self.assertEqual((names, waves, times), (["DAPI", "GFP", "mCherry"], [455.0, 509.0, 610.0], [0.05, 0.02, 0.01]))
        self.assertEqual(found[0]["changes"]["Channel[0].Name(corrected)"], "mCherry -> DAPI")
        rows, _ = self.probe(path)
        self.assertEqual([(x["name"], x["colour"]) for x in json.loads(rows[0]["channels"])], [("DAPI", "blue"), ("GFP", "green"), ("mCherry", "red")])

    def test_a_channel_without_a_wavelength_or_a_time(self):
        """Transmitted light has no wavelength: cellSens writes none for it."""
        names, waves, times, _ = self.seen(self.three(channel(0, "DIC"), channel(1, *GFP, kind=False), channel(2, *MCHERRY, kind=False)))
        self.assertEqual((names, waves, times), (["DIC", "GFP", "mCherry"], [None, 509.0, 610.0], [None, 0.02, 0.01]))

    def test_names_that_cannot_be_given_to_a_channel_are_left_out_and_named(self):
        path = self.three(channel(0, "GFP"), channel(1, ""), channel(1, "mCherry"))                  # one number twice: undecided
        names, _, _, found = self.seen(path)
        self.assertEqual(names, [None] * 3)
        self.assertIn("gives 2 name(s) for 3 channels", found[0]["undecided"])
        rows, facts = self.probe(path)
        self.assertEqual([(x["name"], x["role"]) for x in json.loads(rows[0]["channels"])], [(None, "UNKNOWN")] * 3)
        self.assertIn("no channel gets a name", facts["reason"])

    def test_small_colour_images_are_converted(self):
        macro = self.colour(30, 18)
        path = self.put([image(1, 96, 60)], {1: {(): self.colour(96, 60)}}, [macro], "one.vsi")
        rows, facts = self.probe(path)
        self.assertEqual([(r["size_x"], r["action"]) for r in rows], [(96, "convert"), (30, "skip:thumbnail")])
        self.assertFalse(facts["only_thumbnails"])
        path = self.put([image(1, 1400, 40), image(2, 100, 90)], {1: {(): self.colour(1400, 40)}, 2: {(): self.colour(100, 90)}}, [macro], "scan.vsi")
        rows, _ = self.probe(path)
        self.assertEqual([(r["size_x"], r["action"]) for r in rows], [(1400, "convert"), (100, "convert"), (30, "skip:thumbnail")])

    def test_a_vsi_without_its_folder_is_still_a_header(self):
        rows, facts = self.probe(self.put([image(1, 96, 60)], {}, [self.colour(30, 18)]))
        self.assertEqual([r["action"] for r in rows], ["skip:header_only"])
        self.assertTrue(facts["only_thumbnails"])


if __name__ == "__main__":
    unittest.main()
