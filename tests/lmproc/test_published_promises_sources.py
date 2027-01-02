# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises_sources.py -- "Source folders are opened read-only", for a whole run of LmProc, and the
dates that the files state.

The sentence stands in README.md ("What every arm guarantees"), lmproc/README.md, docs/lmproc/WORKFLOW.md (section 1) and RUNNING.md. SEmProc
and vEmProc have such a test (test_sem_steps.py, vem/test_cli.py). Here all steps of LmProc run on a small .lif with invented values
(lif_files.py), beside a text file and a TIFF of somebody else; needs Java and Bio-Formats, no network.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_sources.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os
import sys
import unittest

import numpy as np
import tifffile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_czi_names as czi  # noqa: E402
import test_lif_channels as tl  # noqa: E402

STEPS = ("catalog", "convert", "render", "analyse", "report")


def contents(folder):
    """{path: (SHA-256, time of the last change)} of every file, and the folders."""
    found = {}
    for d, _, names in os.walk(folder):
        found[d] = "folder"
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as fh:
                found[p] = (hashlib.sha256(fh.read()).hexdigest(), os.stat(p).st_mtime_ns)
    return found


class TestSourceFolders(unittest.TestCase):
    setUpClass = classmethod(tl.WithBioFormats.setUpClass.__func__)
    setUp, run_steps = tl.WithBioFormats.setUp, tl.WithBioFormats.run_steps

    def test_nothing_is_written_there_by_any_step(self):
        """README.md: "Source folders are opened read-only". No file more, none less, none changed, after the first run, after a run that
        does every step again, and after `python -m lmproc verify`."""
        with open(os.path.join(self.src, "notes.txt"), "w", encoding="utf8") as fh:
            fh.write("not made by ImProc\n")
        tifffile.imwrite(os.path.join(self.src, "scan.ome.tif"), np.zeros((16, 24), np.uint16))       # the name of an output
        before = contents(self.src)
        self.run_steps(*STEPS)
        made = [n for _, _, names in os.walk(self.out) for n in names]
        self.assertEqual(sum(n.endswith(".ome.tif") for n in made), 5)                                # the run has done its work
        self.assertTrue([n for n in made if n.endswith(".png")])
        self.assertEqual(contents(self.src), before)
        self.run_steps(*STEPS, force=True)
        self.assertEqual(contents(self.src), before)

        from lmproc import verify_cli
        one = next(os.path.join(d, n) for d, _, names in os.walk(self.out) for n in names if n.endswith("scan.ome.tif") and "_superseded" not in d)
        code = verify_cli.main(["--source", os.path.join(self.src, "a.lif"), "--series", "0", "--ome-tiff", one, "--out", os.path.join(self.out, "check")])
        self.assertEqual(code, 0)
        self.assertEqual(contents(self.src), before)


class TestDates(unittest.TestCase):
    setUpClass = classmethod(tl.WithBioFormats.setUpClass.__func__)
    setUp, run_steps = tl.WithBioFormats.setUp, tl.WithBioFormats.run_steps

    def test_the_date_of_a_czi(self):
        """lmproc/README.md: "dates come from the file metadata (UTC converted to the configured time zone); an undated series is held". Real files
        hold the time of the acquisition with a Z, or a time with the offset of the computer's zone, or a time without a zone."""
        import pandas as pd
        taken, made = "<Image><AcquisitionDateAndTime>{}</AcquisitionDateAndTime></Image>", "<Document><CreationDate>{}</CreationDate></Document>"
        info = {"early": taken.format("2030-01-06T01:30:00.5Z"), "late": taken.format("2030-01-06T12:30:00Z"),
                "both": taken.format("2030-01-06T01:30:00Z") + made.format("2030-01-09T10:00:00+02:00"),
                "no_zone": made.format("2030-01-06T01:30:00"), "none": ""}
        for seed, (name, xml) in enumerate(info.items()):
            czi.write_czi(os.path.join(self.src, name + ".czi"), [(czi.picture(seed), {})], info=xml)
        self.cfg.update(timezone="Etc/GMT+8", undated={"inherit_container_date": True, "action": "hold"})       # 8 hours behind UTC
        self.run_steps("catalog")
        s = pd.read_csv(os.path.join(self.cfg["work_dir"], "catalog_series.csv"), dtype=str, keep_default_na=False)
        s = s[s.ext == ".czi"].set_index("stem")
        self.assertEqual({n: (s.acq_local_date[n], s.action[n]) for n in info},
                         {"early": ("2030-01-05", "convert"), "late": ("2030-01-06", "convert"), "both": ("2030-01-05", "convert"),
                          "no_zone": ("", "hold:NODATE"), "none": ("", "hold:NODATE")})


