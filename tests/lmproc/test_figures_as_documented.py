# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_figures_as_documented.py -- the figures of `analyse` are drawn as docs/lmproc/ANALYSIS_METHODS.md says
(lmproc/analysis.py; known issue 185; since 1.4.1).

What is tested (offline, no Java: small OME-TIFFs, conversion records and .lif files are written here)
    * histograms of whole numbers have bins of one whole-number width, at most histogram_max_bins of them, with every pixel;
      the curve of a colour-camera image with evenly spread values of 14 bits is flat; one of 8 bits is drawn as before;
    * the Otsu threshold of 32-bit whole numbers is made from the values that are there, and is that of 16-bit ones;
    * an image of one value is not said to have outliers; the label of the time axis names the source of the times; the phasor
      table names the response by which it was divided;
    * a .lif whose wavelengths, and a .czi whose phases, are stored as time points gets no time profile and no bleaching ratio, and is listed;
    * the image panel of a member of a display group has the range of its PNG and says so; when `render` refuses the member,
      the panel says that it has its own range;
    * the settings of matplotlib on the computer (MATPLOTLIBRC) change no figure (known issue 588, since 1.5.0);
    * such figures of 1.4.0, and figures drawn with other render percentiles, are made again on the next run or named in run.log.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_figures_as_documented.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [REPO, HERE]

import lif_files as L  # noqa: E402
from lmproc import analysis as an  # noqa: E402
from lmproc import channels as ch  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import flim as F  # noqa: E402
from lmproc import render as rd  # noqa: E402
from test_analysis import VERSIONS, base_cfg, row_for, write_ome  # noqa: E402
from test_czi_names import picture, write_czi  # noqa: E402

GFP = [dict(index=0, name="GFP", role="FL", colour="green")]


class Bins(unittest.TestCase):
    def test_bins_of_one_whole_number_width(self):
        rng = np.random.default_rng(1)
        for a, bins, width in ((rng.integers(100, 30000, 5000).astype(np.uint16), 1024, 30),
                               (np.array([0, 65535], np.uint16), 1024, 64),
                               (rng.integers(-3000, 3000, 5000).astype(np.int16), 100, 60),
                               (np.array([7, 7, 4000000000], np.uint32), 1024, 3906250),
                               (np.array([3, 5, 5], np.uint32), 1024, 1),
                               (np.arange(1024, dtype=np.uint16), 1024, 1)):
            with self.subTest(dtype=a.dtype, highest=a.max()):
                h = an.Hist(a.dtype)
                h.add(a[:2])
                h.add(a[2:])
                lo, hi, n, mode = h.plot_bins(bins, 256)
                self.assertLessEqual(len(n), bins)
                self.assertEqual(set(hi - lo + 1), {width})
                np.testing.assert_array_equal(lo[1:], hi[:-1] + 1)
                self.assertEqual((n.sum(), mode), (a.size, "linear" if width == 1 else "equal"))
                np.testing.assert_array_equal(n, [((a >= x) & (a <= y)).sum() for x, y in zip(lo, hi)])

    def test_otsu_of_32_bits(self):
        a = np.random.default_rng(2).integers(0, 60000, (40, 50)).astype(np.uint16)
        a[10:20] //= 20
        self.assertEqual(an.otsu_threshold(a.astype(np.uint32)), an.otsu_threshold(a))
        self.assertEqual(an.otsu_threshold(a.astype(np.int32) - 30000), an.otsu_threshold(a) - 30000)
        self.assertEqual(an.otsu_threshold(np.array([1, 2, 4000000000], np.uint32)), 2)      # one bin per value: 30 GB

    def test_words_of_the_mask_and_of_the_response(self):
        self.assertEqual(an.otsu_flag(0, 100, 0.001), an.NO_MASK)
        self.assertNotIn("outlier", an.NO_MASK)
        self.assertIn("a few bright outliers", an.otsu_flag(1, 10000, 0.001))
        self.assertEqual(an.otsu_flag(10, 100, 0.001), "")
        self.assertEqual(F.irf_words({"irf_model": "gaussian"}), "fitted Gaussian IRF (t0, sigma)")
        self.assertEqual(F.irf_words({"irf_model": "emg"}), "fitted EMG IRF (t0, sigma, tau_irf)")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_figures_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = base_cfg(self.tmp)
        os.makedirs(self.cfg["work_dir"])

    def image(self, base, data, axes, path="raw/x.lsm", chans=GFP, record=None, **size):
        """The catalogue row of a series with its OME-TIFF and conversion record."""
        row = row_for(self.tmp, base, path=path, chans=chans, size_t=data.shape[axes.index("T")] if "T" in axes else 1)
        write_ome(row["out_tif"], data, axes, PhysicalSizeX=0.5, PhysicalSizeY=0.5, **size)
        os.makedirs(an.meta_dir_of(row), exist_ok=True)
        with open(os.path.join(an.meta_dir_of(row), base + ".conversion.json"), "w", encoding="utf8") as fh:
            json.dump({"status": "ok", "plane_sha256": [base], "series_info": {"pixel_type": str(data.dtype)}, **(record or {})}, fh)
        return row

    def analyse(self, row, cfg=None):
        """Run the step; returns (acfg, folder, result)."""
        cfg = cfg or self.cfg
        acfg = an.settings(cfg, REPO)
        self.said = []
        res = an.analyse_series(row, cfg, VERSIONS, acfg, log=self.said.append)
        self.assertEqual(res["errors"], [])
        return acfg, an.analysis_dir(row, acfg), res

    def edit(self, folder, name, change):
        with open(os.path.join(folder, name), encoding="utf8") as fh:
            j = json.load(fh)
        change(j)
        with open(os.path.join(folder, name), "w", encoding="utf8") as fh:
            json.dump(j, fh)

    def step(self, cfg, *rows):
        """What `python -m lmproc --steps analyse` says."""
        said, table = [], pd.DataFrame(list(rows))
        cli.run_analyse(argparse.Namespace(force=False, match=None, limit=None), cfg, cfg["work_dir"], table, table, VERSIONS, said.append)
        return "\n".join(said)


