# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_compare_bioformats.py -- tools/compare_bioformats.py finds every kind of difference between the results of
two releases of Bio-Formats, and says nothing of equal ones.

The comparison is tried on results that the test writes (no Java). One test reads a small TIFF with the Bio-Formats of the
environment and is skipped where there is none.
    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import copy
import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "compare_bioformats.py"
spec = importlib.util.spec_from_file_location("compare_bioformats_under_test", TOOL)
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)

XML = ('<OME xmlns="x"><Image ID="Image:0"><Pixels PhysicalSizeX="{size}"><Plane ExposureTimeUnit="{unit}"/>'
       '<Plane ExposureTimeUnit="{unit}"/></Pixels></Image></OME>')


def result(**change) -> dict:
    series = {"size": [4, 3, 1, 1, 2], "planes": 2, "rgb": 1, "type": 1, "resolutions": [[4, 3, 1]], "planes_all_zero": 0,
              "metadata": {"Laser #1": "488"}, "sha256": ["a" * 64, "b" * 64]}
    out = {"file": "x.czi", "bioformats": "1", "format": "Zeiss CZI", "used_files": ["x.czi", "y"], "ome_xml_valid": True,
           "ome_xml": XML.format(size="0.1", unit="s"), "global_metadata": {"k": "v"}, "series": [series], "seconds": 1.0}
    return {**copy.deepcopy(out), **change}


class Differences(unittest.TestCase):

    def test_equal_results(self):
        other = result(bioformats="2", seconds=9.0, used_files=["y", "x.czi"])     # neither is a difference
        self.assertEqual(cb.differences(result(), other), [])

    def test_a_plane_and_a_size(self):
        new = result()
        new["series"][0]["sha256"][1] = "0" * 64
        new["series"][0]["planes_all_zero"] = 1
        self.assertEqual(cb.differences(result(), new), [("series 0: planes_all_zero", 1, 0, 1),
                                                         ("series 0: PLANES (of 2)", 1, "b" * 64, "0" * 64)])

    def test_the_ome_xml_attribute_by_attribute(self):
        new = result(ome_xml=XML.format(size="0.2", unit="ms"), ome_xml_valid=False)
        self.assertEqual(cb.differences(result(), new), [
            ("ome_xml_valid", 1, True, False),
            ("OME-XML /OME/Image/Pixels@PhysicalSizeX", 1, "0.1", "0.2"),
            ("OME-XML /OME/Image/Pixels/Plane@ExposureTimeUnit", 2, "s", "ms")])

    def test_the_original_metadata_key_by_key(self):
        new = result(global_metadata={"k": "w", "new": "1"})
        new["series"][0]["metadata"] = {"Laser #01": "488"}
        self.assertEqual(sorted(cb.differences(result(), new)), [
            ("original metadata: key that is gone", 1, "488", None), ("original metadata: new key", 2, None, "1"),
            ("original metadata: other value", 1, "v", "w")])

    def test_a_file_that_one_release_cannot_open(self):
        new = {"file": "x.czi", "bioformats": "2", "series": [], "error": "NullPointerException"}
        rows = {what: (a, b) for what, _, a, b in cb.differences(result(), new)}
        self.assertEqual(rows["error"], (None, "NullPointerException"))
        self.assertEqual(rows["number of series"], (1, 0))


