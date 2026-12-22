# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Offline checks of the evidence scripts under paper/ (open-data demonstration, fault injection, figures).

The scripts themselves need public files and several minutes; these tests need neither. They check the parts whose
errors would change a reported number without anyone noticing: the table of public sources, the fault generators
(a fault must change what it claims to change, and say so when it cannot be applied), the reproducible random
choices, the MRC header parsed by hand, and the refusal to write inside the repository.
Run: python -m unittest discover -s tests/tools -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import importlib.util
import json
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
DEMO = REPO / "paper" / "demo"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class SourcesTable(unittest.TestCase):
    def setUp(self):
        self.table = json.loads((DEMO / "open_data_sources.json").read_text(encoding="utf-8"))

    def test_every_file_has_a_commit_a_licence_and_a_sha256(self):
        self.assertGreaterEqual(len(self.table["sources"]), 4)
        for src in self.table["sources"]:
            self.assertRegex(src["commit"], r"^[0-9a-f]{40}$")
            self.assertTrue(src["git"].startswith("https://"))
            self.assertIn(src["licence"], {"CC-BY-4.0", "CC0-1.0", "GPL-3.0", "BSD-3-Clause"})
            self.assertTrue(src["licence_evidence"] and src["cite"])
            for f in src["files"]:
                self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
                self.assertFalse(Path(f["to"]).is_absolute())
                self.assertNotIn("..", Path(f["to"]).parts)
                for member, digest in f.get("members", {}).items():
                    self.assertRegex(digest, r"^[0-9a-f]{64}$", member)

    def test_images_are_shown_only_from_sources_with_a_creative_commons_licence(self):
        for src in self.table["sources"]:
            if src["images_may_be_shown"]:
                self.assertIn(src["licence"], {"CC-BY-4.0", "CC0-1.0"}, src["key"])

    def test_no_destination_is_used_twice(self):
        dest = [f["to"] for s in self.table["sources"] for f in s["files"]]
        self.assertEqual(len(dest), len(set(dest)))


class FaultGenerators(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fi = load("run_fault_injection", DEMO / "run_fault_injection.py")
        rng = np.random.default_rng(1)
        cls.planes = [rng.integers(0, 255, (16, 20), dtype=np.uint8) for _ in range(4)]

    def test_each_pixel_fault_changes_the_planes(self):
        for fault in self.fi.PIXEL_FAULTS:
            out = self.fi.mutate_pixels(fault, self.planes, self.fi.rng_for("s", fault, 0))
            self.assertIsNotNone(out, fault)
            same = len(out) == len(self.planes) and all(np.array_equal(a, b) for a, b in zip(out, self.planes))
            self.assertFalse(same, fault)
            self.assertTrue(all(p.dtype == np.uint8 for p in out), fault)

    def test_bit_flip_changes_exactly_one_bit(self):
        out = self.fi.mutate_pixels("bit_flip", self.planes, self.fi.rng_for("s", "bit_flip", 3))
        diff = sum(int(np.unpackbits(np.bitwise_xor(a, b)).sum()) for a, b in zip(out, self.planes))
        self.assertEqual(diff, 1)

    def test_plane_swap_keeps_the_set_of_planes(self):
        out = self.fi.mutate_pixels("plane_swap", self.planes, self.fi.rng_for("s", "plane_swap", 0))
        self.assertEqual(sorted(p.tobytes() for p in out), sorted(p.tobytes() for p in self.planes))

    def test_faults_that_cannot_apply_say_so(self):
        one = [self.planes[0]]
        self.assertIsNone(self.fi.mutate_pixels("plane_swap", one, self.fi.rng_for("s", "x", 0)))
        self.assertIsNone(self.fi.mutate_pixels("plane_drop", one, self.fi.rng_for("s", "x", 0)))
        self.assertIsNone(self.fi.mutate_pixels("plane_swap", [one[0], one[0].copy()], self.fi.rng_for("s", "x", 0)))
        self.assertIsNone(self.fi.mutate_pixels("jpeg_q90", [p.astype(np.uint16) for p in self.planes], self.fi.rng_for("s", "x", 0)))
        self.assertIsNone(self.fi.mutate_pixels("lsb_zeroed", [np.zeros((4, 4), np.uint8)], self.fi.rng_for("s", "x", 0)))
        self.assertIsNone(self.fi.mutate_xml("pixel_size_x2", "<OME><Pixels/></OME>"))
        self.assertIsNone(self.fi.mutate_xml("channel_renamed", '<OME><Channel ID="Channel:0:0"/></OME>'))

    def test_the_input_planes_are_never_modified(self):
        before = [p.copy() for p in self.planes]
        for fault in self.fi.PIXEL_FAULTS:
            self.fi.mutate_pixels(fault, self.planes, self.fi.rng_for("s", fault, 1))
        self.assertTrue(all(np.array_equal(a, b) for a, b in zip(before, self.planes)))

    def test_metadata_faults_change_only_the_named_value(self):
        xml = '<OME><Pixels PhysicalSizeX="0.25" PhysicalSizeY="0.25"><Channel ID="Channel:0:0" Name="green"/></Pixels></OME>'
        a = self.fi.mutate_xml("pixel_size_x2", xml)
        self.assertEqual(re.search(r'PhysicalSizeX="([^"]+)"', a).group(1), "0.5")
        self.assertIn('PhysicalSizeY="0.25"', a)
        b = self.fi.mutate_xml("channel_renamed", xml)
        self.assertIn('Name="altered"', b)
        self.assertIn('PhysicalSizeX="0.25"', b)

    def test_random_choices_depend_only_on_the_names(self):
        a = self.fi.rng_for("series", "bit_flip", 7).integers(1 << 30, size=4)
        b = self.fi.rng_for("series", "bit_flip", 7).integers(1 << 30, size=4)
        c = self.fi.rng_for("series", "bit_flip", 8).integers(1 << 30, size=4)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))

    def test_faults_without_a_random_choice_are_made_once_per_series(self):
        self.assertTrue({"lsb_zeroed", "jpeg_q90", "plane_drop", "pixel_size_x2", "channel_renamed"} <= self.fi.ONCE_PER_SERIES)
        self.assertFalse({"bit_flip", "plus_one", "plane_swap", "truncate", "byte_flip"} & self.fi.ONCE_PER_SERIES)

    def test_written_copy_reads_back_with_pixels_and_xml(self):
        try:
            import tifffile  # noqa: F401
        except ImportError:
            self.skipTest("tifffile is not installed in this environment")
        xml = '<?xml version="1.0" encoding="UTF-8"?><OME><Pixels PhysicalSizeXUnit="µm"/></OME>'
        with tempfile.TemporaryDirectory() as tmp:
            for comp in ("zlib", None):
                p = Path(tmp) / f"x_{comp}.ome.tif"
                self.fi.write_planes(p, self.planes, xml, compression=comp)
                planes, got = self.fi.read_planes(p)
                self.assertEqual(len(planes), 4)
                self.assertTrue(all(np.array_equal(a, b) for a, b in zip(planes, self.planes)))
                self.assertIn("µm", got)


class OpenDataDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = load("run_open_data_demo", DEMO / "run_open_data_demo.py")

    def test_mrc_header_parsed_by_hand(self):
        h = bytearray(1024)
        struct.pack_into("<4i", h, 0, 100, 80, 3, 6)            # nx ny nz mode
        struct.pack_into("<3i", h, 28, 100, 80, 3)               # grid intervals
        struct.pack_into("<3f", h, 40, 500.0, 400.0, 30.0)       # cell edges in angstrom
        struct.pack_into("<i", h, 92, 2048)                      # bytes of extended header
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.mrc"
            p.write_bytes(bytes(h))
            got = self.demo.mrc_header_by_hand(p)
        self.assertEqual((got["nx"], got["ny"], got["nz"], got["mode"], got["ext_header_bytes"]), (100, 80, 3, 6, 2048))
        self.assertAlmostEqual(got["voxel_x_nm"], 0.5)
        self.assertAlmostEqual(got["voxel_y_nm"], 0.5)

    def test_tree_state_sees_a_changed_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sub").mkdir()
            f = Path(tmp) / "sub" / "a.bin"
            f.write_bytes(b"abc")
            before = self.demo.tree_state(tmp)
            self.assertEqual(list(before), ["sub/a.bin"])
            f.write_bytes(b"abd")
            self.assertNotEqual(self.demo.tree_state(tmp), before)

    def test_outputs_inside_the_repository_are_refused(self):
        with self.assertRaises(SystemExit):
            self.demo.main(["--repo", str(REPO), "--data", str(REPO), "--out", str(REPO / "paper" / "x"), "--arm", "em"])
        fetch = load("fetch_open_data", DEMO / "fetch_open_data.py")
        with self.assertRaises(SystemExit):
            fetch.main(["--data", str(REPO / "paper" / "x")])