class Drawn(Base):
    def test_colour_histogram_of_an_even_image_is_flat(self):
        import matplotlib.axes as ax_
        rgb = [dict(index=0, name="RGB", role="RGB", colour=None)]
        real, seen = ax_.Axes.step, []
        for bits, words in ((14, "Pixels per grey value"), (8, "Pixels per bin")):
            seen.clear()
            dtype = np.uint16 if bits > 8 else np.uint8
            data = np.random.default_rng(3).integers(0, 2 ** bits, (200, 300, 3)).astype(dtype)
            row = self.image(f"c{bits}", data, "YXS", chans=rgb, photometric="rgb")
            with mock.patch.object(ax_.Axes, "step", lambda s, x, y, **k: (seen.append((s, x, y)), real(s, x, y, **k))[1]):
                acfg, folder, _ = self.analyse(row)
            ax, x, y = seen[0]
            self.assertEqual(ax.get_ylabel(), words)
            top = 2 ** bits
            self.assertAlmostEqual(y[x > 0.9 * top].mean() / y[x < 0.1 * top].mean(), 1, delta=0.1)
            self.assertEqual(an.analysis_status(row, acfg)[0], "ok")
            table = pd.read_csv(os.path.join(folder, f"c{bits}__rgb_histogram.csv"))
            self.assertEqual(table["count"].sum(), data.size)
            # as 1.4.0 wrote it: no word of the bins, and wide ones that differ in width
            self.edit(folder, f"c{bits}__rgb_histogram.json", lambda j: j.pop("histogram_binning"))
            self.assertEqual(an.analysis_status(row, acfg)[0], "ok")
            if bits == 14:
                table.loc[3, "bin_hi"] += 90
                table.to_csv(os.path.join(folder, f"c{bits}__rgb_histogram.csv"), index=False)
                self.assertEqual(an.analysis_status(row, acfg)[0], an.STATUS_DRAWN_OTHERWISE)
                self.assertIn("rise with the width of the bins", self.step(self.cfg, row))
                self.assertEqual(an.analysis_status(row, acfg)[0], "ok")

    def test_growing_bins_of_an_earlier_version_are_named(self):
        row = self.image("a", np.random.default_rng(4).integers(0, 9000, (1, 40, 50)).astype(np.uint16), "ZYX")
        acfg, folder, _ = self.analyse(row)
        with open(os.path.join(folder, "a__ch00_intensity.json"), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["histogram_binning"], "equal")
        self.assertNotIn("NOTE", self.step(self.cfg, row))
        self.edit(folder, "a__ch00_intensity.json", lambda j: j.update(histogram_binning="log"))
        said = self.step(self.cfg, row)
        self.assertIn("NOTE analyse: the histograms of 1 series", said)
        self.assertIn("already analysed 1", said)

    def test_the_time_axis_names_its_source(self):
        import matplotlib.axes as ax_
        data = np.random.default_rng(5).poisson(200, (3, 40, 50)).astype(np.uint16)
        real = ax_.Axes.set_xlabel
        for base, size, words, note in (
                ("inc", dict(TimeIncrement=2.5, TimeIncrementUnit="s"), "Time (s, time point index x OME TimeIncrement)", "no DeltaT"),
                ("delta", dict(Plane={"DeltaT": [0.0, 2.0, 4.0]}), "Time (s, OME Plane DeltaT of the first plane of each time point)", "")):
            seen = []
            with mock.patch.object(ax_.Axes, "set_xlabel", lambda s, x, *a, **k: (seen.append(x), real(s, x, *a, **k))[1]):
                _, _, res = self.analyse(self.image(base, data, "TYX", **size))
            self.assertIn(words, seen)
            notes = next(x["notes"] for x in res["index"] if x["kind"] == "t_profile")
            self.assertEqual("DeltaT" in notes, bool(note), notes)

    def test_an_image_of_one_value_has_no_outliers(self):
        _, folder, res = self.analyse(self.image("flat", np.full((1, 40, 50), 7, np.uint16), "ZYX"))
        table = pd.read_csv(os.path.join(folder, "flat__intensity_stats.csv"))
        self.assertEqual(set(table.otsu_flag), {an.NO_MASK})
        self.assertFalse([x for x in res["index"] if "outlier" in x["notes"]])