class TestColourChannels(unittest.TestCase):
    setUpClass = classmethod(tl.WithBioFormats.setUpClass.__func__)
    setUp, run_steps = tl.WithBioFormats.setUp, tl.WithBioFormats.run_steps

    def test_each_colour_channel_has_its_own_picture_and_table(self):
        """WORKFLOW.md: a colour-camera image with several colour channels has the pictures `rgb`, `rgb_c1`, ... Up to 1.4.0 `rgb` was the maximum of all
        of them, because `convert` took the number of a channel for the number of a sample (known issue 171). An image that 1.4.0 converted is made again."""
        import json

        import pandas as pd
        from PIL import Image
        from lmproc.convert import RESUME_COLOUR_CHANNELS
        a = [np.random.default_rng(c).integers(1, 200, (40, 64, 3), dtype=np.uint8) for c in range(3)]             # blue, green, red
        os.remove(os.path.join(self.src, "a.lif"))
        for name, planes in (("three", [(x, {"C": c}) for c, x in enumerate(a)]), ("one", [(a[0], {})])):
            czi.write_czi(os.path.join(self.src, name + ".czi"), planes)
        self.cfg.update(undated={"inherit_container_date": True, "action": "convert"})
        self.run_steps(*STEPS)
        found = {n: os.path.join(d, n) for d, _, names in os.walk(self.out) for n in names if "_superseded" not in d}

        def pictures(name):
            return {n[len(name) + 2:-4]: np.asarray(Image.open(found[n]).convert("RGB")) for n in found if n.startswith(name + "__") and n.endswith(".png") and "histogram" not in n}

        def right():
            got = pictures("three")
            self.assertEqual(sorted(got), ["rgb", "rgb_c1", "rgb_c2"])
            for c, name in enumerate(sorted(got)):
                np.testing.assert_array_equal(got[name], a[c][..., ::-1])
        right()
        for c, x in enumerate(a):
            table = pd.read_csv(found[f"three__rgb_histogram_c{c}.csv"])
            for k, sample in enumerate("BGR"):
                rows = table[table["sample"] == sample]
                self.assertEqual({v: n for v, n in zip(rows.bin_lo, rows["count"]) if n}, dict(zip(*np.unique(x[..., k], return_counts=True))))
        # as 1.4.0 left it
        records = {n: found[n + ".conversion.json"] for n in ("one", "three")}
        for path in records.values():
            with open(path, encoding="utf8") as fh:
                rec = json.load(fh)
            del rec["projection"]["values"]
            with open(path, "w", encoding="utf8") as fh:
                json.dump(rec, fh)
        before = {n: os.stat(found[n + ".ome.tif"]).st_mtime_ns for n in records}
        Image.fromarray(np.zeros((40, 64, 3), np.uint8)).save(found["three__rgb_c1.png"])
        logs = self.run_steps(*STEPS)
        right()
        self.assertEqual({n: os.stat(found[n + ".ome.tif"]).st_mtime_ns != t for n, t in before.items()}, {"one": False, "three": True})
        said = [x for x in logs if "NOT ACCEPTED AS DONE" in x]
        self.assertEqual((len(said), "three" in said[0], RESUME_COLOUR_CHANNELS in said[0]), (1, True, True), said)


if __name__ == "__main__":
    unittest.main(verbosity=2)
