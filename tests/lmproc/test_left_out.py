# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""What `catalog` leaves out is named in run.log (KNOWN_ISSUES 184): folders of a source inside output_root, links to folders,
excluded paths that do not exist, undated images, an .nd2 whose end was never filled, and a file that Bio-Formats does not
come back from. No Java and no microscope file.

    python -m unittest discover -s tests/lmproc -p test_left_out.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli  # noqa: E402
from test_catalog_rules import base_cfg  # noqa: E402
from test_complete import nd2  # noqa: E402
from test_core_failure_reporting import VERSIONS, converted_row, ns, write_catalog  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.src = os.path.join(self.tmp, "p", "raw")
        self.cfg = dict(base_cfg(self.tmp), sources=[self.src], output_root=os.path.join(self.tmp, "out"))
        self.logs = []

    def file(self, *path, data=None):
        p = os.path.join(*path)
        data = p.encode("utf8") if data is None else data           # no two files alike
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def log(self, *x):
        self.logs.append(" ".join(map(str, x)))

    def link(self, target, path):
        try:
            os.symlink(target, path, target_is_directory=not os.path.isfile(target))     # Windows has two kinds of link
        except (OSError, NotImplementedError):
            self.skipTest("this system lets the user make no link")

    def catalog(self, **cfg):
        """build_catalog with Bio-Formats failing at every file; (files that it was given, result)."""
        given = []

        def probe(r, _):
            given.append(r["name"])
            raise RuntimeError("java.io.EOFException")
        self.logs.clear()
        with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "probe_file", side_effect=probe):
            return given, cat.build_catalog(dict(self.cfg, **cfg), log=self.log)

    def said(self, *words):
        return [x for x in self.logs if all(w in x for w in words)]


class TestOneFileInTwoPlaces(Case):
    """Known issue 366: a file in a source that lies in another source was listed as a duplicate of itself, and a link to a file as a second copy of it. Whoever
    deletes a duplicate then deletes the only one."""

    def files(self, sources, **cfg):
        self.logs.clear()
        self.denied, self.excluded = [], []
        walked = cat.walk_sources(sources, cfg.pop("exclude", []), denied=self.denied, excluded=self.excluded)
        f = cat.classify_files(walked, dict(self.cfg, **cfg), log=self.log)
        return f, cat.duplicates_csv(f)

    def test_a_source_in_another_source(self):
        a, b = self.file(self.src, "s1", "a.lif"), self.file(self.src, "loose.lif")
        inner = os.path.join(self.src, "s1")
        for sources, session in (([self.src, inner], "s1"), ([inner, self.src], ""), ([self.src, inner + os.sep], "s1"), ([inner, self.src, self.src], "")):
            f, dup = self.files(sources)
            self.assertEqual((sorted(f.path), len(dup)), (sorted([a, b]), 0))
            self.assertEqual(f.set_index("path").session[a], session)            # the first of the sources gives the name, as before
        self.files([self.src, inner], exclude=[a])
        self.files([self.src, inner], exclude=[inner])
        self.assertEqual([d["path"] for d in self.excluded], [inner])
        self.assertEqual(cat.inner_sources([self.src, inner]), [(inner, self.src)])
        self.assertEqual(cat.inner_sources([inner, os.path.join(self.src, "s10")]), [])
        self.catalog(sources=[self.src, inner])
        self.assertEqual(len(self.said("each file is listed once", f"the source {inner} lies in the source {self.src}")), 1)

    def test_links_and_real_copies(self):
        a = self.file(self.src, "s1", "a.lif", data=b"one" * 50)
        copy = self.file(self.src, "s1", "a real copy.lif", data=b"one" * 50)
        soft, hard = os.path.join(self.src, "soft link.lif"), os.path.join(self.src, "s1", "a hard link.lif")
        self.link(a, soft)
        os.link(a, hard)
        _, dup = self.files([self.src], duplicates=dict(self.cfg.get("duplicates") or {}, prefer=[a]))
        d = dup.set_index("path")
        self.assertEqual(dict(d.duplicate_relation), {soft: cat.SAME_FILE, hard: cat.SAME_FILE, copy: "same-content"})
        self.assertEqual(set(d.file_class if "file_class" in d else ["duplicate"]), {"duplicate"})
        self.assertIn("this is no second copy", d.reason[soft])
        self.assertNotIn("link", d.reason[copy].replace(copy, "").replace(a, ""))

    def test_a_copy_of_a_vsi_with_a_linked_folder(self):
        a = self.file(self.src, "s1", "slide.vsi", data=b"v" * 90)
        self.file(self.src, "s1", "_slide_", "stack1", "frame_t.ets")
        b = self.file(self.src, "s2", "slide.vsi", data=b"v" * 90)
        self.link(os.path.join(self.src, "s1", "_slide_"), os.path.join(self.src, "s2", "_slide_"))
        _, dup = self.files([self.src])
        self.assertEqual((list(dup.path), list(dup.canonical_copy)), ([b], [a]))
        self.assertIn("1 of its 2 files are the same files, reached through a link: they are no second copy", dup.reason.iloc[0])


