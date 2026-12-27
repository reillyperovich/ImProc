# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises_sources.py -- "Source folders are opened read-only", for a whole run of LmProc.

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