class FetchFromAGitRepository(unittest.TestCase):
    """fetch_open_data.py takes the listed files of one commit from a git repository; here the repository is local."""

    def setUp(self):
        import shutil
        import subprocess
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        self.fetch = load("fetch_open_data", DEMO / "fetch_open_data.py")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.remote = self.tmp / "remote"
        (self.remote / "d").mkdir(parents=True)
        (self.remote / "d" / "a.bin").write_bytes(b"first file\n")
        (self.remote / "d" / "b c.bin").write_bytes(b"second file\n")
        (self.remote / "other.bin").write_bytes(b"not asked for\n")

        def run(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "core.autocrlf=false",
                                   "-c", "commit.gpgsign=false", *args], cwd=self.remote, check=True, capture_output=True, text=True).stdout.strip()
        run("init", "-q")
        run("config", "uploadpack.allowFilter", "true")
        run("config", "uploadpack.allowAnySHA1InWant", "true")
        run("add", "-A")
        run("commit", "-q", "-m", "files")
        self.src = {"key": "local", "git": self.remote.as_uri(), "commit": run("rev-parse", "HEAD"),
                    "files": [{"path": "d/a.bin"}, {"path": "d/b c.bin"}]}

    def test_the_listed_files_arrive_and_no_other(self):
        work = self.fetch.fetch_source(self.src, self.tmp / "cache")
        self.assertEqual((work / "d" / "a.bin").read_bytes(), b"first file\n")
        self.assertEqual((work / "d" / "b c.bin").read_bytes(), b"second file\n")
        self.assertFalse((work / "other.bin").exists())

    def test_the_blobs_are_fetched_by_id_before_the_checkout(self):
        calls, real = [], self.fetch.git

        def recording(*args, cwd=None):
            calls.append(args)
            return real(*args, cwd=cwd)
        self.fetch.git = recording
        self.fetch.fetch_source(self.src, self.tmp / "cache")
        self.assertEqual([c[0] for c in calls[-3:-1]], ["ls-tree", "fetch"])
        self.assertIn("checkout", calls[-1])
        ids = [a for a in calls[-2] if re.fullmatch(r"[0-9a-f]{40,64}", a)]
        self.assertEqual(len(ids), 2)

    def test_a_second_call_on_the_same_cache_succeeds(self):
        self.fetch.fetch_source(self.src, self.tmp / "cache")
        work = self.fetch.fetch_source(self.src, self.tmp / "cache")
        self.assertEqual((work / "d" / "a.bin").read_bytes(), b"first file\n")

    def test_a_path_that_the_commit_does_not_hold_stops_the_script(self):
        self.src["files"].append({"path": "d/absent.bin"})
        with self.assertRaises(SystemExit) as stop:
            self.fetch.fetch_source(self.src, self.tmp / "cache")
        self.assertIn("d/absent.bin", str(stop.exception))

    def test_a_failure_of_git_is_reported_with_its_message(self):
        with self.assertRaises(SystemExit) as stop:
            self.fetch.git("no-such-command", cwd=self.tmp)
        self.assertIn("exit code", str(stop.exception))
        self.assertIn("no-such-command", str(stop.exception))


class ManifestRecheck(unittest.TestCase):
    """recheck_manifests.py counts what the function under test reports, per group, and writes outside the clone only."""

    def test_counts_per_group_follow_the_function_under_test(self):
        mod = load("recheck_manifests", DEMO / "recheck_manifests.py")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "_superseded").mkdir()
            (out / "improc_manifest.json").write_text(json.dumps({"n_files": 3}), encoding="utf-8")
            (out / "_superseded" / "20300101T000000Z_abc123__improc_manifest.json").write_text(json.dumps({"n_files": 2}), encoding="utf-8")
            verify = lambda m: ["a.csv: missing", "b.csv: changed"] if "_superseded" in m.parts else []     # noqa: E731
            got = mod.recheck(out, verify)
        self.assertEqual(got["current"], {"manifests": 1, "files_listed": 3, "reported_missing": 0, "reported_changed": 0})
        self.assertEqual(got["superseded"], {"manifests": 1, "files_listed": 2, "reported_missing": 1, "reported_changed": 1})
        self.assertEqual([r["group"] for r in got["manifests"]], ["superseded", "current"])

    def test_a_result_file_inside_the_repository_is_refused(self):
        mod = load("recheck_manifests", DEMO / "recheck_manifests.py")
        with self.assertRaises(SystemExit):
            mod.main(["--repo", str(REPO), "--folder", str(REPO), "--json", str(REPO / "paper" / "x.json")])


class FigureHelpers(unittest.TestCase):
    def test_short_names(self):
        try:
            import matplotlib  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("matplotlib or Pillow is not installed in this environment")
        fig = load("make_evidence_figures", REPO / "paper" / "figures" / "make_evidence_figures.py")
        self.assertEqual(fig.short("abc.lif"), "abc")
        s = fig.short("a_very_long_file_name_that_goes_on_and_on.lif", 22)
        self.assertEqual(len(s), 22)
        self.assertIn("…", s)
        rows = [k for _label, k in fig.FAULT_ROWS if k]
        fi = load("run_fault_injection_for_figures", DEMO / "run_fault_injection.py")
        self.assertEqual(sorted(rows), sorted(fi.FAULTS))            # the figure shows every fault class and no other


if __name__ == "__main__":
    unittest.main()