class TestFilesWithoutTheirFirst(Case):
    """Known issue 572: the files with the pixels of an .oir, .oif or .vsi whose first file is not there were passed over, and the reason said that they were read."""

    def classes(self):
        self.logs.clear()
        self.denied = []
        return cat.classify_files(cat.walk_sources([self.src], [], denied=self.denied), self.cfg, log=self.log).set_index("rel")

    def test_they_are_named(self):
        part = b"OLYMPUSRAWFORMAT" + bytes(90)
        for name in ("whole.oir", "whole_00001", "lost_00001", "lost_00002", "x 0.5um_00001"):
            self.file(self.src, name, data=part + name.encode())
        self.file(self.src, "notes_00001"), self.file(self.src, "loose.ets")                              # another file, and one in no folder of a .vsi
        for head, below in (("whole.vsi", "_whole_/stack1/frame_t.ets"), ("lost.vsi", "_lost_/stack1/frame_t.ets"), ("whole.oif", "whole.oif.files/s_C001.tif"),
                            ("lost.oif", "lost.oif.files/s_C001.tif")):
            self.file(self.src, *below.split("/"))
            if head.startswith("whole"):
                self.file(self.src, head)
        f = self.classes()
        named = {rel.replace(os.sep, "/"): r.reason for rel, r in f.iterrows() if "is not there: nothing was read" in r.reason}
        self.assertEqual(sorted(named), ["_lost_/stack1/frame_t.ets", "lost.oif.files/s_C001.tif", "lost_00001", "lost_00002", "x 0.5um_00001"])
        self.assertEqual(named["lost_00002"], "a file of lost.oir, which is not there: nothing was read")
        self.assertEqual({f.file_class[x] for x in ("lost_00001", "lost_00002")}, {"sidecar"})
        said = self.said("WARNING: 4 recording(s) are not converted", os.path.join(self.src, "lost.oir") + " (2 file(s))", os.path.join(self.src, "lost.vsi") + " (1 file(s))")
        self.assertEqual(len(said), 1)
        for first in ("lost.oir", "x 0.5um.oir", "lost.vsi", "lost.oif"):
            self.file(self.src, first)
        self.assertFalse([x for x in self.classes().reason if "nothing was read" in x] + self.said("recording(s) are not converted"))

    def test_a_path_that_is_too_long_is_said(self):
        """On Windows a file with a path of 260 characters is listed and cannot be opened: its size was -1, and its image was missing without a word."""
        self.file(self.src, "a.vsi")
        try:
            long = self.file(self.src, "_a_", "x" * 120, "y" * 120, "frame_t.ets")
        except OSError as e:
            self.skipTest(f"this computer cannot make such a file: {e}")
        self.assertGreater(len(long), cat.LONGEST_PATH)
        self.file(self.src, "b.oif"), self.file(self.src, "b.oif.files", "x" * 120, "y" * 120, "s_C001.tif")
        self.assertEqual((len(self.classes()), self.denied), (4, []))                                     # this computer opens it
        real = os.path.getsize

        def size(p):
            if len(os.fspath(p)) > cat.LONGEST_PATH:
                raise FileNotFoundError(2, "The system cannot find the path specified", p)
            return real(p)
        with mock.patch("os.path.getsize", size):
            self.assertEqual(sorted(self.classes().index), ["a.vsi", "b.oif"])
            self.assertIn(f"the path has {len(long)} characters, and this computer cannot open one of more than 259", " ".join(d["error"] for d in self.denied))
            given, res = self.catalog()
        self.assertEqual((given, res["n_unreadable"], len(res["denied"])), ([], 2, 2))                     # not the small preview picture of the .vsi either
        for name, below in (("a.vsi", "frame_t.ets"), ("b.oif", "s_C001.tif")):
            self.assertEqual(len(self.said("UNREADABLE", name, "a folder of its pixel files cannot be read", below)), 1)


