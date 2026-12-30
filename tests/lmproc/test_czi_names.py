"""lmproc/czi_names.py: .czi files that Bio-Formats confuses because of their names.

Run:     python -m unittest tests.lmproc.test_czi_names          (from the root of the repository)
Needs:   numpy; the last test also Bio-Formats (the lmproc environment), else it is skipped
The files are written here byte by byte (tiles of 24 x 20 pixels, uint16). Credit: Reilly Perovich,
https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import itertools
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from lmproc import complete                                             # noqa: E402
from lmproc.catalog import why_not_opened                               # noqa: E402
from lmproc.convert import czi_of_other_files                           # noqa: E402
from lmproc.czi_names import ONE_COPY, WHAT_TO_DO, _look, entries, missing_parts, other_recording, parts_not_read, read_heads      # noqa: E402
from lmproc.czi_tiles import numbered_otherwise                         # noqa: E402


def part_not_read(path, used) -> str:
    return next((os.path.basename(p) for p in parts_not_read(path, used)), "")


def segment(name: str, body: bytes) -> bytes:
    room = -(-len(body) // 32) * 32
    return name.encode().ljust(16, b"\0") + struct.pack("<qq", room, len(body)) + body.ljust(room, b"\0")


def write_czi(path, tiles, info="", part=0, recording=b"\1", before="", notes=(), xml="", front=0, elsewhere=()):
    """tiles: [(array of uint16, or (Y, X, 3) of uint8 for blue, green and red, {axis: start or (start, size)}, 2 for a smaller copy)]; info: XML in <Information>; before: XML ahead of it;
    part, recording: see read_heads; notes: the metadata (XML) of each tile; xml: all the
    metadata of the file, in place of info and before; front: the list of the blocks and the metadata stand before the blocks, as in some files of ZEN (Zenodo 17252016). The stored size of a tile is that of its array; its attribute `way`, if any, is the number of the way in
    which the pixels are stored (compression). elsewhere: tiles that the directory lists as blocks of part 1 and that are not in this file."""
    out, entries = bytearray(32 + 512 + front), []
    for k, ((a, at, *smaller), note) in enumerate(itertools.zip_longest([*tiles, *elsewhere], notes, fillvalue="")):
        here = k < len(tiles)
        axes = {"X": (0, a.shape[1]), "Y": (0, a.shape[0])}
        stored = {k: n for k, (_, n) in axes.items()}
        axes.update({k: v if isinstance(v, tuple) else (v, stored.get(k, 1)) for k, v in at.items()})
        entry = b"DV" + struct.pack("<iqii", 1 if a.ndim == 2 else 3, len(out), part if here else 1, getattr(a, "way", 0)) + bytes([*(smaller or [0]), 0, 0, 0, 0, 0]) + struct.pack("<i", len(axes))
        entry += b"".join(k.encode().ljust(4, b"\0") + struct.pack("<iifi", *v, 0.0, stored.get(k, v[1])) for k, v in axes.items())
        data = a.astype("<u2" if a.ndim == 2 else "u1").tobytes()
        out += segment("ZISRAWSUBBLOCK", (struct.pack("<iiq", len(note), 0, len(data)) + entry).ljust(256, b"\0") + note.encode() + data) if here else b""
        entries.append(entry)
    blocks = segment("ZISRAWDIRECTORY", struct.pack("<i", len(entries)).ljust(128, b"\0") + b"".join(entries))
    text = (xml or f"<ImageDocument><Metadata>{before}<Information>{info}</Information></Metadata></ImageDocument>").encode()
    lists = blocks + segment("ZISRAWMETADATA", struct.pack("<ii", len(text), 0).ljust(256, b"\0") + text)
    if front not in (0, len(lists)):
        return write_czi(path, tiles, info, part, recording, before, notes, xml, len(lists), elsewhere)     # now it is known where the blocks begin
    directory = 32 + 512 if front else len(out)
    metadata = directory + len(blocks)
    out[directory: directory + front] = lists
    head = struct.pack("<iiii", 1, 0, 0, 0) + (recording * 16)[:16] + b"\2" * 16 + struct.pack("<iqqiq", part, directory, metadata, 0, 0)
    out[: 32 + 512] = segment("ZISRAWFILE", head.ljust(512, b"\0"))
    with open(path, "wb") as fh:
        fh.write(out)


def picture(seed, shape=(24, 20)):
    return np.random.default_rng(seed).integers(1, 60000, shape).astype("uint16")


class Names(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.clock = itertools.count(1_700_000_000)

    def dated(self, path):
        """Every file that a test writes has a time of its own: what was found of a file is kept by its size and time."""
        t = next(self.clock)
        os.utime(path, (t, t))
        return path

    def put(self, name, *args, **kw):
        write_czi(os.path.join(self.tmp, name), *args, **kw)
        return self.dated(os.path.join(self.tmp, name))

    def copy(self, path, name):
        return self.dated(shutil.copy(path, os.path.join(self.tmp, name)))

    def test_a_file_that_is_read_alone(self):
        p = self.put("Exp.czi", [(picture(1), {})])
        for used in ([p], [], [os.path.join(self.tmp, ".", "Exp.czi")], [p, os.path.join(self.tmp, "Exp(1).tif")]):
            self.assertEqual(other_recording(p, used), "")

    def test_another_file_instead_of_the_one_that_was_asked_for(self):
        exp, control = self.put("Exp.czi", [(picture(1), {})]), self.put("Exp (control).czi", [(picture(2), {})])
        self.assertEqual(other_recording(control, [exp]), f"because of its name, Bio-Formats reads Exp.czi instead of this file. {WHAT_TO_DO}")
        self.assertEqual(other_recording(exp, [exp]), "")
        self.copy(exp, "Exp (control).czi")                       # an exact copy: the image is right
        self.assertEqual(other_recording(control, [exp]), "")

    def test_a_drive_that_gives_every_file_the_same_number(self):
        exp, control, real = self.put("Exp.czi", [(picture(1), {})]), self.put("Exp (control).czi", [(picture(2), {})]), os.stat

        def stat(*args, **kw):
            got = real(*args, **kw)
            return os.stat_result((got.st_mode, 0, 0, *got[3:]), {"st_mtime_ns": got.st_mtime_ns})
        with mock.patch("os.stat", stat):
            self.assertTrue(os.path.samefile(exp, control))
            self.assertIn("reads Exp.czi instead of this file", other_recording(control, [exp]))

    def test_different_recordings_that_are_read_as_one(self):
        a = [(picture(1), {})]
        for text, b, more in (("the same place", [(picture(2), {})], {}), ("a smaller frame", [(picture(2, (12, 10)), {})], {}),
                              ("moved a little", [(picture(2), {"X": 3, "Y": -2})], {}), ("a scene number", [(picture(2), {"S": 0})], {}),
                              ("a block of several planes", [(picture(2, (72, 20)).reshape(72, 20)[:24], {"Z": (0, 3)})], {}),
                              ("the same number at another place", [(picture(2), {"X": 900})], {}),
                              ("another number at the same place", [(picture(2), {"X": 9, "M": 1})], {}),
                              ("another size, after an empty image", [(picture(2), {"X": 900, "M": 1})],
                               {"info": "<Image><SizeX>30</SizeX></Image>", "before": "<Setup><Image></Image></Setup>"}),
                              ("another time", [(picture(2), {"X": 900, "M": 1})], {"info": "<Document><CreationDate>2</CreationDate></Document>"}),
                              ("another size", [(picture(2), {"X": 900, "M": 1})], {"info": "<Image><SizeX>30</SizeX></Image>"})):
            with self.subTest(text):
                one = self.put("Exp.czi", a, info="<Image><SizeX>20</SizeX></Image><Document><CreationDate>1</CreationDate></Document>",
                               before="<Setup><Image></Image></Setup>")
                two = self.put("Exp (1).czi", b, **more)
                for path, other in ((one, two), (two, one)):
                    why = other_recording(path, [two, one])
                    self.assertIn(f"reads this file and {os.path.basename(other)} as one image, but they are different recordings", why)

    def test_the_parts_of_one_recording(self):
        info = "<Image><SizeX>38</SizeX><SizeM>4</SizeM></Image><Document><CreationDate>1</CreationDate></Document>"
        for text, places, more in (("four tiles that overlap", [{"X": 18 * (k % 2), "Y": 22 * (k // 2), "M": k} for k in range(4)], {"info": info}),
                                   ("time points", [{"T": k} for k in range(4)], {"info": info}), ("scenes, no metadata", [{"S": k} for k in range(4)], {})):
            with self.subTest(text):
                files = [self.put(n, [(picture(k), places[k])], **more) for k, n in enumerate(("Exp.czi", "Exp(1).czi", "Exp(2).czi", "Exp(3).czi"))]
                for p in files:
                    self.assertEqual(other_recording(p, files), "")
        numbered = [self.put(f"Exp({k}).czi", [(picture(k), {"X": 100 * k, "M": k})], part=k, info=f"<Image><SizeX>{k}</SizeX></Image>") for k in range(2)]
        self.assertEqual(other_recording(numbered[0], numbered), "")      # one identifier and numbers of their own
        own = [self.put(f"Exp({k}).czi", [(picture(k), {"X": 18 * k, "M": k})], info=info.replace("SizeM>4", f"SizeM>{k}")) for k in range(2)]
        self.assertEqual(other_recording(own[0], own), "")                # one time; each states its own number of tiles
        tiles = [(picture(k), {"X": 18 * k, "M": k}) for k in range(4)]                            # the first file lists the tiles of both
        both = [self.put("Slide.czi", tiles[:2], info=info, elsewhere=tiles[2:]), self.put("Slide (1).czi", tiles[2:], info=info, part=1)]
        self.assertEqual([other_recording(p, both) for p in both], ["", ""])
        copies = [self.put("Copy.czi", [(picture(1), {})])]
        copies.append(self.copy(copies[0], "Copy (1).czi"))
        self.assertEqual([other_recording(p, copies) for p in copies], ["", ""])

    def test_a_channel_that_lies_beside_the_others(self):
        """Bio-Formats draws each plane of a mosaic from its own first corner."""
        def mosaic(*corners, axis="C", tiles=2):
            return [(picture(9 * k + m), {axis: k, "M": m, "X": x + 20 * m, "Y": y}, 0) for k, (x, y) in enumerate(corners) for m in range(tiles)]
        p = self.put("a.czi", mosaic((0, 0), (0, 0), (3, 0)))
        self.assertIn("in the images, against the others, channel 3 lies 3 pixels too far to the left (counted from 1).", complete.check(p)["warning"])
        p = self.put("a.czi", mosaic((5, 1), (5, 0), (4, 2), axis="T"))
        self.assertIn("time point 1 lies 1 pixel too far to the left and 1 pixel too high, time point 2 lies 1 pixel too far to the left, time point 3 lies 2 pixels "
                      "too high (counted", complete.check(p)["warning"])
        planes = [(a, {**at, "C": at["T"] // 2, "T": at["T"] % 2}, 0) for a, at, _ in mosaic((0, 0), (1, 0), (2, 0), (0, 0), axis="T")]
        self.assertIn("2 of 4 planes lie up to 2 pixels too far", complete.check(self.put("a.czi", planes))["warning"])
        for tiles in mosaic((7, 7), (7, 7)), mosaic((0, 0), (3, 0), tiles=1), mosaic((0, 0), (300, 0), axis="S"):          # single pictures are drawn whole
            self.assertEqual(complete.check(self.put("a.czi", tiles))["warning"], "")

    def test_the_first_file_names_the_blocks_of_all_parts(self):
        """Its list can name the blocks of the other files, with the number of their part, and these name them again."""
        files = [self.put(n, [(picture(k), {"X": 20 * k, "M": k, "Z": z}) for z in (0, 1)], part=k) for k, n in enumerate(("Exp.czi", "Exp (1).czi", "Exp (2).czi"))]
        lists = []
        for path in files:
            with open(path, "rb") as f:
                data = f.read()
            at, = struct.unpack_from("<q", data, 32 + 52)
            count, = struct.unpack_from("<i", data, at + 32)
            lists.append((data, at, count, data[at + 160:at + 160 + count * (32 + 20 * struct.unpack_from("<i", data, at + 160 + 28)[0])]))
        data = bytearray(lists[0][0])
        struct.pack_into("<q", data, 32 + 52, len(data))                       # a new list at the end
        data += segment("ZISRAWDIRECTORY", struct.pack("<i", 6).ljust(128, b"\0") + b"".join(x[3] for x in lists))
        with open(files[0], "wb") as f:
            f.write(data)
        self.dated(files[0])
        head = read_heads(files[0])
        self.assertEqual((head["blocks"], head["others"], len(head["tiles"])), (2, {1, 2}, 2))
        self.assertEqual(sorted(map(len, head["tiles"].values())), [1, 1])
        self.assertEqual(other_recording(files[0], files), "")

    def test_a_recording_that_was_stopped_within_a_stack(self):
        """8 of 1,882 public .czi files are so (Zenodo records 6830734 and 14969478): Bio-Formats gives black planes for those that were never recorded."""
        def blocks(*left_out, scenes=1):
            return [(picture(i), {**dict(zip("STZC", at)), "X": 100 * at[0]}) for i, at in enumerate(itertools.product(range(scenes), range(3), range(2), range(2)))
                    if at not in left_out]
        warning = lambda *a, **k: complete.check(self.put("a.czi", blocks(*a, **k)))["warning"]
        self.assertEqual([warning(), warning(scenes=2)], ["", ""])
        self.assertIn("the file holds 11 of the 12 planes that its channels, Z positions and time points make: Bio-Formats gives black planes for "
                      "the other 1.", warning((0, 2, 1, 1)))
        self.assertIn("the file holds 21 of the 24 planes", warning((1, 2, 0, 1), (1, 2, 1, 0), (1, 2, 1, 1), scenes=2))
        one_layer_only = [(0, t, 1, 1) for t in range(3)]                                 # the second channel at the first Z only
        self.assertIn("the file holds 9 of the 12 planes", warning(*one_layer_only))
        self.assertEqual(complete.check(self.put("b.czi", blocks((0, 2, 1, 1))))["outcome"], "complete")                       # converted, with a WARNING

    def test_a_part_of_one_recording_that_is_missing(self):
        """ZEN writes "Exp.czi" (part 0), "Exp (1).czi" (part 1) ...; Bio-Formats says nothing when it does not find one of them."""
        info = "<Image><SizeC>4</SizeC><SizeT>1</SizeT></Image>"
        def put(name, k, **more):
            return self.put(name, [(picture(10 * k + c), {"C": 2 * k + c}) for c in (0, 1)], **{"part": k, "info": info, **more})
        def found(path):
            r = complete.check(path)
            return r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]
        first, second = put("Exp.czi", 0), put("Exp (1).czi", 1)
        self.assertEqual([found(p) for p in (first, second)], [("complete", "")] * 2)
        os.remove(first)
        for other in (None, {"recording": b"\3"}, {"part": 5}):                          # none, or one that is not the first of this recording
            if other:
                put("Exp.czi", 0, **other)
            outcome, why = found(second)
            self.assertEqual(outcome, "incomplete", other)
            self.assertIn(f"it is part 1 of a recording that was divided into several files, and the first of them, {'part 0' if other else 'Exp.czi'}, is not beside it", why)
        third = put("Exp (2).czi", 2)
        self.assertIn("it is part 2 of a recording", found(third)[1])                     # the file that is asked about, not the first one that is there
        os.remove(third)
        first = put("Exp.czi", 0)
        for there in (True, False):                                                       # under a name that Bio-Formats does not look for; not there
            os.rename(second, os.path.join(self.tmp, "Exp_1.czi")) if there else os.remove(os.path.join(self.tmp, "Exp_1.czi"))
            outcome, why = found(first)                                                   # a recording that was stopped looks the same: no refusal
            self.assertEqual(outcome, "complete")
            self.assertIn("the file holds 2 of the 4 channels that its metadata state", why)
        both = [(picture(c), {"C": c}) for c in range(4)]
        whole = self.put("Exp.czi", both, info=info)
        self.assertEqual(found(whole), ("complete", ""))
        with open(whole, "r+b") as fh:                                                    # the list of blocks gives one to another part
            data = fh.read()
            at = data.index(b"DV", data.index(b"ZISRAWDIRECTORY"))
            fh.seek(at + 14)
            fh.write(struct.pack("<i", 1))
        outcome, why = found(whole)
        self.assertEqual(outcome, "incomplete")
        self.assertIn("the recording was divided into several files, and 1 of them is not there: Exp (1).czi", why)

    def test_tiles_of_one_recording_that_are_missing(self):
        """The files of Zenodo record 19047136 hold one tile each, all name themselves part 0 and each has an identifier of its own. Without one of
        them Bio-Formats draws a black quarter, or one tile alone, and says nothing. A tile that was exported by itself keeps its number (8411792)."""
        info = "<Image><SizeX>38</SizeX><SizeY>42</SizeY><SizeM>4</SizeM></Image><Document><CreationDate>1</CreationDate></Document>"
        def found(path):
            r = complete.check(path)
            return r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]
        def put(there, info=info):
            for n in os.listdir(self.tmp):
                os.remove(os.path.join(self.tmp, n))
            return [self.put("Exp.czi" if k == 0 else f"Exp({k}).czi", [(picture(k), {"X": 18 * (k % 2), "Y": 22 * (k // 2), "M": k})],
                             recording=bytes([k + 1]), info=info) for k in there]
        self.assertEqual([found(p) for p in put(range(4))], [("complete", "")] * 4)
        for there, gone in ((0, 2, 3), 2), ((0, 1, 3), 3), ((1, 2, 3), 1), ((0, 3), 2):
            for p in put(there):
                outcome, why = found(p)
                self.assertEqual(outcome, "incomplete", there)
                self.assertIn(f"the {len(there)} that are there hold {len(there)} of the 4 tiles that their metadata state, and tile {gone} (counted from 1) is "
                              "in none of them", why)
        for there in (0, 1, 2), (0,), (2,):                                               # stopped, or exported by itself, looks the same: no refusal
            for p in put(there):
                outcome, why = found(p)
                self.assertEqual(outcome, "complete", there)
                self.assertIn(f"the file holds {len(there)} of the 4 tiles that its metadata state", why)
        for k in range(4):                                                                # a copy that stopped: the end of one file, the last too, is zeros
            files = put(range(4))
            with open(files[k], "r+b") as fh:
                data = fh.read()
                at = data.index(b"ZISRAWDIRECTORY")
                fh.seek(at)
                fh.write(bytes(len(data) - at))
            self.assertEqual(found(files[k])[0], "incomplete")
            for p in files:
                self.assertIn(f"one of them is damaged or could not be read ({os.path.basename(files[k])}: ", other_recording(p, files))
        put((), info)
        merged = self.put("merged.czi", [(picture(k), {"X": 30 * k, "M": k}) for k in (0, 1, 5, 7)], info="<Image><SizeM>2</SizeM></Image>")
        self.assertEqual(found(merged), ("complete", ""))                                 # more tiles than stated, numbered with gaps (10724935)

    def test_a_part_that_was_cut_short_behind_its_list(self):
        """The list of the blocks can stand before the pixels. Then every file of the recording can be opened when one of them was cut short, or has zeros at its
        end, and Bio-Formats fills what is not there with zeros, in the image of the first file."""
        def found(path):
            r = complete.check(path)
            return r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]
        when, count = "<Document><CreationDate>1</CreationDate></Document>", "<Image><SizeM>{}</SizeM></Image>".format
        for info, numbers in ((count(4) + when, True), (count(1) + when, True), (count(1), True), ("", False)):     # what the heads say of the other files
            for k in range(4):
                files = [self.put("Exp.czi" if i == 0 else f"Exp ({i}).czi", [(picture(i, (90, 90)), {"X": 80 * i, "M": i})], info=info,
                                  part=i if numbers else 0, recording=b"\1" if numbers else bytes([i + 1]), front=1) for i in range(4)]
                self.assertEqual([found(p) for p in files], [("complete", "")] * 4)
                self.assertEqual({other_recording(p, files) for p in files}, {""})
                cut, name = files[k], os.path.basename(files[k])
                size = os.path.getsize(cut)
                os.truncate(cut, size - 9000)
                self.dated(cut)
                self.assertEqual({other_recording(p, files) for p in files}, {""})        # nothing in the lists says it
                for p in files:
                    outcome, why = found(p)
                    self.assertEqual(outcome, "incomplete", (info, name))
                    self.assertRegex(why, f"a subblock with pixel data ends at byte [0-9,]+, the file has {size - 9000:,} bytes$")
                    self.assertEqual(f"{name}, another file of the same recording, is incomplete: " in why, p != cut)
                os.truncate(cut, size)
                self.dated(cut)
                for p in files:
                    outcome, why = found(p)
                    self.assertEqual(outcome, "ends in zeros")
                    self.assertIn("the last 9,0", why)
                    self.assertEqual(f"{name}, another file of the same recording: " in why, p != cut)
        for p in files:
            os.remove(p)
        info = "<Document><CreationDate>{}</CreationDate></Document>".format
        exp, other = (self.put(n, [(picture(1, (90, 90)), {})], info=info(n), recording=n.encode(), front=1) for n in ("Exp.czi", "Exp (1).czi"))
        os.truncate(other, os.path.getsize(other) - 9000)                                 # another recording: Exp.czi is whole
        self.assertEqual([found(exp)[0], found(other)[0]], ["complete", "incomplete"])

    def test_a_part_with_a_higher_number_that_was_cut_short(self):
        """Known issue 295: with neither "Exp (1).czi" nor "Exp (2).czi" in the folder, no file that states only its own tile was asked for its neighbours. The
        part that was cut short was black in the image of all, with the status ok."""
        names = ("Exp.czi", "Exp (3).czi", "Exp (4).czi"), ("Exp.czi", "Exp (01).czi", "Exp (02).czi"), ("Exp.czi", "Exp(-7).czi", "Exp(12).czi")
        for group in names:
            for info in "", "<Image><SizeM>1</SizeM></Image>":
                for old in False, True:                           # a folder that did not change for a while: its names are kept
                    files = [self.put(n, [(picture(i, (90, 90)), {"X": 80 * i, "M": i})], info=info, recording=bytes([i + 1]), front=1) for i, n in enumerate(group)]
                    if old:
                        os.utime(self.tmp, (next(self.clock),) * 2)
                    self.assertEqual([complete.check(p)["outcome"] for p in files], ["complete"] * 3, group)
                    os.truncate(files[-1], os.path.getsize(files[-1]) - 9000)
                    self.dated(files[-1])
                    for p in files:
                        got = complete.check(p)
                        self.assertEqual(got["outcome"], "incomplete", (group, info, p))
                        self.assertEqual(f"{group[-1]}, another file of the same recording, is incomplete: " in got["reason"], p != files[-1])
                    for p in files:
                        os.remove(p)

    def test_the_folder_is_listed_once(self):
        """With thousands of files on a network drive, a list for each of them would take long."""
        files = [self.put(f"img_{k}.czi", [(picture(k), {})]) for k in range(6)]
        os.utime(self.tmp, (next(self.clock),) * 2)
        with mock.patch("os.listdir", side_effect=os.listdir) as listed:
            self.assertEqual({complete.check(p)["outcome"] for p in files}, {"complete"})
        self.assertLessEqual(listed.call_count, 1)

    def test_a_part_between_those_that_are_there(self):
        """Known issue 240. The first file alone holds every tile number and every scene that the metadata state, and the files are read as one image."""
        info = "<Image><SizeC>1</SizeC><SizeS>2</SizeS><SizeM>4</SizeM></Image><Document><CreationDate>1</CreationDate></Document>"
        tiles = [(picture(4 * s + m), {"S": s, "M": m, "X": 900 * s + 18 * (m % 2), "Y": 22 * (m // 2)}) for s in (0, 1) for m in range(4)]
        def found(there, pieces, name="Exp ({}).czi", **own):
            for n in os.listdir(self.tmp):
                os.remove(os.path.join(self.tmp, n))
            paths = [self.put(name.format(k) if k else "Exp.czi", pieces[k], info=info, **{a: f(k) for a, f in own.items()}) for k in there]
            return {(r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]) for r in map(complete.check, paths)}
        three, four = [tiles[:5], tiles[5:7], tiles[7:]], [tiles[:4], tiles[4:6], tiles[6:7], tiles[7:]]
        numbered, own = {"part": lambda k: k}, {"recording": lambda k: bytes([k + 1])}
        self.assertEqual(found(range(3), three, **numbered) | found(range(4), four, **own), {("complete", "")})
        for name in "Exp ({}).czi", "Exp({}).czi":                                        # every file that is there names the one that is not
            self.assertEqual(found((0, 2), three, name, **numbered), {
                ("incomplete", f"the recording was divided into several files, and 1 of them is not there: {name.format(1)}")})
        self.assertEqual(found((0, 3), four, **numbered), {
            ("incomplete", "the recording was divided into several files, and 2 of them are not there: Exp (1).czi, Exp (2).czi")})
        self.assertEqual(found((0, 1, 3), four, **own), {
            ("incomplete", "the recording was divided into several files, and one is not there: scene 2 holds tile 4, but not tile 3 (counted from 1). "
             f"If these are tiles that were exported one by one: {WHAT_TO_DO}")})
        self.assertEqual(found((0, 1, 2), four, **own), {("complete", "")})               # not found: tiles at the end of a scene
        [(outcome, why)] = found((0,), [tiles[:4] + tiles[5:]])                           # one file alone: a recording can be cut in ZEN
        self.assertEqual(outcome, "complete")
        self.assertIn("the numbers of its tiles have a gap: scene 2 holds tile 4, but not tile 1 (counted from 1)", why)
        [(outcome, why)] = found((0,), [[(picture(1), {})]], part=lambda k: 2 ** 31 - 1)       # a damaged number is not counted up to
        self.assertEqual(outcome, "incomplete")
        self.assertEqual(found((0, 1), [tiles[:4], tiles[4:]], part=lambda k: k * (2 ** 31 - 1)), {("incomplete", "the recording was divided into several files, and "
                         f"more than 8 of them are not there: part 1, {', '.join(f'Exp ({k}).czi' for k in range(2, 9))}, ...")})

    def test_tiles_that_are_numbered_on_from_scene_to_scene(self):
        info = "<Image><SizeM>4</SizeM></Image><Document><CreationDate>1</CreationDate></Document>"
        def found(*files, numbered=True, axis="S"):
            """files: of each one its tiles as (scene, number)"""
            said = set()
            for k, its in enumerate(files):
                self.put(f"Exp ({k}).czi" if k else "Exp.czi", [(picture(m), {axis: s, "M": m, "X": 900 * s + 18 * m}) for s, m in its], info=info,
                         **{"part": k} if numbered else {"recording": bytes([k + 1])})
            for n in os.listdir(self.tmp):
                r = complete.check(os.path.join(self.tmp, n))
                said.add((r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]))
            for n in os.listdir(self.tmp):
                os.remove(os.path.join(self.tmp, n))
            [(outcome, why)] = said
            return outcome, why
        for axis in "SBVHIR":
            for tiles in [(0, 0), (0, 1), (1, 2), (1, 3)], [(0, 0), (1, 1), (2, 2), (3, 3)]:
                self.assertEqual([found(tiles, axis=axis), found(tiles[:3], tiles[3:], axis=axis)], [("complete", "")] * 2, (axis, tiles))
        # without part numbers a recording of two scenes with four tiles each looks so when its second file is missing
        outcome, why = found([(0, 0), (0, 1)], [(1, 2), (1, 3)], numbered=False)
        self.assertEqual(outcome, "complete")
        self.assertIn("numbered on from scene to scene, or the first tiles of a scene are missing: see that all files of the recording are there", why)
        for files in ([(0, 2), (0, 3), (1, 0)], [(1, 1)]), ([(0, 0), (0, 1)], [(1, 1), (1, 3)]), ([(0, 0), (0, 2)], [(1, 1), (1, 3)]):         # these are gaps
            self.assertEqual(found(*files, numbered=False)[0], "incomplete", files)

    def test_tiles_that_are_numbered_on_and_recorded_in_several_phases(self):
        """Each phase of a scene has the numbers of the scene once more. Such a recording in several files is refused, also a whole one (UPGRADING, entry 149): taken for whole, it
        was converted with a black plane and the status ok when the last file, a phase of one scene, was missing."""
        for axis in "BVHIR":
            info = f"<Image><SizeM>4</SizeM><Size{axis}>2</Size{axis}></Image><Document><CreationDate>1</CreationDate></Document>"
            blocks = [(picture(m), {"S": s, axis: k, "M": m, "X": 900 * s + 18 * m}) for s in range(2) for k in range(2) for m in (2 * s, 2 * s + 1)]
            alone = complete.check(self.put("a.czi", blocks, info=info))
            self.assertEqual(alone["outcome"], "complete", axis)
            self.assertIn(" 2 holds tile 4, but not tile 1 (counted from 1)", alone["warning"])
            for name, stated, left in ("whole", 2, blocks), ("without_a_phase", 2, blocks[:6]), ("without_the_third_phase", 3, blocks):
                its = info.replace(f"<Size{axis}>2<", f"<Size{axis}>{stated}<")
                for p in [self.put(name + ".czi", left[:4], info=its), self.put(name + " (1).czi", left[4:], info=its, part=1)]:
                    self.assertEqual(complete.check(p)["outcome"], "incomplete", (axis, name))
            # tiles numbered from 0 in each scene, without part numbers: a file between the two that are there is missing
            four = [(picture(m), {"S": s, axis: k, "M": m, "X": 900 * s + 18 * m}) for s, m in ((0, 0), (0, 1), (1, 2), (1, 3)) for k in range(2)]
            for p in [self.put("Own.czi", four[:4], info=info), self.put("Own (2).czi", four[4:], info=info, recording=b"\2")]:
                self.assertEqual(complete.check(p)["outcome"], "incomplete", axis)

    def test_the_gap_is_named_with_its_acquisition(self):
        for axis, name in dict(B="acquisition", V="view", H="phase", I="illumination", R="rotation").items():
            info = f"<Image><Size{axis}>2</Size{axis}><SizeM>4</SizeM></Image><Document><CreationDate>1</CreationDate></Document>"
            blocks = [(picture(m), {axis: k, "M": m, "X": 18 * m}) for k, its in enumerate((range(4), (0, 1, 3))) for m in its]
            one = self.put("a.czi", blocks, info=info)
            said = f"scene 1, {name} 2 holds tile 4, but not tile 3 (counted from 1)"
            self.assertIn(f"have a gap: {said}. The image can be black or cut off there. A file of the recording is missing, or only a part of it was exported, or the "
                          "file was merged from others", complete.check(one)["warning"])
            for p in [self.put("Exp.czi", blocks[:5], info=info), self.put("Exp (1).czi", blocks[5:], info=info, recording=b"\2")]:
                self.assertIn(f"one is not there: {said}", complete.check(p)["reason"])

    def test_the_reason_names_no_file_that_is_there(self):
        """The first file can have a number in its own name, and a file another number in its name than in its head."""
        info, lost = "<Image><SizeC>4</SizeC></Image>", "the recording was divided into several files, and 1 of them is not there: "
        def reasons(**parts):
            paths = [self.put(name + ".czi", [(picture(k), {"C": k})], part=k, info=info) for name, k in parts.items()]
            said = {r["reason"] if r["outcome"] == "incomplete" else r["warning"] for r in map(complete.check, paths)}
            for p in paths:
                os.remove(p)
            return said
        for name in "Exp (1)", "Exp (2)", "Exp(1)":
            for gap in " ", "":
                self.assertEqual(reasons(**{name: 0, f"{name}{gap}(2)": 2}), {f"{lost}{name}{gap}(1).czi"})
        self.assertEqual(reasons(**{"Exp": 0, "Exp (1)": 2}), {lost + "part 1"})
        self.assertIn("in another file of the same recording (Exp (2).czi, ...)", *reasons(**{"Exp (1)": 0}))

    def test_only_the_lists_of_the_same_recording_are_read(self):
        """The list of a whole slide has many thousand blocks, and a folder can hold many slides with a number in brackets."""
        def lists():
            with mock.patch("lmproc.czi_names.entries", side_effect=entries) as read:
                self.assertEqual({(r["outcome"], r["warning"]) for r in (complete.check(os.path.join(self.tmp, n)) for n in os.listdir(self.tmp))}, {("complete", "")})
            return read.call_count
        info = "<Image><SizeS>2</SizeS><SizeM>2</SizeM></Image><Document><CreationDate>{}</CreationDate></Document>".format
        uneven = [(picture(k), {"S": k // 2, "M": k % 2, "X": 900 * k}) for k in range(3)]               # the second scene has a tile fewer
        for k in range(1, 7):
            self.put(f"Slide ({k}).czi", uneven, info=info(k), recording=bytes([k]))
        self.assertEqual(lists(), 6)
        for k in range(1, 7):                                                             # a file that holds everything itself: nothing beside it is looked at
            self.put(f"Slide ({k}).czi", [*uneven, (picture(4), {"S": 1, "M": 1, "X": 2700})], info=info(1), recording=bytes([k]))
        self.assertEqual(lists(), 6)

    def test_whole_files_of_which_nothing_is_missing(self):
        def found(path):
            r = complete.check(path)
            return r["outcome"], r["reason"] if r["outcome"] == "incomplete" else r["warning"]
        info = "<Image><SizeC>2</SizeC><SizeM>4</SizeM>{}</Image><Document><CreationDate>1</CreationDate></Document>"
        def tiles(n, x=0, **at):
            return [(picture(m), {"M": m, "X": x + 18 * (m % 2), "Y": 22 * (m // 2), **at}) for m in range(n)]
        for c in range(2):                                                                # a tile that was exported by itself, and an exact copy
            one = self.put("tile.czi", tiles(4)[2:3], info=info)
            for p in [one, self.copy(one, "tile (1).czi")][:c + 1]:
                outcome, why = found(p)
                self.assertEqual(outcome, "complete")
                self.assertIn("the file holds 1 of the 2 channels, 1 of the 4 tiles that its metadata state", why)
        os.remove(one)
        self.put("tile (3).czi", tiles(4)[3:], info=info)                                 # two of them look like a divided recording without its first file
        for n in (1, 3):
            outcome, why = found(os.path.join(self.tmp, f"tile ({n}).czi"))
            self.assertEqual(outcome, "incomplete")
            self.assertIn(f"in none of them. If these are tiles that were exported one by one: {WHAT_TO_DO}", why)
        both = info.replace("2</SizeC>", "1</SizeC>")
        for axis in "BVHIR":                                                              # images of their own: the second one has a tile fewer
            blocks = tiles(4) + tiles(3, **{axis: 1})
            self.assertEqual(found(self.put("a.czi", blocks, info=both)), ("complete", ""), axis)
        stopped = tiles(4) + tiles(3, C=1) + [(picture(s), {"S": s, "X": 900 * s}) for s in range(1, 40)]          # a mosaic and 39 single pictures
        self.assertIn("in 1 of the 2 planes of its mosaics tiles are missing", found(self.put("a.czi", stopped, info=info))[1])
        listed = "<Dimensions><Channels>{}</Channels></Dimensions>".format
        a, b = '<Channel Id="Channel:0"><ChannelUnit/></Channel>', '<Channel Id="Channel:2"/>'
        for channels, whole in ((a, True), (a + b, False), ("", False)):                  # a processing left the other channel out; or it is missing
            why = found(self.put("a.czi", tiles(4), info=info.format(listed(channels))))[1]
            self.assertEqual(why == "", whole, channels)
            self.assertEqual("the file holds 1 of the 2 channels" in why, not whole)

    def test_the_missing_part_is_the_first_reason_in_the_catalogue(self):
        """The rules for planes that are not numbered from 0 and for scenes that are not there see the gap, too, and advise to export what is left."""
        try:
            from lmproc.bf import OtherRecording
        except ImportError as e:
            self.skipTest(str(e))
        info = "<Image><SizeC>1</SizeC><SizeT>9</SizeT></Image>"
        files = [self.put(n, [(picture(3 * k + t), {"T": 3 * k + t}) for t in range(3)], part=k, info=info) for k, n in ((0, "Exp.czi"), (2, "Exp (2).czi"))]
        for p in files:
            said, log = numbered_otherwise(p, files), []
            self.assertIn("time points in the file are 0, 1, 2, 6, 7, 8", said)
            missing = "the recording was divided into several files, and 1 of them is not there: Exp (1).czi"
            self.assertEqual(why_not_opened(p, OtherRecording(said), log.append), f"the source file is incomplete: {missing}; {said}")
            self.assertIn(". ImProc refuses it", log[-1])            # Bio-Formats does open it: up to 1.4.1 the line said that it cannot
            self.assertIn(missing, log[0])

    def test_scenes_and_single_tiles_that_are_missing(self):
        def warning(tiles, info=""):
            r = complete.check(self.put("a.czi", [(picture(i), at) for i, at in enumerate(tiles)], info=info))
            self.assertEqual(r["outcome"], "complete")
            return r["warning"]
        scenes = [{"S": s, "M": m, "X": 200 * s + 20 * m} for s in range(3) for m in range(3 - s)]         # 3 tiles, 2 tiles, 1 tile: whole
        info = "<Image><SizeS>3</SizeS><SizeM>3</SizeM></Image>"
        self.assertEqual(warning(scenes, info), "")
        self.assertIn("the file holds 2 of the 3 scenes that its metadata state", warning(scenes[:5], info))
        self.assertIn("the file holds 2 of the 3 scenes, 2 of the 3 tiles that its metadata state", warning(scenes[3:], info))
        times = [{"T": t, "C": c, "M": m, "X": 20 * m} for t in range(3) for c in range(2) for m in range(4)]
        self.assertEqual(warning(times), "")
        self.assertIn("in 1 of the 6 planes of its mosaics tiles are missing that other planes of the scene have: they are black there", warning(times[:-1]))
        self.assertIn("in 2 of the 6 planes", warning([at for at in times if (at["T"], at["M"]) != (1, 2)]))

    def test_an_exact_copy_beside_the_parts_of_one_recording(self):
        """Bio-Formats reads one file for each number in brackets: the copy "Exp (1).czi" of the first part can take the place of "Exp(1).czi"."""
        parts = [self.put(n, [(picture(k), {"X": 18 * k, "M": k})]) for k, n in enumerate(("Exp.czi", "Exp(1).czi", "Exp(2).czi"))]
        copy = self.copy(parts[0], "Exp (1).czi")
        for used in ([copy, *parts], [parts[0], copy, parts[2]]):                    # the overlap of two tiles changes; a tile is missing
            self.assertIn(f"with an exact copy among them it can put the tiles together wrongly. {ONE_COPY}", other_recording(parts[0], used))
        self.assertEqual(other_recording(parts[1], [parts[0], copy, parts[2]]), "because of its name, Bio-Formats reads Exp.czi, Exp (1).czi, "
                         f"Exp(2).czi instead of this file. Two files have one number in brackets. {ONE_COPY}")
        again = self.copy(parts[1], "Exp(1) (1).czi")                                # a copy of that part in its place: the image is right
        self.assertEqual([other_recording(p, [parts[0], again, parts[2]]) for p in parts], ["", "because of its name, Bio-Formats reads Exp.czi, "
                         f"Exp(1) (1).czi, Exp(2).czi instead of this file. {ONE_COPY}", ""])
        os.remove(again)
        os.remove(parts[2])
        self.assertIn(f"as one image without Exp(1).czi, another part of it, because two files have one number in brackets. {ONE_COPY}",
                      other_recording(parts[0], [parts[0], copy]))
        self.put("Exp(1).czi", [(picture(5), {})])                                   # another recording has that number: the image is right
        self.assertEqual(other_recording(parts[0], [parts[0], copy]), "")
        self.assertIn(WHAT_TO_DO, other_recording(parts[1], [parts[0], copy]))

    def test_a_part_that_cannot_be_read(self):
        exp, other = self.put("Exp.czi", [(picture(1), {})]), self.put("Exp (1).czi", [(picture(2), {"X": 500, "M": 1})])
        with mock.patch("lmproc.czi_names.read_heads", side_effect=OSError(5, "drive")):
            self.assertIn("damaged or could not be read", other_recording(exp, [exp, other]))
        self.assertEqual(other_recording(exp, [exp, other]), "")                # the error of the drive is not remembered
        whole = os.path.getsize(other)
        with open(other, "r+b") as fh:                                          # the directory of blocks is lost
            fh.truncate(whole // 2)
        self.dated(other)
        why = other_recording(exp, [exp, other])
        self.assertIn("one of them is damaged or could not be read (Exp (1).czi: ", why)
        self.assertIn("Copy that file again", why)
        self.put("Exp (1).czi", [(picture(2), {"M": 1, "C": (0, 2 ** 31 - 1)})])                 # a damaged number: no list of 2 ** 31 planes
        self.assertIn("more planes than an image has", other_recording(exp, [exp, other]))

    def test_a_name_that_goes_on_after_czi(self):
        exp, part, text = self.put("Exp.czi", [(picture(1), {})]), self.put("Exp (1).czi.part", [(picture(2), {})]), os.path.join(self.tmp, "Exp (2).txt")
        with open(text, "w") as fh:
            fh.write("notes")
        self.assertIn("this file and Exp (1).czi.part as one image", other_recording(exp, [exp, part]))
        self.assertEqual(other_recording(exp, [exp, text]), "")

    def test_an_exact_copy_that_changes_the_image(self):
        mosaic = [{"M": m, "X": 18 * m, "S": s} for s in range(2) for m in range(2)]
        for text, tiles, why in (("whole mosaic", [(picture(k), at) for k, at in enumerate(mosaic)], ""),
                                 ("a tile fewer in one scene", [(picture(k), at) for k, at in enumerate(mosaic[:3])], "tiles together wrongly"),
                                 ("a tile fewer in one scene, with a smaller copy of the image",
                                  [*((picture(k), at) for k, at in enumerate(mosaic[:3])), (picture(9, (12, 10)), {"X": (0, 20), "Y": (0, 24)}, 2)], ""),
                                 ("a time series that was stopped", [(picture(k), {"T": k // 2, "C": k % 2}) for k in range(3)], ""),
                                 ("a gap in the numbers of the tiles", [(picture(k), {"M": 2 * k, "X": 18 * k}) for k in range(2)], "tiles together wrongly"),
                                 ("one tile with the number 1", [(picture(1), {"M": 1})], "tiles together wrongly"),
                                 ("a block of two planes", [(picture(1, (48, 20))[:24], {"Z": (0, 2)})], "tiles together wrongly"),
                                 ("a tile stored in another size", [(picture(1), {"X": (0, 10), "Y": (0, 12)})], "tiles together wrongly")):
            with self.subTest(text):
                copies = [self.put("Exp.czi", tiles)]
                self.assertEqual(other_recording(copies[0], copies), "")
                copies.append(self.copy(copies[0], "Exp (1).czi"))
                for p in copies:
                    (self.assertIn if why else self.assertEqual)(why, other_recording(p, copies))

    def test_a_group_is_compared_once(self):
        files = [self.put(n, [(picture(k), {"T": k})]) for k, n in enumerate(("Exp.czi", "Exp (1).czi", "Exp (2).czi"))]
        _look.cache_clear()
        self.assertEqual({other_recording(p, used) for p in files for used in (files, files[::-1])}, {""})
        self.assertEqual(_look.cache_info().misses, 1)

    def test_the_whole_reason_is_in_the_catalogue(self):
        try:
            from lmproc.bf import OtherRecording
        except ImportError as e:
            self.skipTest(str(e))
        names = [f"A long name of a slide with many stains and the date 2030-01-01{n}.czi" for n in ("", " (1)", " (2)")]
        files = [self.put(n, [(picture(k), {})]) for k, n in enumerate(names)]
        why = other_recording(files[0], files)
        self.assertGreater(len(why), 300)
        self.assertEqual(why_not_opened(files[0], OtherRecording(why), print), why)

    def test_an_image_of_an_earlier_version_is_named(self):
        """czi_of_other_files looks at the files that the conversion record lists."""
        exp, other, tif = self.put("Exp.czi", [(picture(1), {})]), self.put("Exp (1).czi", [(picture(2), {})]), os.path.join(self.tmp, "tif", "Exp.ome.tif")
        os.makedirs(os.path.join(self.tmp, "meta"))
        row = {"path": exp, "series": 0, "out_tif": tif, "out_base": "Exp"}

        def named(*files, status="ok"):
            sha = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() if os.path.exists(p) else "gone" for p in files}
            with open(os.path.join(self.tmp, "meta", "Exp.conversion.json"), "w") as fh:
                json.dump({"status": status, "source": exp, "source_series": 0, "source_used_files_sha256": sha}, fh)
            return czi_of_other_files(row)
        self.assertFalse(czi_of_other_files(row))                               # not converted
        self.assertFalse(named(exp))
        self.assertTrue(named(exp, other))
        self.assertTrue(named(other))                                           # that file instead of this one
        self.assertFalse(named(exp, other, status="FAILED_VERIFICATION"))
        self.assertTrue(named(exp, os.path.join(self.tmp, "renamed (1).czi")))
        self.put("Exp (1).czi", [(picture(2), {"T": 1})])
        self.assertFalse(named(exp, other))                                     # two parts of one recording
        self.copy(exp, "Exp (1).czi")
        self.assertFalse(named(exp, other))
        with mock.patch("lmproc.convert.recorded_sources", return_value={exp: (exp, "1"), other + "x": (other + "x", "1")}):
            self.assertFalse(czi_of_other_files(row))                           # an exact copy that is gone
        os.rename(exp, exp + "x")                                               # the file itself is not there: only its record says it
        self.assertFalse(czi_of_other_files(row))                               # the record names an exact copy
        self.assertTrue(named(exp, exp + "x"))
        self.assertTrue(named(exp + "x"))
        self.assertFalse(named(exp))

    def test_a_part_of_which_the_earlier_image_was_not_made(self):
        parts = [self.put(n, [(picture(k), {"T": k})], part=k) for k, n in enumerate(("Exp.czi", "Exp (1).czi", "Exp (2).czi"))]
        self.assertEqual([part_not_read(p, parts) for p in parts] + [part_not_read(parts[0], [])], [""] * 4)
        self.assertEqual({part_not_read(p, parts[::2]) for p in parts[::2]}, {"Exp (1).czi"})
        self.assertEqual(part_not_read(parts[0], [*parts[:2], os.path.join(self.tmp, "gone (4).czi")]), "Exp (2).czi")
        self.assertEqual(part_not_read(parts[1], parts[1:2]), "Exp.czi")                  # the first file came back
        self.put("Exp (1).czi", [(picture(1), {"T": 1})], recording=b"\2", info="<Document><CreationDate>2</CreationDate></Document>")
        self.put("Exp.czi", [(picture(0), {})], info="<Document><CreationDate>1</CreationDate></Document>")
        self.assertEqual([part_not_read(p, [p]) for p in parts[:2]], ["Exp (2).czi", ""])       # another recording is no part
        os.remove(parts[2])
        self.copy(parts[0], "Exp (1).czi")                                                # and no exact copy
        self.assertEqual(part_not_read(parts[0], parts[:1]), "")

    def test_a_missing_file_of_which_the_first_one_says_nothing(self):
        """Known issue 358: a first file whose metadata state no number of time points looked whole, whatever the files beside it said."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for t in (0, 1, 2, 3):
            write_czi(os.path.join(d, f"Exp ({t}).czi" if t else "Exp.czi"), [(picture(t), {"T": t})], part=t, recording=b"\1\2")
        write_czi(os.path.join(d, "Alone.czi"), [(picture(9), {})])
        write_czi(os.path.join(d, "Alone (2).czi"), [(picture(8), {})], part=2, recording=b"\7")        # of another recording
        first = os.path.join(d, "Exp.czi")
        for p in (first, os.path.join(d, "Alone.czi")):
            self.assertEqual(missing_parts(p), ("", ""))
        os.remove(os.path.join(d, "Exp (2).czi"))
        self.assertEqual(missing_parts(first)[0], "the recording was divided into several files, and 1 of them is not there: Exp (2).czi")
        self.assertEqual(missing_parts(os.path.join(d, "Alone.czi")), ("", ""))

    def test_a_later_file_with_two_spaces_before_its_number(self):
        """Known issue 351: Bio-Formats reads "Exp.czi" without "Exp  (1).czi". The image was "ok" with one of three time points."""
        parts = [self.put(n, [(picture(k), {"T": k})], part=k) for k, n in enumerate(("Exp.czi", "Exp  (1).czi", "Exp  (2).czi"))]
        self.assertIn("reads this file without Exp  (1).czi, another part of it, because of its name", other_recording(parts[0], parts[:1]))
        for p in parts[1:]:
            self.assertIn("without Exp.czi, the first file", other_recording(p, [p]))
            self.assertEqual(missing_parts(p), ("", ""))                                  # none "is not there"
        self.assertEqual(part_not_read(parts[0], parts[:1]), "Exp  (1).czi")              # so an image of an earlier version is found, too
        one = os.path.join(self.tmp, "Exp (1).czi")
        os.rename(parts[1], one)                                                          # one of the names is right
        for p in (parts[0], one):
            why = other_recording(p, [parts[0], one])
            self.assertIn("as one image without Exp  (2).czi, another part of it, because of its name", why)
        os.rename(parts[2], os.path.join(self.tmp, "Exp (2).czi"))
        now = [parts[0], one, os.path.join(self.tmp, "Exp (2).czi")]
        self.assertEqual([other_recording(p, now) for p in now], [""] * 3)
        a = self.put("Leaf.czi", [(picture(5), {})], recording=b"\5")                     # another recording, an exact copy and a damaged file are no parts
        self.put("Leaf  (1).czi", [(picture(6), {})], recording=b"\6")
        self.copy(a, "Leaf  (2).czi")
        with open(os.path.join(self.tmp, "Leaf  (3).czi"), "wb") as fh:
            fh.write(b"ZISRAWFILE")
        self.assertEqual(other_recording(a, [a]), "")

    def test_a_damaged_file_that_is_not_read_with_this_one(self):
        """Without "Exp.czi", Bio-Formats reads "Exp (1).czi" and "Exp (2).czi" each alone: Windows gives such names when several files are renamed at once."""
        from lmproc import complete
        whole = self.put("Exp (1).czi", [(picture(1), {})], info="<Document><CreationDate>1</CreationDate></Document>")
        other = self.put("Exp (2).czi", [(picture(2), {})], info="<Document><CreationDate>2</CreationDate></Document>")
        with open(other, "r+b") as fh:
            fh.truncate(os.path.getsize(other) // 2)
        self.assertEqual([complete.check(p)["outcome"] for p in (whole, other)], ["complete", "incomplete"])
        shutil.copy(whole, os.path.join(self.tmp, "Exp (3).czi"))
        self.assertEqual(complete.check(whole)["outcome"], "complete")
        # with more words after the brackets each is read alone, also beside the first name, but the file with this name is read with all of them
        for k, n in enumerate(("Leaf.czi", "Leaf (1) 63x.czi", "Leaf (2) 63x.czi")):
            self.put(n, [(picture(k), {})], info=f"<Document><CreationDate>{k}</CreationDate></Document>", recording=bytes([k + 1]))
        cut = os.path.join(self.tmp, "Leaf (2) 63x.czi")
        os.truncate(cut, os.path.getsize(cut) // 2)
        self.assertEqual([complete.check(os.path.join(self.tmp, n))["outcome"] for n in ("Leaf.czi", "Leaf (1) 63x.czi", "Leaf (2) 63x.czi")],
                         ["incomplete", "complete", "incomplete"])
        for name in ("Slide (63x).czi", "Slide (63x)(1).czi"):                       # Bio-Formats would read the second one together with Slide.czi, which is not there
            self.put(name, [(picture(3), {})], info="<Document><CreationDate>3</CreationDate></Document>")
        cut = os.path.join(self.tmp, "Slide (63x).czi")
        os.truncate(cut, os.path.getsize(cut) // 2)
        self.assertEqual(complete.check(os.path.join(self.tmp, "Slide (63x)(1).czi"))["outcome"], "complete")

    def test_the_ending_in_capitals(self):
        """Known issue 292. On Linux Bio-Formats reads "Exp (1).CZI" alone: up to 1.4.1 its image, with a part of the recording, got the status ok."""
        scene = "<Document><CreationDate>1</CreationDate></Document>"
        for end in (".CZI", ".Czi"):
            with self.subTest(end):
                first = self.put("Exp" + end, [(picture(0), {})], info=scene)
                later = self.put("Exp (1)" + end, [(picture(1), {"T": 1})], info=scene, part=1)
                said = other_recording(later, [later])
                self.assertIn("reads this file without exp.czi, the first file of the same recording. the image of exp.czi holds this part, too.", said.lower())
                self.assertIn("the ending in small letters", said)
                self.assertEqual(part_not_read(later, [later]).lower(), "exp.czi")
                self.assertEqual(other_recording(first, [first, later]), "")
                self.put("Exp (1)" + end, [(picture(1), {})], info=scene.replace("1<", "2<"), recording=b"\2")       # a recording of its own
                self.assertEqual(other_recording(later, [later]), "")
                os.remove(first), os.remove(later)

    def test_the_heads(self):
        p = self.put("a.czi", [(picture(1), {"C": 1, "T": (2, 2), "X": 5})], part=3, info="<Image><Dimensions><SizeX>9</SizeX></Dimensions><SizeX>20</SizeX>"
                     "<AcquisitionDateAndTime> 7 </AcquisitionDateAndTime></Image>")
        got = read_heads(p)
        self.assertEqual((got["part"], got["sizes"], got["times"]), (3, {"X": "20"}, {"AcquisitionDateAndTime": "7"}))
        self.assertEqual(got["tiles"], {((b"C", 1), (b"T", t)): [(5, 0, 20, 24)] for t in (2, 3)})

    def test_bio_formats_does_not_give_the_other_file(self):
        """Source refuses, for the names of which Bio-Formats is known to take another file, and reads the others."""
        try:
            import jpype                                          # noqa: F401
            from lmproc import bf
            bf.find_bioformats_jar()
        except Exception as e:
            self.skipTest(f"no Bio-Formats here: {e}")
        names = {"Exp.czi": 1, "Exp (control).czi": 2, "Two.czi": 3, "Two (1).czi": 4, "Only (1).czi": 5, "Cap.CZI": 6, "Cap (1).CZI": 7}
        for n, seed in names.items():
            self.put(n, [(picture(seed), {})])
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nfrom lmproc import bf\nimport numpy as np\nfor p in sys.argv[2:]:\n"
                "    try:\n        with bf.Source(p) as s: print('READ', int(np.asarray(s.read_plane(0, 0)).sum()))\n"
                "    except bf.OtherRecording as e: print('REFUSED', e)\n")
        r = subprocess.run([sys.executable, "-c", code, ROOT, *(os.path.join(self.tmp, n) for n in names)], capture_output=True, text=True)
        said = [x for x in r.stdout.splitlines() if x.startswith(("READ", "REFUSED"))]
        self.assertEqual(len(said), 7, r.stdout + r.stderr[-2000:])
        self.assertEqual([said[0], said[4]], [f"READ {int(picture(k).sum())}" for k in (1, 5)])
        self.assertIn("reads Exp.czi instead of this file", said[1])
        self.assertIn("this file and Two (1).czi as one image", said[2])
        self.assertIn("this file and Two.czi as one image", said[3])
        self.assertIn("this file and Cap (1).CZI as one image", said[5])
        if not os.path.exists(os.path.join(self.tmp, "cap.czi")):                    # a disk that tells capitals apart (Linux)
            self.assertEqual(said[6], f"READ {int(picture(7).sum())}")


if __name__ == "__main__":
    unittest.main()
