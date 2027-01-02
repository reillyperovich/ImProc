# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_advice_of_the_documents.py -- commands and settings that the documents advise, and the words in the figure of a time series.

`convert --force` makes an image again and moves its pictures, tables and figures to _superseded/. A command that goes on with `analyse` or `report`
and leaves `render` out ends with exit code 0, and the image has no pictures. Two commands of docs/UPGRADING.md did so in a draft of 1.5.
The words "without `render`" behind a command say that this is meant (known issue 460).

What is tested
    TestAdvisedCommands   every `--steps ... --force` in the documents and in the messages of LmProc: with convert and a later step, render is among them
    TestAdvisedSettings   every `key.of.a.setting: value` in the documents is accepted by the check of the configuration; the background of each detector class
    TestBleachingFigure   UPGRADING, entry 274: without a stated camera offset the figure says that the ratio holds the offset; with one it gives both
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_advice_of_the_documents.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = Path(HERE).parents[1]
sys.path[:0] = [HERE, str(REPO)]
import test_analysis as ta  # noqa: E402
from lmproc import analysis as an  # noqa: E402


def without_render(text: str) -> list:
    """Commands of `text` that convert by force, go on with analyse or report, and leave render out."""
    out = []
    for m in re.finditer(r"(?:--steps[ =]|`(?=[a-z]+,))([a-z,]+)((?:` with `)?[^`\n]*)", text):
        steps = m[1].split(",")
        if "--force" in m[2] and "convert" in steps and {"analyse", "report"} & set(steps) and "render" not in steps and "without `render`" not in text[m.end():m.end() + 20]:
            out.append(m[0][:80])
    return out


class TestAdvisedCommands(unittest.TestCase):
    def test_no_command_leaves_an_image_without_pictures(self):
        self.assertEqual(without_render("`--steps convert,analyse --force`"), ["--steps convert,analyse --force"])
        self.assertEqual(len(without_render("`--steps convert,report` with `--force`; run `convert,analyse,report` with `--force` and `--match x`")), 2)
        self.assertEqual(without_render("`--steps convert --force`, then the other steps; `--steps analyse,report --force`; `--steps convert,render,report --force`"), [])
        files = [*REPO.glob("*.md"), *(REPO / "docs").rglob("*.md"), *(REPO / "lmproc").rglob("*.py"), *(REPO / "lmproc").rglob("*.md")]
        self.assertGreater(len(files), 50)
        self.assertEqual({str(p.relative_to(REPO)): found for p in files if (found := without_render(p.read_text(encoding="utf-8")))}, {})


class TestAdvisedSettings(unittest.TestCase):
    """A setting that the documents name must be one that the program takes. Entry 274 advised `background.camera: {method: constant, value: 100}`,
    which every version up to 1.4.2 refused with exit code 2 ("not a known configuration key")."""
    WRONG_ON_PURPOSE = {"undated.action: Hold", "convert.jobs: N", "convert.write_original_metadata: false"}  # called wrong in the text, a placeholder, a setting of SEmProc

    def problems(self, key, value):
        from lmproc import cli
        from lmproc.config_values import value_problems
        cfg, allowed = value, cli.allowed_keys(str(REPO))
        for k in reversed(key.split(".")):
            cfg = {k: cfg}
        return cli.unknown_keys(cfg, allowed) + [p for p in value_problems(cfg, allowed) if "is missing" not in p]

    def test_each_one_is_accepted(self):
        import yaml
        from lmproc import cli
        top, tried = set(cli.allowed_keys(str(REPO))), 0
        for p in [REPO / "README.md", REPO / "KNOWN_ISSUES.md", *(REPO / "docs").glob("*.md"), *(REPO / "docs" / "lmproc").glob("*.md")]:
            for m in re.finditer(r"`([a-z_]+(?:\.[a-z_0-9]+)+): ([^`\n]+)`", p.read_text(encoding="utf-8")):
                if m[1].split(".")[0] in top and m[0].strip("`") not in self.WRONG_ON_PURPOSE:
                    tried += 1
                    with self.subTest(document=p.name, setting=m[0]):
                        self.assertEqual(self.problems(m[1], yaml.safe_load(m[2])), [])
        self.assertGreater(tried, 50)

    def test_background_of_each_class_of_detector(self):
        key = "analysis.intensity.background."
        for name in ("camera", "integrating", "unknown", "photon_counting"):
            for good in ({"method": "constant", "value": 100}, {"method": "constant", "value": 99.5}, {"method": "mip_percentile", "percentile": 5}):
                self.assertEqual(self.problems(key + name, good), [], (name, good))
            for bad, said in (({"method": "constant", "value": "100"}, "must be a number"), ({"method": "constant", "value": None}, "no value"), ({"method": "constant", "value": float("nan")}, "finite"),
                              ({"method": "mip_percentile", "percentile": 101}, "between 0 and 100"), ({"method": "mip_percentile", "percentile": None}, "no percentile"),
                              ({"method": "constant", "offset": 1}, "offset")):
                self.assertIn(said, " ".join(self.problems(key + name, bad)), (name, bad))
        self.assertIn("no value", self.problems(key + "camera", {"method": "constant"})[0])
        self.assertIn("no percentile", self.problems(key + "photon_counting", {"method": "mip_percentile"})[0])
        self.assertIn("write method: constant", self.problems(key + "camera", {"value": 100})[0])
        self.assertEqual(self.problems(key + "photon_counting", {"method": "constant"}), [])
        # the same in the file that analysis_config names
        from lmproc import cli
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "a.yaml")
            for camera, said in (("{method: constant, value: 100}", []), ("{method: constant}", ["no value"])):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(f"analysis: {{intensity: {{background: {{camera: {camera}}}}}}}\n")
                found = cli.analysis_block({"analysis_config": p}, str(REPO))[1]
                self.assertEqual(len(found), len(said), found)
                self.assertTrue(all(s in f for s, f in zip(said, found)), found)


class TestBleachingFigure(unittest.TestCase):
    def test_what_the_figure_says(self):
        from matplotlib.axes import Axes
        rng = np.random.default_rng(274)
        d = rng.normal(150 - np.arange(6)[:, None, None, None], 2, (6, 1, 40, 48)).round().astype(np.uint16)
        for how, want in (({}, r"last/first = [\d.]+ \(raw, with the camera offset\)$"),
                          ({"method": "constant", "value": 100}, r"last/first = [\d.]+ \(raw\), [\d.]+ \(bg-sub\.\)$")):
            with self.subTest(how=how), tempfile.TemporaryDirectory() as tmp:
                r = ta.row_for(tmp, "weak", chans=[dict(index=0, name="GFP", role="FL", colour="green")])
                ta.write_ome(r["out_tif"], d, "TCYX", PhysicalSizeX=1.0, PhysicalSizeY=1.0, TimeIncrement=2.0)
                cfg = ta.base_cfg(tmp)
                acfg = an.settings(cfg, ta.REPO)
                for detector in ("camera", "unknown", "integrating"):
                    acfg["intensity"]["background"][detector].update(how)
                labels, real = [], Axes.plot

                def plot(ax, *a, **k):
                    labels.append(str(k.get("label")))
                    return real(ax, *a, **k)
                with mock.patch.object(Axes, "plot", plot):
                    an.analyse_series(r, cfg, ta.VERSIONS, acfg)
                said = [x for x in labels if "last/first" in x]
                self.assertEqual(len(said), 1, labels)
                self.assertRegex(said[0], want)


if __name__ == "__main__":
    unittest.main()