class TestFolders(Case):
    def test_a_source_inside_output_root(self):
        self.file(self.src, "loose.lif")
        self.file(self.src, "s1", "a.lif")
        given, res = self.catalog(output_root=os.path.join(self.tmp, "p"))
        self.assertEqual((given, res["n_left_out"]), (["loose.lif"], 1))
        self.assertEqual(len(self.said("catalog FAILED", "lies inside output_root", os.path.join(self.src, "s1"))), 1)
        given, res = self.catalog()                          # output_root elsewhere: nothing is left out
        self.assertEqual((sorted(given), res["n_left_out"], self.said("output_root")), (["a.lif", "loose.lif"], 0, []))
        with mock.patch("lmproc.catalog.build_catalog", return_value=dict(res, n_left_out=1, n_unreadable=0)):
            self.assertEqual(cli.run_steps(ns(), self.cfg, self.cfg["work_dir"], ["catalog"], VERSIONS, self.log)["catalog"], 1)

    def test_a_link_to_a_folder(self):
        self.file(self.src, "s1", "a.lif")
        self.file(self.tmp, "disk2", "b.lif")
        self.link(os.path.join(self.tmp, "disk2"), os.path.join(self.src, "s2"))
        given, res = self.catalog()
        self.assertEqual((given, len(res["denied"])), (["a.lif"], 1))
        self.assertEqual(len(self.said("denied: " + os.path.join(self.src, "s2"), "a link to " + os.path.join(self.tmp, "disk2"))), 1)
        self.assertIn("a link to", pd.read_csv(os.path.join(self.cfg["work_dir"], "access_denied.csv")).error[0])
        # its target is a source, or the link is excluded: nothing is missing
        given, res = self.catalog(sources=[self.src, os.path.join(self.tmp, "disk2")])
        self.assertEqual((sorted(given), res["denied"]), (["a.lif", "b.lif"], []))
        self.assertTrue(res["excluded"][0]["rule"].startswith("link:"))
        self.assertEqual(self.catalog(exclude_paths=[os.path.join(self.src, "s2")])[1]["denied"], [])

    def test_a_link_to_a_folder_that_is_not_there(self):
        self.file(self.src, "s1", "a.lif")
        gone, link = os.path.join(self.tmp, "drive", "s2"), os.path.join(self.src, "s2")
        self.link(gone, link)
        self.link(gone, os.path.join(self.src, ".#lock"))
        res = self.catalog()[1]
        self.assertEqual([d["path"] for d in res["denied"]], [link])
        self.assertEqual(len(self.said("denied: " + link, gone, "which is not there")), 1)
        self.assertEqual(self.catalog(exclude_files=[link])[1]["denied"], [])

    def test_a_linked_folder_of_pixel_files_is_read_with_its_vsi(self):
        self.file(self.src, "s1", "slide.vsi")
        self.file(self.tmp, "disk2", "stack1", "frame_t.ets")
        self.link(os.path.join(self.tmp, "disk2"), os.path.join(self.src, "s1", "_slide_"))
        self.assertEqual(self.catalog()[1]["denied"], [])

    def test_a_folder_of_pixel_files_that_cannot_be_read(self):
        """Known issue 252: behind a link nothing named it, and Bio-Formats gave the small preview picture of the .vsi, which was converted."""
        real = os.scandir
        for linked in (True, False):
            with self.subTest(linked=linked):
                name = "linked" if linked else "beside"
                self.file(self.src, "s1", name + ".vsi")
                folder = os.path.join(self.src, "s1", f"_{name}_")
                self.file(*((self.tmp, "disk3") if linked else (folder,)), "stack1", "frame_t.ets")
                if linked:
                    self.link(os.path.join(self.tmp, "disk3"), folder)

                def scandir(path=".", folder=folder):                  # permissions do not hold for root, who runs the tests in a container
                    if os.fspath(path) == os.path.join(folder, "stack1"):
                        raise PermissionError(13, "Permission denied", path)
                    return real(path)
                with mock.patch("os.scandir", scandir):
                    given, res = self.catalog()
                self.assertNotIn(name + ".vsi", given)                  # Bio-Formats does not see it
                self.assertEqual([d["path"] for d in res["denied"]], [os.path.join(folder, "stack1")])
                f = res["files"].set_index("name")
                self.assertEqual((f.file_class[name + ".vsi"], res["n_unreadable"] >= 1), ("unreadable", True))
                self.assertIn("a folder of its pixel files cannot be read", f.reason[name + ".vsi"])
                self.assertEqual(len(self.said("UNREADABLE", name + ".vsi", "stack1")), 1)

    def test_an_excluded_path_that_is_not_there(self):
        self.file(self.src, "_temp", "a.lif")
        self.catalog(exclude_paths=[os.path.join(self.src, "_tmp")])
        self.assertEqual(len(self.said("WARNING: exclude_paths names what is not there", "_tmp")), 1)
        self.catalog(exclude_paths=[os.path.join(self.src, "_temp")])
        self.assertEqual(self.said("not there"), [])

    def test_an_excluded_file_in_another_spelling(self):
        """Known issue 585 (UPGRADING, entry 385): the source is named by its folder, the file by a link to it, as a share and its drive letter on Windows."""
        a = self.file(self.src, "s1", "a.lif")
        self.file(self.src, "s1", "b.lif")
        self.link(self.src, os.path.join(self.tmp, "share"))
        other = os.path.join(self.tmp, "share", "s1", "a.lif")
        given, _ = self.catalog(exclude_files=[other], exclude_reasons={other: "a test picture"})
        self.assertEqual((given, self.said("excludes nothing")), (["b.lif"], []))
        left = pd.read_csv(os.path.join(self.cfg["work_dir"], "excluded_paths.csv"))
        self.assertEqual(left[left.path == a].reason.tolist(), ["a test picture"])

    def test_entries_that_exclude_nothing_are_named(self):
        """Entry 385: one WARNING each for a file in exclude_paths, a folder in exclude_files, and what lies in none of the sources."""
        a, far = self.file(self.src, "s1", "a.lif"), self.file(self.tmp, "elsewhere", "c.lif")
        given, _ = self.catalog(exclude_paths=[a, os.path.dirname(far)], exclude_files=[os.path.dirname(a), far])
        self.assertEqual(given, ["a.lif"])
        for said in (("exclude_paths names files (name them in exclude_files)", a), ("exclude_files names folders (name them in exclude_paths)", os.path.dirname(a)),
                     ("exclude_paths names what lies in none of the sources, so it excludes nothing", os.path.dirname(far)),
                     ("exclude_files names what lies in none of the sources, so it excludes nothing", far)):
            self.assertEqual(len(self.said("WARNING: " + said[0], said[1])), 1, said)