def lif_scan(path, dims):
    """A .lif of one image with 24 x 16 pixels and more dimensions: [(DimID, size)]; 4 = time, 5 = wavelength."""
    n, more = 1, ""
    for d, k in dims:
        more += (f'<DimensionDescription DimID="{d}" NumberOfElements="{k}" Origin="0" Length="{k - 1}" Unit="m" BitInc="0" '
                 f'BytesInc="{2 * 24 * 16 * n}" />')
        n *= k
    name, xml, pixels = L.image("img", ["Green"], L.setting({1: ("Leica/ALEXA 488", "Green")}, {488: 5}))
    L.write_lif(path, [(name, xml.replace("</Dimensions>", more + "</Dimensions>"), pixels * n)])


class Wavelengths(Base):
    def test_no_time_profile_along_the_wavelengths(self):
        for base, dims, words, recorded in (("w", [(5, 4)], "the wavelengths", "\u03bbYX"), ("old", [(5, 4)], "the wavelengths", None),
                                            ("both", [(4, 2), (5, 2)], "the wavelengths and the time points", None),
                                            ("time", [(4, 4)], "", "TYX"), ("flim", [(4, 4)], "", "TYXH"),
                                            ("lines", [(4, 4)], "the steps of the dimension Y", "YTX"), ("old_time", [(4, 4)], "", None)):
            with self.subTest(base=base):
                lif = os.path.join(self.tmp, base + ".lif")
                lif_scan(lif, dims)
                data = np.random.default_rng(6).integers(0, 900, (4, 16, 24)).astype(np.uint16)
                rec = {"verification": {"second_decoder": {"liffile_dims": recorded}}} if recorded else {}
                row = self.image(base, data, "TYX", path=lif, record=rec, chans=[dict(GFP[0], dye="ALEXA 488")])
                row["name"] = "img"
                with open(os.path.join(an.meta_dir_of(row), base + ".original_metadata.json"), "w", encoding="utf8") as fh:
                    json.dump({"global": {}, "series": {}}, fh)
                acfg, folder, res = self.analyse(row)
                made = [f for f in os.listdir(folder) if f.startswith(base + "__t_profile")]
                why = [x["reason"] for x in res["skipped"] if x["kind"] == "t_profile"]
                self.assertEqual((bool(made), len(why)), (not words, int(bool(words))))
                self.assertEqual(an.analysis_status(row, acfg)[0], "ok")
                if words:
                    self.assertIn(f"are {words} of the .lif", why[0])
                    self.assertIn("no time profile", " ".join(self.said))
                    # a record of 1.4.0 lists the profile: the figures are made again, and without the .lif the run names them
                    self.edit(folder, base + "__analysis.json", lambda j: j["outputs"].append(base + "__t_profile.png"))
                    for ext in (".png", ".pdf"):
                        with open(os.path.join(folder, f"{base}__t_profile{ext}"), "wb") as fh:
                            fh.write(b"a figure")                               # an empty file counts as missing
                    self.assertEqual(an.analysis_status(row, acfg)[0], an.STATUS_DRAWN_OTHERWISE)
                    self.assertIn("no time course", an.why_again(row, acfg))
                    if recorded:
                        os.rename(lif, lif + "_")
                        self.assertEqual(an.analysis_status(row, acfg)[0], "ok")
                        said = self.step(self.cfg, row)
                        self.assertIn("because the .lif is not there, cannot be opened", said)
                        self.assertIn("Do not use the figures that this names", said)
                        os.rename(lif + "_", lif)
                    self.step(self.cfg, row)
                    self.assertFalse([f for f in os.listdir(folder) if f.startswith(base + "__t_profile")])