class Commands(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def write(self, folder, name, content):
        path = os.path.join(self.root, folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf8") as fh:
            json.dump(content, fh)
        return os.path.join(self.root, folder)

    def call(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cb.main(list(argv))
        return code, out.getvalue()

    def test_compare(self):
        old, new = self.write("old", "a.czi.json", result()), self.write("new", "a.czi.json", result())
        code, text = self.call("compare", old, new)
        self.assertEqual(code, 0, text)
        self.assertIn("files: 1; files that both can open: 1; series of these files: 1; planes of these files: 2; "
                      "planes that both can read: 2; files with a difference: 0; planes that differ: 0", text)
        self.write("old", "b.czi.json", result())
        code, text = self.call("compare", old, new)                          # a file without a counterpart is not "equal"
        self.assertEqual(code, 1)
        self.assertIn("NOT COMPARED: 1 result(s) are in one folder only: b.czi.json", text)
        other = result()
        other["series"][0]["sha256"][0] = "ERROR IOException"
        self.write("new", "b.czi.json", other)
        table = os.path.join(self.root, "d.csv")
        code, text = self.call("compare", old, new, "--csv", table)
        self.assertEqual(code, 1)
        self.assertIn("planes that both can read: 3; files with a difference: 1; planes that differ: 1", text)
        with open(table, encoding="utf8", newline="") as fh:
            self.assertEqual(list(csv.DictReader(fh)), [{
                "file": "b.czi", "format": "Zeiss CZI", "what": "series 0: PLANES (of 2)", "how_many": "1",
                "example_old": "a" * 64, "example_new": "ERROR IOException"}])

    def test_the_releases_are_named(self):
        old, new = self.write("old", "a.czi.json", result()), self.write("new", "a.czi.json", result(bioformats="2"))
        code, text = self.call("compare", old, new)
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("Bio-Formats 1 against 2\n"), text)
        self.assertNotIn("WARNING", text)
        self.assertIn("WARNING: both folders hold the results of one and the same", self.call("compare", old, old)[1])
        self.write("old", "b.czi.json", result(jar_sha256="f"))
        self.write("new", "b.czi.json", result(bioformats="2"))
        with self.assertRaises(SystemExit) as end, contextlib.redirect_stderr(io.StringIO()) as said:
            self.call("compare", old, new)
        self.assertEqual(end.exception.code, 2)
        self.assertIn("old holds results of more than one file", said.getvalue())

    def test_wrong_use(self):
        for argv in (["compare", self.root, os.path.join(self.root, "none")],
                     ["read", str(TOOL), self.root, self.root + "x"],
                     ["read", self.root + "/no.jar", self.root, self.root],
                     ["read", str(TOOL), self.root, self.root, "--part", "4/3"]):
            with self.assertRaises(SystemExit, msg=argv) as end, contextlib.redirect_stderr(io.StringIO()):
                cb.main(argv)
            self.assertEqual(end.exception.code, 2, argv)                    # as the head of the tool says (known issue 472)

    def test_two_folders_without_a_result_are_not_the_same(self):
        empty = [os.path.join(self.root, d) for d in ("one", "two")]
        for d in empty:
            os.mkdir(d)
        with self.assertRaises(SystemExit) as end, contextlib.redirect_stderr(io.StringIO()) as said:
            cb.main(["compare", *empty])
        self.assertEqual(end.exception.code, 2)
        self.assertIn("no result (*.json) of `read`", said.getvalue())

    def test_the_files_of_a_folder(self):
        for name, size in (("d/a.LIF", 5), ("d/e/a.lif", 9), ("d/g/a.lif", 8), ("d/notes.txt", 1), ("f.tif", 7)):
            path = os.path.join(self.root, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            Path(path).write_bytes(b"x" * size)
        found = cb.source_files([os.path.join(self.root, "d"), os.path.join(self.root, "f.tif")])
        self.assertEqual([name for name, _ in found], ["e__a.lif.json", "g__a.lif.json", "f.tif.json", "a.LIF.json"])
        with self.assertRaises(SystemExit):                                  # two results of one name
            cb.source_files([os.path.join(self.root, "d", "e"), os.path.join(self.root, "d", "e", "..", "g")])

    def test_read_with_the_installed_release(self):
        sys.path.insert(0, str(ROOT))
        self.addCleanup(sys.path.remove, str(ROOT))
        try:
            import jpype  # noqa: F401
            import numpy as np
            import tifffile
            from lmproc import bf
            jar = bf.find_bioformats_jar()
            bf.find_jvm()
        except (ImportError, OSError) as err:
            self.skipTest(f"needs Java and Bio-Formats: {err}")
        planes = np.arange(24, dtype="uint16").reshape(2, 3, 4)
        path, out = os.path.join(self.root, "a.ome.tif"), os.path.join(self.root, "out")
        tifffile.imwrite(path, planes, photometric="minisblack", metadata={"axes": "ZYX"})
        done = subprocess.run([sys.executable, str(TOOL), "read", jar, out, path, "--heap", "512m"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with open(os.path.join(out, "a.ome.tif.json"), encoding="utf8") as fh:
            got = json.load(fh)
        self.assertNotIn("error", got)
        self.assertEqual(got["series"][0]["size"], [4, 3, 2, 1, 1])
        self.assertEqual(got["series"][0]["sha256"], [cb.hashlib.sha256(p.tobytes()).hexdigest() for p in planes])
        again = [sys.executable, str(TOOL), "read", jar, out, path, "--heap", "512m"]
        done = subprocess.run(again, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 file(s), 1 of them read before", done.stdout)
        self.write("out", "a.ome.tif.json", {**got, "bioformats": "8.0.0"})                  # not the release of this jar
        done = subprocess.run(again, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("is a result of another file of Bio-Formats (bioformats 8.0.0", done.stderr)


if __name__ == "__main__":
    unittest.main()