class TestFiles(Case):
    def test_a_microscope_format_that_is_not_read_is_named(self):
        """Up to 1.4.0 such a file was "other" without a reason, and run.log said nothing of it."""
        for name in ("a.lif", "b.lof", "c.dv", "d.dv", "notes.txt"):
            self.file(self.src, "s1", name)
        given, res = self.catalog()
        self.assertEqual(given, ["a.lif"])
        f = res["files"].set_index("name")
        self.assertEqual({n: (f.file_class[n], f.reason[n]) for n in ("b.lof", "c.dv", "d.dv", "notes.txt")},
                         {n: ("other", cat.NOT_READ if n != "notes.txt" else "") for n in ("b.lof", "c.dv", "d.dv", "notes.txt")})
        self.assertEqual(len(self.said("WARNING: 3 file(s) of microscope formats", "2 .dv, 1 .lof")), 1)
        self.assertFalse(cat.NOT_READ_EXT & (cat.VENDOR_EXT | cat.TIF_EXT | cat.PICTURE_EXT))
        for name in ("b.lof", "c.dv", "d.dv"):
            os.remove(os.path.join(self.src, "s1", name))
        self.catalog()
        self.assertEqual(self.said("microscope formats"), [])

    def test_the_setting_that_leaves_out_oif_files(self):
        """`olympus_oif.enabled: false` changed nothing for an .oif up to 1.4.0, and its companion files counted as exported TIFFs."""
        for name in ("a.oif", "a.oif.files/s_C001.tif", "b.oib", "c.lif"):
            self.file(self.src, "s1", *name.split("/"))
        for on in (False, True):
            with self.subTest(enabled=on):
                given, res = self.catalog(olympus_oif={"enabled": on})
                self.assertEqual(sorted(given), ["a.oif", "b.oib", "c.lif"] if on else ["b.oib", "c.lif"])
                f = res["files"].set_index("name")
                self.assertEqual(f.file_class["s_C001.tif"], "sidecar")
                self.assertEqual(len(self.said("1 .oif file(s) were left out: olympus_oif.enabled is false")), 0 if on else 1)
                if not on:
                    self.assertEqual((f.file_class["a.oif"], f.reason["a.oif"]), ("other", "olympus_oif.enabled is false"))

    def test_an_nd2_without_its_end_is_not_given_to_bioformats(self):
        whole, data = nd2(3), nd2(3, closed=False)
        self.file(self.src, "whole.nd2", data=whole)
        self.file(self.src, "unfilled.nd2", data=data + b"\0" * (-len(data) % 4096 + 8192))
        given, res = self.catalog()
        self.assertEqual(given, ["whole.nd2"])
        f = res["files"].set_index("name").loc["unfilled.nd2"]
        self.assertEqual((f.file_class, res["n_unreadable"]), ("unreadable", 2))
        self.assertRegex(f.reason, "^the source file is incomplete: .+ was not given to Bio-Formats")
        self.assertEqual(len(self.said("INCOMPLETE", "unfilled.nd2", "Copy the file again")), 1)
        given, _ = self.catalog(convert={"on_incomplete_source": "convert"})       # the person asked for it
        self.assertEqual(sorted(given), ["unfilled.nd2", "whole.nd2"])

    def test_a_file_that_keeps_bioformats_busy_is_named(self):
        with cat.named_when_slow("slow.nd2", self.log, seconds=0.02):
            until = time.time() + 5
            while not self.logs and time.time() < until:
                time.sleep(0.01)
        self.assertIn("still reading slow.nd2", self.logs[0])
        self.logs.clear()
        with cat.named_when_slow("quick.nd2", self.log, seconds=0.05):
            pass
        time.sleep(0.15)
        self.assertEqual(self.logs, [])


class TestUndatedImages(Case):
    def test_every_run_names_them_and_the_exit_code_does_not_count_them(self):
        wd = self.cfg["work_dir"]
        done = converted_row(self.cfg["output_root"])
        write_catalog(wd, [done, dict(done, action="hold:NODATE", path="R/undated.lif", series=3, name="img 4", out_folder="", out_base="",
                                      out_tif="")])
        for match, n in ((None, 1), ("undated", 1), ("other", 0)):
            self.logs.clear()
            failed = cli.run_steps(ns(match=match), self.cfg, wd, [], VERSIONS, self.log)
            self.assertEqual(len(self.said("NOT CONVERTED: 1 series are held, because LmProc read no acquisition date", "R/undated.lif [3: img 4]")), n, self.logs)
            self.assertEqual(sum(failed.values()), 0)


if __name__ == "__main__":
    unittest.main()
