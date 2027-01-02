# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""A copy that was cut short, beside the whole file (known issue 209): `catalog` took the copy with the shorter path as the one to convert, also when it
was the damaged one. It gave no image, the whole file was its "duplicate", and the images were missing with exit code 0.

What is tested, with small .vsi files that are made here and a stand-in for Bio-Formats
    the whole copy is the one that is converted, whichever path is shorter and whatever `duplicates.prefer` says; the same for images of two
    containers that are compared one by one; when the copy that was chosen gives no image for another reason, the next one takes its place;
    a cut .vsi alone, of which only the overview can be read, is `unreadable` with the reason, and a .vsi without its folder is not.

    python -m unittest discover -s tests/lmproc -p test_cut_copies.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import re
import shutil
import sys
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from lmproc import catalog as cat  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from test_complete import ets as made_ets  # noqa: E402
from test_left_out import Case  # noqa: E402
from test_vsi_pixel_size import OVERVIEW, PAGES, SCAN_1, vsi  # noqa: E402

WHOLE = vsi(PAGES, OVERVIEW, SCAN_1)
CUT, ETS = WHOLE[:-100], made_ets()


class CutCopies(Case):
    def vsi(self, folder, data, folders=True):
        path = self.file(self.src, folder, f"{folder}.vsi", data=data)
        for n in (1, 10001) if folders else ():
            self.file(self.src, folder, f"_{folder}_", f"stack{n}", "frame_t.ets", data=ETS)
        return path

    def opened(self, *bad, **cfg):
        """{name of the .vsi: row of catalog_files.csv} after the files were opened; `bad`: those that give no image, although nothing shows it
        before. self.order: the names in the order in which they were opened."""
        files, self.order = cat.classify_files(cat.walk_sources([self.src], []), dict(self.cfg, **cfg), log=self.log), []
        for i, r in cat.containers_to_open(files, dict(self.cfg, **cfg), self.log):
            self.order.append(r["name"])
            if r["name"] in bad:
                files.at[i, "file_class"] = "unreadable"
        return {r["name"]: r for _, r in files[files.ext == ".vsi"].iterrows()}

    def test_the_whole_copy_is_the_one_that_is_converted(self):
        cut, whole = self.vsi("a", CUT), self.vsi("much_longer", WHOLE)
        for cfg in ({}, {"duplicates": {"prefer": [os.path.dirname(cut)]}}):
            got = self.opened(**cfg)
            self.assertEqual((self.order, got["a.vsi"].file_class, got["a.vsi"].canonical_copy), (["much_longer.vsi"], "duplicate", whole))
            self.assertIn(f"same PIXEL files as {whole}", got["a.vsi"].reason)
            self.assertIn("canonical rule: this copy is incomplete; pixel files identical, header file differs", got["a.vsi"].reason)

    def test_two_whole_copies_are_ordered_as_before(self):
        self.vsi("a", WHOLE), self.vsi("much_longer", WHOLE + b"saved again")
        got = self.opened()
        self.assertEqual((self.order, got["much_longer.vsi"].file_class), (["a.vsi"], "duplicate"))
        self.assertIn("canonical rule: shortest path;", got["much_longer.vsi"].reason)

    def test_the_next_copy_takes_the_place_of_one_that_gives_no_image(self):
        """For a head that is damaged in a way that lmproc.complete does not see."""
        a, b, c = [self.vsi(n, d) for n, d in (("a", b"XXXX" + WHOLE[4:]), ("bbbb", WHOLE), ("much_longer", WHOLE + b"saved again"))]
        with mock.patch.object(dd, "is_incomplete", return_value=False):
            got = self.opened("a.vsi")
            self.assertEqual((self.order, [got[n].file_class for n in ("a.vsi", "bbbb.vsi", "much_longer.vsi")]),
                             (["a.vsi", "bbbb.vsi"], ["unreadable", "raw", "duplicate"]))
            self.assertEqual((got["bbbb.vsi"].canonical_copy, got["bbbb.vsi"].duplicate_relation, got["much_longer.vsi"].canonical_copy), ("", "", b))
            self.assertIn(f"same PIXEL files as {b} ", got["much_longer.vsi"].reason)
            self.assertEqual(self.said(b, f"taken in place of {a}, which has the same pixel files and gives no image"), self.logs[-1:])
            self.assertIn("canonical rule: shortest path; pixel files identical", got["much_longer.vsi"].reason)
            got = self.opened("a.vsi", duplicates={"prefer": [os.path.dirname(a)]})          # its rule was right for `a` only
            self.assertIn("canonical rule: shortest path; pixel files identical", got["much_longer.vsi"].reason)
            self.opened("a.vsi", "bbbb.vsi")
            self.assertEqual(self.order, ["a.vsi", "bbbb.vsi", "much_longer.vsi"])

    def test_a_copy_of_a_czi_that_cannot_be_read_under_its_name(self):
        """The same bytes under another name were left out as its duplicate, so the image was in no output (known issue 573)."""
        a, b, c = [self.file(self.src, folder, name, data=b"ZISRAWFILE" + bytes(3000)) for folder, name in
                   (("a", "x (high resolution).czi"), ("copies", "x high resolution.czi"), ("copies", "x high resolution, once more.czi"))]
        for ext, order, classes in ((".czi", [a, b], ["unreadable", "raw", "duplicate"]), (".lsm", [a], ["unreadable", "duplicate", "duplicate"])):
            with self.subTest(ext=ext), mock.patch.object(dd, "is_incomplete", return_value=False):
                files, opened = cat.classify_files(cat.walk_sources([self.src], []), self.cfg, log=self.log), []
                files["ext"] = ext                                                                       # the name matters for a .czi only
                for i, x in cat.containers_to_open(files, self.cfg, self.log):
                    opened.append(x.path)
                    files.at[i, "file_class"] = "unreadable" if x.path == a else files.at[i, "file_class"]
                got = files.set_index("path")
                self.assertEqual((opened, [got.file_class[p] for p in (a, b, c)]), (order, classes))
                self.assertEqual(got.canonical_copy[c], b if ext == ".czi" else a)
                if ext == ".czi":
                    self.assertEqual((got.canonical_copy[b], got.duplicate_relation[b]), ("", ""))
                    self.assertEqual(got.reason[b], f"taken in place of {a}, which has the same content and gives no image")
                    self.assertRegex(got.reason[c], "^same content as " + re.escape(b) + r" \(raw, 3010 B; canonical rule: shortest path\)")

    def test_a_cut_vsi_alone_is_named(self):
        """Bio-Formats gives its overview only; the class was `header_only`, which is for a .vsi without its folder, and the exit code 0."""
        path = self.vsi("a", CUT)
        self.vsi("without_its_folder", WHOLE, folders=False)
        with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "probe_file", return_value=([{"series": 0}], {"only_thumbnails": True})):
            res = cat.build_catalog(self.cfg, log=self.log)
        got = {r["name"]: r for _, r in res["files"].iterrows()}
        self.assertEqual((got["a.vsi"].file_class, got["without_its_folder.vsi"].file_class, res["n_unreadable"]), ("unreadable", "header_only", 1))
        self.assertRegex(got["a.vsi"].reason, "^the source file is incomplete: .*it was cut short.*; only its overview picture can be read$")
        self.assertEqual(len(self.said("INCOMPLETE " + path, "Copy the file again")), 1)

    def test_a_copy_that_states_another_pixel_size_is_converted_too(self):
        """Known issue 353: only the header of the copy differs, so up to 1.4.2 it was not opened, and nothing said that its size is another one."""
        names = ("a", "bbbb", "much_longer", "still_much_longer", "the_very_longest_name")
        a, b, c, d, e = [self.vsi(n, WHOLE + bytes([48 + k]) * bool(k)) for k, n in enumerate(names)]
        sizes = {a: (0.5, 0.5, None), b: (0.5, 0.25, None), c: (0.5, 0.5 * (1 + 1e-9), None), d: None, e: (0.5, 0.25, None)}

        def probe(row, cfg):
            if sizes[row.path] is None:
                raise OSError("no such reader")
            return [dict({"series": k, "series_class": "", "action": "convert"}, **dict(zip(("physical_size_x_um", "physical_size_y_um", "physical_size_z_um"), sizes[row.path])))
                    for k in range(2)], {"reader": "x"}
        files = cat.classify_files(cat.walk_sources([self.src], []), self.cfg, log=self.log)
        rows = [dict(x, path=a) for x in probe(pd.Series({"path": a}), {})[0]]
        self.logs.clear()
        with mock.patch.object(cat, "probe_file", side_effect=probe) as opened:
            self.assertEqual(cat.keep_copies_with_another_size(files.copy(), [], self.cfg, log=self.log), [])        # the other file gave no image
            back = cat.keep_copies_with_another_size(files[::-1].copy(), rows, self.cfg, log=lambda *x: None)       # a folder that is listed in another order
            opened.reset_mock()
            out = cat.keep_copies_with_another_size(files, rows, self.cfg, log=self.log)
        self.assertEqual([(x["path"], x["series"]) for x in back], [(x["path"], x["series"]) for x in out])
        self.assertEqual(sorted(x.args[0].path for x in opened.call_args_list), sorted([b, c, d, e]))
        self.assertEqual([(x["path"], x["series"]) for x in out], [(a, 0), (a, 1), (b, 0), (b, 1)])                   # e is a copy of b
        self.assertEqual((out[2]["file_class"], out[2]["stem"], out[2]["ext"], bool(out[2]["source_stamp"])), ("raw", "bbbb", ".vsi", True))
        self.assertEqual(len(self.logs), 2, self.logs)
        self.assertTrue(self.logs[1].startswith(f"WARNING {b} series 1: same pixels, but another pixel size than {a} series 1: Y 0.25 um here, 0.5 um there. Both are converted"), self.logs)
        got = files.set_index("path")
        self.assertEqual(list(got.file_class[[a, b, c, d, e]]), ["raw", "raw", "duplicate", "duplicate", "duplicate"])
        self.assertEqual((got.duplicate_relation[b], got.canonical_copy[b], got.canonical_copy[e]), ("same-pixels-OTHER-PIXEL-SIZE (kept)", a, b))
        self.assertIn("Y 0.25 um here, 0.5 um there", got.reason[b])
        self.assertNotIn("another pixel size", got.reason[c])
        self.assertIn("whether it states the same pixel size and channels is not known: it cannot be opened (OSError('no such reader'))", got.reason[d])
        self.assertIn("Y 0.25 um here", " ".join(cat.duplicates_csv(files).reason))

    def test_images_that_are_compared_one_by_one(self):
        paths = [self.vsi("a", CUT), self.vsi("much_longer", WHOLE)]
        series = pd.DataFrame([dict(path=p, series=0, name="s", ext=".vsi", file_class="raw", action="convert", acquisition_date="2030-01-01T10:00:00",
                                    size_x=8, size_y=8, size_z=1, size_c=1, size_t=1, pixel_type="uint8") for p in paths])
        files = pd.DataFrame({"path": paths, "root_priority": [0, 0]})
        with mock.patch.object(cat, "decoded_series_sha256", return_value="0" * 64), mock.patch.object(cat, "jvm_max_heap", return_value=2 ** 30):
            got = cat.decoded_series_duplicates(series, files, self.cfg, log=self.log)
            self.assertEqual(list(got.action), ["skip:duplicate-series", "convert"])
            shutil.copyfile(paths[1], paths[0])
            got = cat.decoded_series_duplicates(series, files, self.cfg, log=self.log)
            self.assertEqual(list(got.action), ["convert", "skip:duplicate-series"])


if __name__ == "__main__":
    unittest.main()