class Phases(Base):
    def test_no_time_profile_along_the_phases(self):
        """Bio-Formats counts the phases (axis H) of a .czi as time points (known issue 242)."""
        data = np.random.default_rng(8).integers(0, 900, (4, 16, 24)).astype(np.uint16)
        for base, axes, words, *stated in (("phases", dict(H=4), "the 4 phases (axis H)"), ("both", dict(H=2, T=2), "the 2 phases (axis H) and the time points"),
                                           ("times", dict(T=4), ""), ("calculated", dict(T=4), "", dict(T=4, H=3))):      # states the phases that it was made of
            with self.subTest(base=base):
                czi = os.path.join(self.tmp, base + ".czi")
                write_czi(czi, [(picture(k), {a: k // (1 if a == "T" else 4 // n) % n for a, n in axes.items()}) for k in range(4)],
                          "<Image>" + "".join(f"<Size{a}>{n}</Size{a}>" for a, n in (stated or [axes])[0].items()) + "</Image>")
                row = self.image(base, data, "TYX", path=czi)
                with open(os.path.join(an.meta_dir_of(row), base + ".original_metadata.json"), "w", encoding="utf8") as fh:
                    json.dump({"global": {f"Information|Image|Size{a}": str(n) for a, n in (stated or [axes])[0].items()}, "series": {}}, fh)
                for there in (True, False):               # else by the metadata that `convert` saved
                    if not there:
                        os.remove(czi)
                    self.assertEqual(an.time_axis_is_no_time(row), words)
                    with mock.patch.object(an, "time_axis_is_no_time", return_value=""):          # as 1.4.0
                        acfg, folder, _ = self.analyse(row)
                    made = [f for f in os.listdir(folder) if f.startswith(base + "__t_profile")]
                    self.assertTrue(made)
                    self.assertEqual(an.analysis_status(row, acfg)[0], an.STATUS_DRAWN_OTHERWISE if words else "ok")
                    said = self.step(self.cfg, row)
                    self.assertEqual([f for f in os.listdir(folder) if f.startswith(base + "__t_profile")], [] if words else made)
                    with open(os.path.join(folder, base + "__analysis.json"), encoding="utf8") as fh:
                        why = [x["reason"] for x in json.load(fh)["skipped"] if x["kind"] == "t_profile"]
                    self.assertEqual(len(why), int(bool(words)))
                    if words:
                        self.assertIn(f"are along {words} of the .czi, which are no time course (known issue 185, 242 or 357", said)
                        self.assertIn(f"no time profile, because the time points (T) of its OME-TIFF are {words} of the .czi", said)
                        self.assertIn(f"are {words} of the .czi", why[0])


class Panels(Base):
    def setUp(self):
        super().setUp()
        rng = np.random.default_rng(7)
        self.rows = {n: self.image(n, rng.poisson(m, (1, 90, 120)).astype(np.uint16), "ZYX") for n, m in (("sample", 5000), ("control", 20))}
        for n, row in self.rows.items():          # as convert writes them
            P = an.OmeStack(row["out_tif"])
            meta = {"channels": GFP, "bin": 1, "size_t": 1, "size_z": 1, "physical_size_x_um": 0.5, "physical_size_y_um": 0.5}
            np.savez(os.path.join(an.meta_dir_of(row), n + ".proj.npz"), t0=P.plane(0, 0, 0)[None].astype(np.float32), bin=np.int32(1),
                     meta=np.bytes_(json.dumps(meta)))
            P.close()
        self.names = [rd.member_id(r) for r in self.rows.values()]
        pd.DataFrame([dict(r, out_png_dir=os.path.join(self.tmp, "png")) for r in self.rows.values()]).to_csv(
            os.path.join(self.cfg["work_dir"], "catalog_series.csv"), index=False)

    def with_render(self, **render):
        cfg = json.loads(json.dumps(self.cfg))
        cfg["render"].update(render)
        return cfg

    def shown(self, name, cfg):
        folder = self.analyse(self.rows[name], cfg)[1]
        with open(os.path.join(folder, name + "__ch00_intensity.json"), encoding="utf8") as fh:
            return json.load(fh)["display"]

    def png_range(self, name, cfg):
        plans = rd.plan_display_groups(cfg["render"]["display_groups"], {rd.member_id(r): r for r in self.rows.values()}, cfg["render"])
        row = dict(self.rows[name], out_png_dir=os.path.join(self.tmp, "png"))
        return rd.render_series(row, cfg, VERSIONS, display=plans.get(rd.member_id(row)))[0]


class PanelRange(Panels):
    def test_the_panel_has_the_range_of_the_png(self):
        own = self.shown("control", self.cfg)
        self.assertNotIn("display_group", own)
        for spec, source in ((dict(reference=self.names[0]), "reference"), (dict(fixed={"GFP": [10, 3000]}), "fixed")):
            cfg = self.with_render(display_groups={"g": dict(members=self.names, **spec)})
            self.assertEqual(an.analysis_status(self.rows["control"], an.settings(cfg, REPO))[0], an.STATUS_DRAWN_OTHERWISE)
            shown, png = self.shown("control", cfg), self.png_range("control", cfg)[0]
            self.assertEqual((shown["lo"], shown["hi"], shown["range_source"], shown["display_group"]), (png["lo"], png["hi"], source, "g"))
            self.assertNotEqual(shown["hi"], own["hi"])
            self.assertEqual(an.analysis_status(self.rows["control"], an.settings(cfg, REPO))[0], "ok")
            # the group was taken out of the configuration
            self.assertEqual(an.analysis_status(self.rows["control"], an.settings(self.cfg, REPO))[0], an.STATUS_DRAWN_OTHERWISE)

    def test_a_member_that_render_refuses_says_so(self):
        cfg = self.with_render(display_groups={"g": dict(members=self.names, fixed={"mCherry": [10, 3000]})})
        self.assertEqual(self.png_range("control", cfg), [])
        shown = self.shown("control", cfg)
        self.assertEqual((shown["range_source"], shown["percentiles"]), ("own percentiles", [1.0, 99.99]))
        self.assertIn("mCherry", shown["range_own_because"])
        self.assertEqual(an.analysis_status(self.rows["control"], an.settings(cfg, REPO))[0], "ok")
        # its panels name the group: they are made again when it is in no group any more, and those of 1.4.0 that name none
        status = an.analysis_status(self.rows["control"], an.settings(self.cfg, REPO))
        self.assertEqual((status[0], "is not in now" in status[2]), (an.STATUS_DRAWN_OTHERWISE, True))
        self.shown("control", self.cfg)
        status = an.analysis_status(self.rows["control"], an.settings(cfg, REPO))
        self.assertEqual((status[0], "do not name the display group" in status[2]), (an.STATUS_DRAWN_OTHERWISE, True))

    def test_other_percentiles_of_render_make_the_panels_again(self):
        row, cfg = self.rows["sample"], self.with_render(fl_percentiles=[30.0, 60.0])
        self.assertIn("ok 1", self.step(self.cfg, row))
        before = self.shown("sample", self.cfg)
        self.assertIn("already analysed 1", self.step(self.cfg, row))
        said = self.step(cfg, row)
        self.assertIn("is not the one that render uses now", said)
        self.assertIn("analyse: ok 1", said)
        self.assertNotEqual(self.shown("sample", cfg)["hi"], before["hi"])


    def test_a_configuration_without_percentiles_is_analysed_once(self):
        for missing in (("fl_percentiles",), ("fl_percentiles", "tl_percentiles")):
            cfg = json.loads(json.dumps(self.cfg))
            for k in missing:
                del cfg["render"][k]
            self.assertEqual(self.shown("sample", cfg)["percentiles"], [1.0, 99.99])
            self.assertEqual(an.analysis_status(self.rows["sample"], an.settings(cfg, REPO))[0], "ok")


class AChannelWithAnotherRoleNow(Panels):
    """1.4.0 took a channel for transmitted light by a word in its name (known issue 167): the figures of its archive must follow the new role."""
    TL = [dict(index=0, name="GFP trans-Golgi", role="TL", colour="grey", rule=f"name~/{ch.NAME_RULES[0][0]}/")]

    def setUp(self):
        with mock.patch(__name__ + ".GFP", self.TL):
            super().setUp()
        for n, row in self.rows.items():
            self.edit(an.meta_dir_of(row), n + ".conversion.json", lambda j: j.update(channels=self.TL))

    def test_the_panel_of_1_4_0_is_made_again_once(self):
        row, acfg = self.rows["sample"], an.settings(self.cfg, REPO)
        with mock.patch("lmproc.channels.classified_again", lambda chans, now=None: chans):          # as 1.4.0 did
            before = self.shown("sample", self.cfg)
        self.assertEqual(before["percentiles"], self.cfg["render"]["tl_percentiles"])
        self.assertEqual(an.analysis_status(row, acfg)[0], an.STATUS_DRAWN_OTHERWISE)
        after, png = self.shown("sample", self.cfg), self.png_range("sample", self.cfg)[0]
        self.assertEqual((after["lo"], after["hi"], after["percentiles"]), (png["lo"], png["hi"], self.cfg["render"]["fl_percentiles"]))
        self.assertEqual(an.analysis_status(row, acfg)[0], "ok")

    def test_a_group_with_such_a_channel_is_not_analysed_at_every_run(self):
        cfg = self.with_render(display_groups={"g": dict(members=self.names, reference=self.names[0])})
        for name in self.rows:
            shown, png = self.shown(name, cfg), self.png_range(name, cfg)[0]
            self.assertEqual((shown["lo"], shown["hi"], shown["range_source"]), (png["lo"], png["hi"], "reference"))
            self.assertEqual(an.analysis_status(self.rows[name], an.settings(cfg, REPO))[0], "ok")


class TheSettingsOfTheComputer(unittest.TestCase):
    """A matplotlibrc of the computer (MATPLOTLIBRC) changed letters, lines and sizes of the figures (known issue 588; since 1.5.0)."""

    OTHER = {"text.hinting": "no_hinting", "font.size": 20, "font.serif": ["DejaVu Serif"], "lines.linewidth": 5, "axes.facecolor": "yellow", "savefig.bbox": "tight",
             "axes.formatter.use_mathtext": True, "xtick.major.pad": 15}

    def drawn(self, other, look):
        """The pixels of a small figure that is drawn in one of the two looks, with these settings of the computer before it."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from lmproc import flim
        with matplotlib.rc_context():
            matplotlib.rcdefaults()
            matplotlib.rcParams.update(other)
            if look == "analysis":
                with an.style():
                    return self.figure(plt)
            return self.figure(flim._style({"display": {"font_sizes": [8, 7, 6], "dpi": 100}}))

    @staticmethod
    def figure(plt):
        import io
        fig, ax = plt.subplots(figsize=(3, 2))
        ax.plot([0, 1e6], [0, 1], label="a line")
        ax.set_title("Colour-camera histograms")
        ax.legend()
        out = io.BytesIO()
        fig.savefig(out, format="png", dpi=100)
        plt.close(fig)
        return out.getvalue()

    def test_they_change_no_figure(self):
        for look in ("analysis", "flim"):
            with self.subTest(look=look):
                self.assertEqual(self.drawn(self.OTHER, look), self.drawn({}, look))


if __name__ == "__main__":
    unittest.main()
